import sqlite3
from unittest.mock import Mock, patch
import pytest

with patch.object(sqlite3, "connect", side_effect=AssertionError("导入不得连接业务库")):
    from src.frame.dao import base_db
    from src.frame.dao.db_manager import db
    from src.frame.services.batch_service import BatchService
    from src.frame.services import snapshot_service, user_import_service
    from src.frame.task_manager import TaskManager
    from src.frame.common.exceptions import BusinessException


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setattr(base_db,"DB_FILE_PATH",str(tmp_path/"config.db"))
    db.init_database()
    p=db.project_dao.add_one({"name":"项目","remark":""})
    t=db.task_tmpl_dao.add_one(dict(project_id=p,domain="mock",name="示例",business_type="learning",login_interval=5))
    a=db.node_dao.add_one(dict(code="a",name="a",type="login",component_path="mock",node_params={"login_url":"mock"}))
    b=db.node_dao.add_one(dict(code="b",name="b",type="monitor",component_path="mock",node_params={"poll_interval":8}))
    db.task_tmpl_node_mapping_dao.update_by_task_tmpl_id(t,[{"node_id":a,"next_node_id":b},{"node_id":b}],start_node_id=a)
    db.data_dict_dao.add_one({"key":"headless_mode","name":"无头","value":"1"})
    db.data_dict_dao.add_one({"key":"token","name":"令牌","value":"private"})
    return BatchService(),t,a,b


def read_snapshot(batch_id):
    with db.get_db_connection() as conn:
        row=conn.execute("SELECT * FROM tb_task_batch WHERE id=?",(batch_id,)).fetchone()
        return snapshot_service.read(conn,row)


def test_quick_create_filters_templates_and_submits_selected_template(setup):
    from PyQt5.QtCore import Qt
    from PyQt5.QtGui import QInputMethodEvent
    from PyQt5.QtTest import QTest
    from PyQt5.QtWidgets import QApplication, QMessageBox
    from src.ui.config_center import ui_quick_create

    _, template_id, _, _ = setup
    db.task_tmpl_dao.update_by_id(template_id, {"name": "Alpha ERP 课程任务"})
    template = db.task_tmpl_dao.get_by_id(template_id)
    fields = {key: template[key] for key in ("project_id", "domain", "business_type", "login_interval")}
    favorite = db.task_tmpl_dao.add_one(dict(fields, name="Favorite ERP"))
    recent = db.task_tmpl_dao.add_one(dict(fields, name="Recent ERP"))
    disabled = db.task_tmpl_dao.add_one(dict(fields, name="Disabled ERP"))
    db.task_tmpl_dao.update_by_id(disabled, {"status": 0})
    with db.get_db_connection(write=True) as conn:
        conn.executemany("INSERT INTO tb_user_preference (key, value) VALUES (?, ?)",
                         [(f"favorite:{favorite}", "1"), (f"recent:{recent}", "2026-12-21")])

    app = QApplication.instance() or QApplication(["quick-create-test", "-platform", "offscreen"])
    if not isinstance(app, QApplication):
        pytest.skip("需要 QApplication 的独立图形测试进程")

    with patch.object(ui_quick_create, "ActivationManager"), patch.object(QMessageBox, "information") as saved, \
            patch.object(QMessageBox, "warning") as warning:
        page = ui_quick_create.QuickCreatePage()
        try:
            page.show()
            page.activateWindow()
            assert QTest.qWaitForWindowActive(page)
            combo = page.templates
            assert [combo.itemData(i) for i in range(combo.count())] == [favorite, recent, template_id]

            def wait_for_focus(widget):
                for _ in range(100):
                    if app.focusObject() is widget:
                        break
                    QTest.qWait(10)
                assert app.focusObject() is widget

            def open_templates():
                QTest.mouseClick(combo, Qt.LeftButton)
                wait_for_focus(combo._search)

            open_templates()
            QTest.keyClicks(combo._search, "missing")
            assert combo._no_results.isVisible()
            QTest.keyClick(combo._search, Qt.Key_Return)
            assert page.template_id == favorite
            QTest.keyClick(combo._search, Qt.Key_Escape)
            assert not combo._popup.isVisible()
            wait_for_focus(combo)

            open_templates()
            QTest.keyClicks(combo._search, " erp ")
            assert combo._filtered.rowCount() == 3
            QTest.keyClick(combo._search, Qt.Key_Down)
            QTest.keyClick(combo._search, Qt.Key_Return)
            assert page.template_id == recent
            assert not combo._popup.isVisible()
            wait_for_focus(combo)

            open_templates()
            assert combo._search.text() == ""
            app.sendEvent(app.focusObject(), QInputMethodEvent("kecheng", []))
            assert combo._search.text() == ""
            assert combo._filtered.rowCount() == 3
            commit = QInputMethodEvent()
            commit.setCommitString("课程")
            app.sendEvent(app.focusObject(), commit)
            assert combo._search.text() == "课程"
            assert combo._filtered.rowCount() == 1
            result = combo._results.visualRect(combo._filtered.index(0, 0)).center()
            QTest.mouseClick(combo._results.viewport(), Qt.LeftButton, pos=result)
            assert page.template_id == template_id

            page.mode.setCurrentIndex(page.mode.findData(0))
            page.queue.click()
            for worker in list(page.scheduler.workers.values()):
                assert worker.wait(5000)
            app.processEvents()
            warning.assert_not_called()
            saved.assert_not_called()
            assert "已加入待运行" in page.submit_status.text()
            assert page.open_batch.isVisible()
            assert not page.review_panel.isVisible()
            with db.get_db_connection() as conn:
                assert conn.execute("SELECT task_tmpl_id FROM tb_task_batch").fetchone()[0] == template_id
        finally:
            page.close()


def test_quick_create_revalidates_excel_and_ignores_old_results(setup, tmp_path):
    from openpyxl import Workbook
    from PyQt5.QtTest import QTest
    from PyQt5.QtWidgets import QApplication
    from src.ui.config_center import ui_quick_create
    from threading import Event

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "账号表"
    for row in (["账号", "密码"], ["alpha", "example-1"], ["bravo", "example-2"]):
        sheet.append(row)
    workbook.create_sheet("无标题").append(["charlie", "example-3"])
    path = tmp_path / "名单.xlsx"
    workbook.save(path)
    workbook.close()
    app = QApplication.instance() or QApplication(["quick-create-test", "-platform", "offscreen"])
    if not isinstance(app, QApplication):
        pytest.skip("需要 QApplication 的独立图形测试进程")

    def wait_until(condition):
        for _ in range(300):
            if condition():
                return
            QTest.qWait(10)
        assert condition()

    with patch.object(ui_quick_create, "ActivationManager"):
        page = ui_quick_create.QuickCreatePage()
        page.resize(1000, 650)
        page.show()
        unblock = Event()
        try:
            page.path.setText(str(path))
            wait_until(lambda: page.review is not None)
            assert page.review.count == 2
            assert page.review.info["username_start_cell"] == "A2"
            assert page.preview.isVisible()
            assert page.user_preview.item(0, 1).text() == "al***"
            assert page.run.isEnabled()
            assert page.wide_layout

            page.cells["password_end_cell"].setText("B2")
            assert page.review is None
            assert not page.run.isEnabled()
            wait_until(lambda: page.review is not None)
            assert "行范围相同" in page.error_details.toPlainText()

            page.sheet.setCurrentText("无标题")
            wait_until(lambda: page.review is not None)
            assert page.review.count == 1
            assert "当前使用 A、B 列" in page.file_info.text()

            started = Event()
            read_users = page._read_users

            def run_slow_review(*args):
                if args[0] == 1:
                    started.set()
                    assert unblock.wait(5)
                return read_users(*args)

            with patch.object(page, "_read_users", side_effect=run_slow_review):
                page.sheet.setCurrentText("账号表")
                wait_until(started.is_set)
                page.source_buttons.button(2).click()
                page.text.setPlainText("delta,example-4")
                unblock.set()
                wait_until(lambda: page.review is not None)
                assert page.review.count == 1
                assert page.review.sample == ["de***"]
                assert page.stack.currentWidget() is page.text
                page.resize(630, 510)
                app.processEvents()
                assert not page.wide_layout
                assert page.run.isVisible()
        finally:
            unblock.set()
            for worker in list(page.scheduler.workers.values()):
                assert worker.wait(5000)
            app.processEvents()
            page.close()


def test_quick_create_preserves_batch_when_start_fails(setup):
    from PyQt5.QtWidgets import QApplication
    from src.ui.config_center import ui_quick_create

    app = QApplication.instance() or QApplication(["quick-create-test", "-platform", "offscreen"])
    if not isinstance(app, QApplication):
        pytest.skip("需要 QApplication 的独立图形测试进程")
    manager = Mock()
    manager.start_ids.side_effect = BusinessException("测试中的启动故障")
    with patch.object(ui_quick_create, "ActivationManager"), patch.object(
        ui_quick_create, "task_manager", return_value=manager,
    ):
        page = ui_quick_create.QuickCreatePage()
        try:
            opened = Mock()
            page.batch_open_requested.connect(opened)
            page.source_buttons.button(0).click()
            page.run.click()
            page.run.click()
            for worker in list(page.scheduler.workers.values()):
                assert worker.wait(5000)
            app.processEvents()
            assert "已创建，启动失败" in page.submit_status.text()
            page.run.click()
            page.open_batch.click()
            with db.get_db_connection() as conn:
                batches = conn.execute("SELECT id, execute_status FROM tb_task_batch").fetchall()
            assert len(batches) == 1
            batch_id, status = batches[0]
            assert status == 0
            manager.start_ids.assert_called_once_with([batch_id])
            opened.assert_called_once_with(batch_id)
        finally:
            page.close()


def test_snapshot_isolated_and_sync(setup):
    service,t,a,b=setup
    number=service.create(t,2,[{"username":"name","password":"secret"}],overrides={"headless_mode":False},
                          node_overrides={str(b):{"poll_interval":4}})
    before=read_snapshot(number)
    assert before["global_config"]["headless_mode"]=="0"
    assert "token" not in before["global_config"]
    assert "secret" not in str(before)
    db.task_tmpl_dao.update_by_id(t,{"login_interval":9})
    row=db.task_tmpl_node_mapping_dao.get_by_task_tmpl_id_and_node_id(t,a)
    db.task_tmpl_node_mapping_dao.update_by_id(row["id"],{"next_node_id":None})
    assert before==read_snapshot(number)
    changes=service.preview_sync([number])
    service.sync(changes)
    after=read_snapshot(number)
    assert after["task_tmpl"]["login_interval"]==9
    assert after["task_nodes"][0]["next_node_id"] is None
    assert after["task_nodes"][1]["node_params"]["poll_interval"]==4
    assert after["global_config"]["headless_mode"]=="0"


def test_busy_and_start_only_selected(setup):
    service,t,a,b=setup
    x=service.create(t,0,{})
    y=service.create(t,0,{})
    manager=TaskManager(Mock())
    def executor(configs, logger):
        fake=Mock(action_id=configs[0]["batch_info"]["action_id"])
        fake.batch_nos=[c["batch_no"] for c in configs]
        fake.releases={n:Mock(is_released=False) for n in fake.batch_nos}
        return fake
    with patch("src.frame.task_batch_executor.TaskBatchExecutor",side_effect=executor) as factory:
        manager.start_ids([x])
        assert factory.call_args.args[0][0]["batch_info"]["id"]==x
        assert db.task_batch_dao.get_by_id(y)["execute_status"]==0
        with pytest.raises(BusinessException):
            manager.start_ids([x])
        with pytest.raises(BusinessException):
            service.preview_sync([x])
        with pytest.raises(BusinessException):
            manager.reset_status([db.task_batch_dao.get_by_id(x)["batch_no"]])


def test_start_failure_retries_original(setup):
    service,t,_,_=setup
    x=service.create(t,0,{})
    manager=TaskManager(Mock())
    with patch("src.frame.task_batch_executor.TaskBatchExecutor",side_effect=RuntimeError("失败")):
        with pytest.raises(RuntimeError):
            manager.start_ids([x])
    assert db.task_batch_dao.get_by_id(x)["execute_status"]==0
    assert read_snapshot(x)


def test_legacy_conversion_preserves_original_globals_and_is_explicit(setup):
    service,t,_,_=setup
    with db.get_db_connection(write=True) as conn:
        x=conn.execute("""INSERT INTO tb_task_batch(task_tmpl_id,task_tmpl_name,business_type,
            project_id,project_name,user_info,user_mode,run_mode,batch_no,global_config)
            VALUES(?, 'old','learning',1,'P','{}',0,2,'legacy','{"headless_mode":"0"}')""",(t,)).lastrowid
    assert read_snapshot(x) is None
    with pytest.raises(BusinessException,match="旧版"):
        TaskManager(Mock()).start_ids([x])
    proposals=service.preview_sync([x])
    assert proposals[0][1] is None
    assert proposals[0][2]["global_config"]["headless_mode"]=="0"
    assert read_snapshot(x) is None
    service.sync(proposals)
    assert read_snapshot(x)["global_config"]["headless_mode"]=="0"


def test_save_scope_and_sync_conflicts(setup):
    service,t,a,b=setup
    x=service.create(t,0,{},overrides={"headless_mode":False,"default_login_interval":0},scope="template")
    assert db.data_dict_dao.get_by_key("headless_mode")["value"]=="1"
    y=service.create(t,0,{},overrides={"headless_mode":True},scope="global")
    assert read_snapshot(x)["global_config"]["headless_mode"]=="0"
    assert read_snapshot(y)["global_config"]["headless_mode"]=="1"
    z=service.create(t,0,{})
    assert read_snapshot(z)["global_config"]["headless_mode"]=="0"
    assert read_snapshot(z)["global_config"]["default_login_interval"]=="0"
    plans=service.preview_sync([x,y])
    db.task_tmpl_dao.update_by_id(t,{"name":"已更改"})
    with pytest.raises(BusinessException,match="变化"):
        service.sync(plans)
    assert read_snapshot(x)["task_tmpl"]["name"]=="示例"
    service.sync(service.preview_sync([y],keep_overrides=False),keep_overrides=False)
    assert not read_snapshot(y)["overrides"]
    assert read_snapshot(y)["global_config"]["headless_mode"]=="0"
    with pytest.raises(BusinessException,match="快照"):
        db.task_batch_dao.update_by_id(x,{"global_config":{"headless_mode":"1"}})


def test_excel_import_and_change(tmp_path):
    from openpyxl import Workbook, load_workbook
    path=tmp_path/"users.xlsx"
    book=Workbook()
    sheet=book.active
    sheet.append(["账号","密码","结果"])
    sheet.append(["user1","pw1",None])
    sheet.append(["user2","pw2",None])
    book.save(path)
    info=user_import_service.detect_columns(path,sheet.title)
    assert info["username_start_cell"]=="A2"
    users,errors=user_import_service.review_excel(info)
    assert len(users)==2 and not errors
    sig=user_import_service.signature(info)
    book=load_workbook(path)
    book.active["A3"]="user3"
    book.save(path)
    with pytest.raises(BusinessException):
        user_import_service.check_before_start(info,sig)
    assert user_import_service.parse_text("a,p\na,p")[1]
