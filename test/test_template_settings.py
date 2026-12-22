import sqlite3
from unittest.mock import patch
import pytest

with patch.object(sqlite3,"connect",side_effect=AssertionError("导入不得连接业务库")):
    from src.frame.dao import base_db
    from src.frame.dao.db_manager import db
    from src.frame.common.exceptions import BusinessException
    from src.frame.services.settings_service import SettingsService
    from src.frame.services.template_service import TemplateService
    from src.frame.services.batch_service import BatchService
    from src.frame.services.snapshot_service import read


@pytest.fixture
def model(tmp_path,monkeypatch):
    monkeypatch.setattr(base_db,"DB_FILE_PATH",str(tmp_path/"config.db"))
    db.init_database()
    p=db.project_dao.add_one({"name":"项目","remark":""})
    t=db.task_tmpl_dao.add_one(dict(project_id=p,domain="mock",name="模板一",business_type="learning",login_interval=4))
    a=db.node_dao.add_one(dict(code="a",name="a",type="login",component_path="mock",node_params={"login_url":"mock"}))
    b=db.node_dao.add_one(dict(code="b",name="b",type="monitor",component_path="mock"))
    db.task_tmpl_node_mapping_dao.update_by_task_tmpl_id(t,[{"node_id":a,"next_node_id":b},
        {"node_id":b,"node_params":{"poll_interval":5},"pre_node_id":a}],start_node_id=a)
    return TemplateService(),SettingsService(),t,a,b


def test_copy_independent_and_archive_preserves_snapshot(model):
    templates,settings,t,a,b=model
    db.task_tmpl_config_dao.save_task_tmpl_config(t,{"headless_mode":False,"unknown":{"a":1}})
    batch=BatchService().create(t,0,{})
    new=templates.copy(t,"模板副本")
    copied=db.task_tmpl_dao.get_by_id(new)
    assert copied["start_node_id"]==a and copied["status"]==0
    original=db.node_dao.get_by_task_tmpl_id(t)
    duplicate=db.node_dao.get_by_task_tmpl_id(new)
    assert [r["node_id"] for r in original]==[r["node_id"] for r in duplicate]
    assert {r["id"] for r in original}.isdisjoint({r["id"] for r in duplicate})
    db.task_tmpl_node_mapping_dao.update_by_id(duplicate[1]["id"],{"bind_node_params":{"poll_interval":10}})
    assert db.node_dao.get_by_task_tmpl_id(t)[1]["node_params"]["poll_interval"]==5
    db.task_tmpl_config_dao.update_single_config_item(new,"unknown",{"a":2})
    assert db.task_tmpl_config_dao.get_by_task_tmpl_id(t)["unknown"]=={"a":1}
    templates.set_status([new],1)
    templates.toggle_favorite(new)
    assert templates.list({"favorite":1})[0][0]["id"]==new
    templates.set_status([t],2)
    assert templates.list({"status":2})[0][0]["id"]==t
    with pytest.raises(BusinessException):
        BatchService().create(t,0,{})
    with db.get_db_connection() as conn:
        row=conn.execute("SELECT * FROM tb_task_batch WHERE id=?",(batch,)).fetchone()
        assert read(conn,row)["task_tmpl"]["status"]==1


def test_copy_rollback_and_draft(model):
    templates,_,t,_,_=model
    with db.get_db_connection(write=True) as conn:
        conn.execute("""CREATE TRIGGER reject_copy BEFORE INSERT ON tb_task_tmpl_node_mapping
          WHEN NEW.task_tmpl_id<>1 BEGIN SELECT RAISE(ABORT,'forced'); END""")
    with pytest.raises(sqlite3.IntegrityError):
        templates.copy(t,"失败副本")
    assert templates.list({"name":"失败副本"})[1]==0
    p=db.task_tmpl_dao.get_by_id(t)["project_id"]
    draft=templates.create_draft({"name":"新模板","domain":"mock","business_type":"learning","project_id":p})
    assert db.task_tmpl_dao.get_by_id(draft)["status"]==0
    with pytest.raises(BusinessException,match="起点"):
        templates.set_status([draft],1)


def test_copy_dialog_suggests_available_template_names(model):
    from PyQt5.QtWidgets import QApplication, QInputDialog, QMessageBox
    from src.ui.config_center.ui_template_manager import TemplateManagerPage

    templates, _, template_id, _, _ = model
    source = db.task_tmpl_dao.get_by_id(template_id)
    app = QApplication.instance() or QApplication(["template-test", "-platform", "offscreen"])
    if not isinstance(app, QApplication):
        pytest.skip("需要 QApplication 的独立图形测试进程")

    def accept_suggestion(*args, text):
        return text, True

    def accept_after_another_copy(*args, text):
        templates.copy(template_id)
        return text, True

    with patch.object(TemplateManagerPage, "first_load_data"), \
            patch.object(TemplateManagerPage, "async_refresh_table"), \
            patch.object(QInputDialog, "getText", side_effect=accept_suggestion) as get_text, \
            patch.object(QMessageBox, "information"), patch.object(QMessageBox, "warning") as warning:
        page = TemplateManagerPage()
        try:
            page.copy_template(source)
            assert get_text.call_args.kwargs["text"] == "模板一（副本）"
            first = db.task_tmpl_dao.get_by_name("模板一（副本）")
            templates.set_status([first["id"]], 2)

            page.copy_template(source)
            assert get_text.call_args.kwargs["text"] == "模板一（副本2）"
            assert db.task_tmpl_dao.get_by_name("模板一（副本2）")["status"] == 0

            get_text.side_effect = accept_after_another_copy
            page.copy_template(source)
            assert get_text.call_args.kwargs["text"] == "模板一（副本3）"
            assert db.task_tmpl_dao.get_by_name("模板一（副本4）")["status"] == 0

            get_text.side_effect = None
            get_text.return_value = "手动命名的副本", True
            page.copy_template(source)
            assert db.task_tmpl_dao.get_by_name("手动命名的副本")["status"] == 0
            warning.assert_not_called()
            with pytest.raises(BusinessException, match="模板名称已存在"):
                templates.copy(template_id, "手动命名的副本")
        finally:
            page.close()


def test_template_status_menu_actions(model):
    from PyQt5.QtWidgets import QApplication, QCheckBox, QMessageBox, QPushButton
    from src.ui.config_center.ui_template_manager import TemplateManagerPage

    templates, _, template_id, _, _ = model
    templates.set_status([template_id], 0)
    app = QApplication.instance() or QApplication(["template-test", "-platform", "offscreen"])
    if not isinstance(app, QApplication):
        pytest.skip("需要 QApplication 的独立图形测试进程")

    with patch("sys.excepthook") as exception_hook, \
            patch.object(QMessageBox, "warning") as warning, \
            patch.object(QMessageBox, "question") as confirm:
        page = TemplateManagerPage()

        def finish_refresh():
            for worker in list(page.async_task_scheduler.workers.values()):
                assert worker.wait(5000)
            app.processEvents()

        try:
            finish_refresh()
            menu_button = next(button for button in page.findChildren(QPushButton) if button.text() == "模板操作")
            actions = {action.text(): action for action in menu_button.menu().actions()}
            for title, status in (("启用选中模板", 1), ("停用选中模板", 0), ("归档选中模板", 2)):
                page.table.cellWidget(0, 0).findChild(QCheckBox).setChecked(True)
                if status == 2:
                    confirm.return_value = QMessageBox.No
                    actions[title].trigger()
                    assert db.task_tmpl_dao.get_by_id(template_id)["status"] == 0
                    confirm.return_value = QMessageBox.Yes
                actions[title].trigger()
                exception_hook.assert_not_called()
                warning.assert_not_called()
                finish_refresh()
                assert db.task_tmpl_dao.get_by_id(template_id)["status"] == status
                assert page.get_all_rows()[0]["status"] == status
                assert page.get_selected_rows() == []
            assert confirm.call_count == 2
        finally:
            page.close()


def test_template_column_width_survives_refresh(model):
    from PyQt5.QtCore import QEvent, QPoint, Qt
    from PyQt5.QtGui import QMouseEvent
    from PyQt5.QtTest import QTest
    from PyQt5.QtWidgets import QApplication, QHeaderView
    from src.ui.config_center.ui_template_manager import TemplateManagerPage

    app = QApplication.instance() or QApplication(["template-test", "-platform", "offscreen"])
    if not isinstance(app, QApplication):
        pytest.skip("需要 QApplication 的独立图形测试进程")

    page = TemplateManagerPage()

    def finish_refresh():
        for worker in list(page.async_task_scheduler.workers.values()):
            assert worker.wait(5000)
        app.processEvents()

    try:
        page.resize(920, 550)
        page.show()
        finish_refresh()
        table = page.table
        header = table.horizontalHeader()
        assert all(header.sectionResizeMode(column) == QHeaderView.Interactive
                   for column in range(header.count()) if not table.isColumnHidden(column))
        name_column = next(i for i, column in enumerate(page._table_headers) if column.field_name == "name")
        width = table.columnWidth(name_column)
        viewport = header.viewport()
        start = QPoint(header.sectionViewportPosition(name_column) + width - 1, viewport.height() // 2)
        end = QPoint(viewport.width() - 5, start.y())
        QTest.mousePress(viewport, Qt.LeftButton, pos=start)
        app.sendEvent(viewport, QMouseEvent(QEvent.MouseMove, end, Qt.NoButton, Qt.LeftButton, Qt.NoModifier))
        QTest.mouseRelease(viewport, Qt.LeftButton, pos=end)
        resized_width = table.columnWidth(name_column)
        assert resized_width > width
        assert table.horizontalScrollBar().maximum() > 0

        page.async_refresh_table()
        finish_refresh()
        assert table.columnWidth(name_column) == resized_width
    finally:
        page.close()


def test_settings_atomic_and_search_metadata(model):
    _,settings,t,_,_=model
    general={"name":"报表目录","value":"D:/exports","remark":"证书保存","group":"文件目录"}
    rows,groups,_=settings.load()
    settings.save_editor(rows,groups,{"headless_mode":False},{"custom_dir":general})
    rows,groups,_=settings.load()
    assert rows["headless_mode"]["value"]=="0"
    assert groups["custom_dir"]=="文件目录"
    settings.favorite("custom_dir",True)
    assert "custom_dir" in settings.load()[2]
    batch=BatchService().create(t,0,{})
    settings.save_changes({"headless_mode":True},settings.business_values())
    with pytest.raises(BusinessException,match="其他窗口"):
        settings.save_editor(rows,groups,{"headless_mode":False},{"custom_dir":None})
    assert "custom_dir" in settings.load()[0]
    with db.get_db_connection() as conn:
        row=conn.execute("SELECT * FROM tb_task_batch WHERE id=?",(batch,)).fetchone()
        assert read(conn,row)["global_config"]["headless_mode"]=="0"
    new_rows,new_groups,_=settings.load()
    settings.save_editor(new_rows,new_groups,{},{"custom_dir":None})
    assert "custom_dir" not in settings.load()[0]


def test_template_defaults_inheritance_and_legacy_nested(model):
    templates,settings,t,_,_=model
    settings.save_changes({"default_login_interval":8,"headless_mode":True}, {})
    db.task_tmpl_config_dao.save_task_tmpl_config(t,{"driver_config":{"headless_mode":False,"incognito_mode":"0"},"custom":5})
    row,raw,g,inherit,effective=templates.defaults(t)
    assert effective.values["headless_mode"] is False
    templates.save_defaults(t,row,raw,g,{"default_login_interval":0},{"headless_mode"},
                            {"driver_config":raw["driver_config"],"custom":5})
    row,raw,g,inherit,effective=templates.defaults(t)
    assert effective.values["default_login_interval"]==0
    assert effective.values["headless_mode"] is True
    assert effective.values["incognito_mode"] is False
    assert raw["custom"]==5
    templates.save_defaults(t,row,raw,g,{},{"default_login_interval"},
                            {"driver_config":raw["driver_config"],"custom":5})
    assert templates.defaults(t)[4].values["default_login_interval"]==8


def test_repair_invalid_legacy_parameters(model):
    templates,settings,t,_,_=model
    with db.get_db_connection(write=True) as conn:
        conn.execute("INSERT INTO tb_task_tmpl_config(task_tmpl_id,task_tmpl_global_config_json) VALUES (?,?)",(t,"{"))
    with pytest.raises(BusinessException):
        templates.defaults(t)
    with pytest.raises(BusinessException):
        templates.repair_raw(t,"{",'{"headless_mode":"invalid"}')
    assert templates.raw_config(t)=="{"
    templates.repair_raw(t,"{",'{"headless_mode":false}')
    assert templates.defaults(t)[4].values["headless_mode"] is False
