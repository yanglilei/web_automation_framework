from unittest.mock import patch

import pytest
from openpyxl import Workbook

from src.frame.common.exceptions import BusinessException
from src.frame.dao import base_db
from src.frame.dao.db_manager import db
from src.frame.services import snapshot_service, user_import_service
from src.frame.services.batch_service import BatchService


def test_main_window_loads_config_tabs_and_running_center_on_demand(batch_model, monkeypatch):
    from types import SimpleNamespace

    from PyQt5.QtWidgets import QApplication

    from src.frame.dao.async_db_task_scheduler import AsyncTaskScheduler
    from src.frame.services import execution_service
    from src.ui.config_center.ui_config_center import ConfigCenterWidget
    from src.ui.running_center.ui_task_batch import UITaskBatch
    from src.ui.ui_main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    if not isinstance(app, QApplication):
        pytest.skip("需要 QApplication")

    service, template, _ = batch_model
    batch_id = service.create(template, 0, {})
    with patch.object(AsyncTaskScheduler(), 'submit_task'), \
            patch.object(UITaskBatch, 'show_batch') as show_batch:
        window = MainWindow(is_need_activate=False)
        try:
            config = window.config_center_page.findChild(ConfigCenterWidget)
            assert config.tab_widget.currentWidget() is config.tab_quick_create
            assert all(config.tab_widget.widget(index).layout() is None for index in range(1, 5))
            assert window.running_center_page is None

            with monkeypatch.context() as context:
                context.setattr(execution_service, '_manager', SimpleNamespace(is_running=True))
                window.refresh_running_status()
                assert window.running_label.text() == '状态：运行中'
                assert window.running_center_page is None

            for index in range(1, 5):
                config.tab_widget.setCurrentIndex(index)
                assert config.tab_widget.currentWidget().layout().count() == 1
            config.tab_widget.setCurrentIndex(1)
            assert config.tab_widget.currentWidget().layout().itemAt(0).widget() is config.tab_create_task

            with monkeypatch.context() as context:
                # 首次进入运行中心时，即使下一次激活定时刷新尚未到达，按钮也应反映现有状态。
                context.setattr(window.activation_manager, 'is_need_verify', True)
                context.setattr(window.activation_manager, 'activate_status', None)
                config.tab_quick_create.batch_open_requested.emit(batch_id)
                running = window.running_center_page
                assert window.stacked_widget.currentWidget() is running
                execute = running.running_center_widget.tab_execute_task
                assert not execute.full_automation_task_page.btn_start.isEnabled()
                assert not execute.semi_automation_task_page.btn_startup.isEnabled()
                assert not execute.scheduled_task_page.btn_start.isEnabled()
                assert show_batch.call_args.args[0] == batch_id
            window.nav_list.setCurrentRow(0)
            window.nav_list.setCurrentRow(1)
            assert window.stacked_widget.currentWidget() is running
        finally:
            window.close()


@pytest.fixture
def batch_model(tmp_path, monkeypatch):
    monkeypatch.setattr(base_db, "DB_FILE_PATH", str(tmp_path / "batch-edit.db"))
    db.init_database()
    project = db.project_dao.add_one({"name": "项目", "remark": ""})
    template = db.task_tmpl_dao.add_one({
        "project_id": project, "name": "模板", "domain": "mock", "business_type": "learning", "login_interval": 5,
    })
    node = db.node_dao.add_one({
        "code": "monitor", "name": "监控节点", "type": "monitor", "component_path": "mock",
        "node_params": {"poll_interval": 8},
    })
    db.task_tmpl_node_mapping_dao.update_by_task_tmpl_id(template, [{"node_id": node}], start_node_id=node)
    return BatchService(), template, str(node)


def workbook_info(path, account):
    book = Workbook()
    book.active.append(["账号", "密码"])
    book.active.append([account, "pw"])
    book.save(path)
    book.close()
    return user_import_service.detect_columns(str(path), "Sheet")


def save(service, draft, *, duplicate=False, **updates):
    batch = draft.batch
    options = {key: batch[key] for key in ("user_mode", "user_info", "priority", "remark")}
    options.update(overrides=draft.snapshot["overrides"], node_overrides=draft.snapshot["node_overrides"])
    options.update(updates)
    return service.save_draft(draft, duplicate=duplicate, **options)


def test_duplicate_finished_batch_preserves_snapshot_and_resets_progress(batch_model, tmp_path):
    service, template, node = batch_model
    original_file = workbook_info(tmp_path / "original.xlsx", "original")
    replacement_file = workbook_info(tmp_path / "replacement.xlsx", "replacement")
    source = service.create(template, 1, original_file, overrides={"incognito_mode": False},
                            node_overrides={node: {"poll_interval": 13}}, priority=3)
    db.task_batch_dao.update_by_id(source, {"execute_status": 2, "action_id": 40, "success_user": 1})
    db.task_tmpl_dao.update_by_id(template, {"name": "更新后的模板", "login_interval": 30})
    original = service.load_draft(source, duplicate=True)

    copy = save(service, original, duplicate=True, user_info=replacement_file, remark="新表格")
    result = service.load_draft(copy, duplicate=False)
    assert result.batch["batch_no"] != original.batch["batch_no"]
    assert result.batch["execute_status"] == 0
    assert result.batch["action_id"] is None
    assert result.batch["success_user"] == result.batch["fail_user"] == 0
    assert result.batch["total_user"] == 1
    assert result.batch["remark"] == "新表格" and result.batch["priority"] == 3
    assert result.batch["user_info"] == replacement_file
    expected_signature = user_import_service.signature(replacement_file)
    assert result.snapshot == {**original.snapshot, "user_range_signature": expected_signature}
    assert service.load_draft(source, duplicate=True) == original


def test_edit_pending_batch_updates_parameters_and_rejects_stale_or_submitted_drafts(batch_model, tmp_path):
    service, template, node = batch_model
    info = workbook_info(tmp_path / "users.xlsx", "previous")
    batch_id = service.create(template, 1, info, node_overrides={node: {"poll_interval": 13}})
    pending = service.load_draft(batch_id, duplicate=False)
    users = [{"username": "new-account", "password": " new,password "}]
    assert save(service, pending, user_mode=2, user_info=users, priority=2,
                overrides={"default_login_interval": 21}, node_overrides={node: {"poll_interval": 17}}) == batch_id
    updated = service.load_draft(batch_id, duplicate=False)
    assert updated.batch["batch_no"] == pending.batch["batch_no"]
    assert updated.batch["user_mode"] == 2 and updated.batch["user_info"] == users
    assert updated.batch["priority"] == 2
    assert updated.snapshot["task_tmpl"]["login_interval"] == 21
    assert updated.snapshot["task_nodes"][0]["node_params"]["poll_interval"] == 17
    assert "user_range_signature" not in updated.snapshot
    assert db.task_tmpl_dao.get_by_id(template)["login_interval"] == 5
    assert db.node_dao.get_by_task_tmpl_id(template)[0]["node_params"]["poll_interval"] == 8

    with pytest.raises(BusinessException, match="配置已变化"):
        save(service, pending)
    with pytest.raises(BusinessException, match="重复账号"):
        save(service, updated, user_info=users + users)
    assert service.load_draft(batch_id, duplicate=False) == updated
    db.task_batch_dao.update_by_id(batch_id, {"execute_status": 1})
    with pytest.raises(BusinessException, match="仅待运行"):
        save(service, updated)


def test_copy_legacy_task_creates_usable_snapshot(batch_model):
    service, template, _ = batch_model
    source = service.create(template, 0, {})
    with db.get_db_connection(write=True) as conn:
        conn.execute("DELETE FROM tb_batch_config_snapshot WHERE batch_id=?", (source,))
        conn.execute('UPDATE tb_task_batch SET global_config=\'{"headless_mode":"0"}\' WHERE id=?', (source,))
    draft = service.load_draft(source, duplicate=True)
    assert draft.legacy
    new_id = save(service, draft, duplicate=True)
    new = service.load_draft(new_id, duplicate=False)
    assert not new.legacy and new.snapshot["global_config"]["headless_mode"] == "0"
    with db.get_db_connection() as conn:
        assert snapshot_service.read(conn, draft.batch) is None


def test_running_center_copy_and_edit_open_batch_form(batch_model):
    from PyQt5.QtWidgets import QApplication, QMessageBox
    from src.frame.dao.async_db_task_scheduler import AsyncTaskScheduler
    from src.ui.running_center.ui_batch_config import BatchConfigDialog
    from src.ui.running_center.ui_task_batch import UITaskBatch

    service, template, _ = batch_model
    source = service.create(template, 2, [{"username": "original", "password": "pw"}])
    app = QApplication.instance() or QApplication(["batch-edit-test", "-platform", "offscreen"])
    if not isinstance(app, QApplication):
        pytest.skip("需要 QApplication")

    def submit_form(dialog):
        assert dialog.users.accounts.item(0, 0).text() == ("original" if dialog.duplicate else "copy")
        dialog.users.accounts.item(0, 0).setText("copy" if dialog.duplicate else "edited")
        dialog.users.accounts.item(0, 1).setText("different-pass")
        dialog.parameters.form.fields["default_login_interval"].set_value(19)
        dialog._save()
        for worker in list(AsyncTaskScheduler().workers.values()):
            assert worker.wait(5000)
        app.processEvents()
        assert dialog.batch_id is not None, dialog.status.text()
        return dialog.result()

    with patch.object(UITaskBatch, "first_load_data"), patch.object(UITaskBatch, "async_refresh_table"), \
            patch.object(BatchConfigDialog, "exec_", submit_form), patch.object(QMessageBox, "information"), \
            patch.object(QMessageBox, "warning") as warning:
        table = UITaskBatch()
        try:
            rows, total = table.get_records({}, 1, 10)
            table.render_table(True, "", (rows, total))
            table.select_all_current_page()
            table.configure_selected(duplicate=True)
            new = next(row for row in db.task_batch_dao.get_all() if row["id"] != source)
            assert table.build_query_condition()["batch_id"] == new["id"]
            draft = service.load_draft(new["id"], duplicate=False)
            assert draft.snapshot["task_tmpl"]["login_interval"] == 19
            assert draft.batch["user_info"] == [{"username": "copy", "password": "different-pass"}]
            table.configure_batch(new["id"], duplicate=False)
            assert db.task_batch_dao.get_by_id(new["id"])["user_info"][0]["username"] == "edited"
            assert db.task_batch_dao.get_by_id(source)["user_info"][0]["username"] == "original"
            warning.assert_not_called()
        finally:
            table.close()


def test_open_batch_locates_unique_id_and_returns_to_previous_filters(batch_model):
    from types import SimpleNamespace

    from PyQt5.QtCore import Qt
    from PyQt5.QtTest import QTest
    from PyQt5.QtWidgets import QApplication, QListWidget, QStackedWidget, QTabWidget, QVBoxLayout, QWidget

    from src.ui.running_center.ui_task_batch import UITaskBatch
    from src.ui.ui_main_window import MainWindow

    app = QApplication.instance() or QApplication(["batch-location-test", "-platform", "offscreen"])
    if not isinstance(app, QApplication):
        pytest.skip("需要 QApplication")

    service, template, _ = batch_model
    target_id = service.create(template, 0, {})
    other_id = service.create(template, 0, {})
    with db.get_db_connection() as conn:
        conn.execute("UPDATE tb_task_batch SET batch_no = ? WHERE id = ?", ("demo-12", target_id))
        conn.execute("UPDATE tb_task_batch SET batch_no = ? WHERE id = ?", ("demo-123", other_id))

    with patch.object(UITaskBatch, "first_load_data"):
        table = UITaskBatch(run_mode=2)
    running = QWidget()
    pages = QTabWidget(running)
    pages.addTab(QWidget(), "全自动")
    batch_page = QWidget()
    batch_page.tbl_task_batch = table
    QVBoxLayout(batch_page).addWidget(table)
    pages.addTab(batch_page, "半自动")
    QVBoxLayout(running).addWidget(pages)
    stack = QStackedWidget()
    stack.addWidget(QWidget())
    stack.addWidget(running)
    nav = QListWidget()
    nav.addItems(["配置中心", "运行中心"])
    nav.setCurrentRow(0)
    nav.currentRowChanged.connect(stack.setCurrentIndex)
    running.running_center_widget = SimpleNamespace(tab_execute_task=SimpleNamespace(
        tab_widget=pages, semi_automation_task_page=batch_page))
    window = SimpleNamespace(nav_list=nav, stacked_widget=stack, running_center_page=running)

    def complete_request(work, *args, finished_callback):
        finished_callback(True, "", work(*args))

    stack.show()
    try:
        with patch.object(table.async_task_scheduler, "submit_task", side_effect=complete_request):
            table.query_widgets["batch_no"].setText("demo-12")
            table.async_refresh_table()
            assert table.table.rowCount() == 2
            table.select_all_current_page()
            assert set(table.get_selected_ids()) == {target_id, other_id}

            MainWindow.open_task_batch(window, target_id)
            app.processEvents()
            assert stack.currentWidget() is running
            assert pages.currentWidget() is batch_page
            assert [row["id"] for row in table.current_page_records] == [target_id]
            assert table.get_selected_ids() == []
            assert table.table.currentRow() == 0
            assert table.table.hasFocus()
            assert "已定位批次 demo-12" in table.feedback_label.text()
            assert not table.btn_query.isEnabled()

            table.render_table(False, "测试查询失败", None)
            assert table.table.rowCount() == 0
            assert "测试查询失败" in table.feedback_label.text()

            QTest.keyClick(table.leave_location, Qt.Key_Space)
            assert table.btn_query.isEnabled()
            assert table.query_widgets["batch_no"].text() == "demo-12"
            assert table.table.rowCount() == 2

            table.show_batch(-1, "已删除的批次")
            assert table.table.rowCount() == 0
            assert "找不到批次" in table.feedback_label.text()
    finally:
        stack.close()
