import sqlite3
from unittest.mock import patch
import pytest

with patch.object(sqlite3,"connect",side_effect=AssertionError("导入不得连接业务库")):
    from src.frame.dao import base_db
    from src.frame.dao.db_manager import db
    from src.frame.services.workflow_service import WorkflowService
    from src.frame.services.template_service import TemplateService
    from src.frame.services.batch_service import BatchService
    from src.frame.services.snapshot_service import read
    from src.frame.common.exceptions import BusinessException


@pytest.fixture
def model(tmp_path,monkeypatch):
    monkeypatch.setattr(base_db,"DB_FILE_PATH",str(tmp_path/"config.db"))
    db.init_database()
    p=db.project_dao.add_one({"name":"项目","remark":""})
    t=db.task_tmpl_dao.add_one(dict(project_id=p,domain="mock",name="流程",business_type="learning",login_interval=4))
    a=db.node_dao.add_one(dict(code="a",name="登录",type="login",component_path="mock",node_params={"login_url":"mock"}))
    b=db.node_dao.add_one(dict(code="b",name="监控",type="monitor",component_path="mock"))
    c=db.node_dao.add_one(dict(code="c",name="查询",type="score",component_path="mock"))
    db.task_tmpl_node_mapping_dao.update_by_task_tmpl_id(t,[{"node_id":a,"next_node_id":b},
        {"node_id":b,"node_params":{"poll_interval":5,"custom":"保留","is_support_relogin":True,"relogin_node_id":a},
         "pre_node_id":a,"next_node_id":a}],start_node_id=a)
    return WorkflowService(),t,a,b,c


def test_load_legacy_cycle_layout_only_and_snapshot(model):
    service,t,a,b,c=model
    initial=service.load(t)
    assert initial.raw_layout is None
    assert initial.initial.nodes[b]["next_node_id"]==a
    assert initial.initial.relogin(b,initial.catalog)==(True,a)
    batch=BatchService().create(t,0,{})
    state=initial.initial.clone()
    state.positions[a]=(340,120)
    saved=service.save(initial,state)
    assert db.node_dao.get_by_task_tmpl_id(t,raw=True)==initial.original_rows
    assert initial.template==saved.template
    assert saved.initial.positions[a]==(340.,120.)
    state=saved.initial.clone()
    state.add(c,(500,200))
    state.connect(b,c)
    state.connect(c,a)
    state.connect_relogin(b,c)
    state.nodes[b]["bind_node_params"]={**state.bound(b),"poll_interval":9}
    saved=service.save(saved,state)
    assert saved.initial.nodes[b]["next_node_id"]==c
    assert saved.initial.relogin(b,saved.catalog)==(True,c)
    assert saved.initial.bound(b)["custom"]=="保留"
    assert saved.original_rows[0]["id"]==initial.original_rows[0]["id"]
    with db.get_db_connection() as conn:
        row=conn.execute("SELECT * FROM tb_task_batch WHERE id=?",(batch,)).fetchone()
        assert read(conn,row)["task_nodes"][1]["next_node_id"]==a


def test_remove_start_and_keep_unrelated(model):
    service,t,a,b,c=model
    session=service.load(t)
    draft=session.initial.clone()
    draft.remove(a,session.catalog)
    assert draft.start_node_id is None
    assert draft.nodes[b]["pre_node_id"] is None and draft.nodes[b]["next_node_id"] is None
    assert draft.relogin(b,session.catalog)==(False,None)
    assert draft.bound(b)["custom"]=="保留"
    errors,warnings=service.validate(draft,session.catalog)
    assert not errors and warnings
    saved=service.save(session,draft)
    assert len(saved.initial.nodes)==1
    assert db.node_dao.get_by_id(a)
    assert saved.template["start_node_id"] is None


def test_conflict_and_transaction_rollback(model):
    service,t,a,b,c=model
    baseline=service.load(t)
    draft=baseline.initial.clone()
    draft.add(c,(600,200))
    draft.connect(b,c)
    with db.get_db_connection(write=True) as conn:
        conn.execute("""CREATE TRIGGER fail_layout BEFORE INSERT ON tb_workflow_layout
            BEGIN SELECT RAISE(ABORT,'layout fail'); END""")
    with pytest.raises(sqlite3.IntegrityError):
        service.save(baseline,draft)
    assert service.load(t).original_rows==baseline.original_rows
    assert service.load(t).raw_layout is None
    assert c in draft.nodes
    with db.get_db_connection(write=True) as conn:
        conn.execute("DROP TRIGGER fail_layout")
    service.save(baseline,draft)
    with pytest.raises(BusinessException,match="其他窗口"):
        service.save(baseline,baseline.initial)


def test_repair_invalid_binding_and_copy_layout(model):
    service,t,a,b,c=model
    with db.get_db_connection(write=True) as conn:
        conn.execute("UPDATE tb_task_tmpl_node_mapping SET node_params='{' WHERE node_id=?",(b,))
    session=service.load(t)
    assert service.validate(session.initial,session.catalog)[0]
    draft=session.initial.clone()
    draft.nodes[b]["bind_node_params"]={"poll_interval":6}
    draft.positions[a]=(22,44)
    saved=service.save(session,draft)
    assert saved.initial.bound(b)=={"poll_interval":6}
    copied=TemplateService().copy(t,"副本")
    assert service.load(copied).initial.positions[a]==(22.,44.)


@pytest.fixture(scope="session")
def workflow_app():
    from PyQt5.QtWidgets import QApplication
    app=QApplication.instance() or QApplication(["workflow-test","-platform","offscreen"])
    if not isinstance(app,QApplication):
        pytest.skip("需要 QApplication 的独立图形测试进程")
    return app


def test_canvas_drag_connect_undo_and_failed_save(model,workflow_app):
    from PyQt5.QtCore import Qt,QPoint,QPointF,QEvent,QMimeData
    from PyQt5.QtGui import QMouseEvent,QDropEvent
    from PyQt5.QtTest import QTest
    from PyQt5.QtWidgets import QApplication,QMessageBox
    from src.ui.config_center.ui_workflow_editor import WorkflowEditor
    from src.ui.config_center.workflow_canvas import MIME
    service,t,a,b,c=model
    def events():
        for _ in range(4):
            workflow_app.processEvents()
            QTest.qWait(10)
    with patch.object(QMessageBox,"information"),patch.object(QMessageBox,"warning") as warning, \
            patch.object(QMessageBox,"question",return_value=QMessageBox.Yes):
        editor=WorkflowEditor(t,service=service)
        try:
            editor.show()
            events()
            mime=QMimeData()
            mime.setData(MIME,str(c).encode())
            point=editor.view.mapFromScene(QPointF(380,420))
            editor.view.dropEvent(QDropEvent(QPointF(point),Qt.CopyAction,mime,Qt.LeftButton,Qt.NoModifier))
            events()
            assert c in editor.state.nodes
            editor.view.fit_nodes()
            events()
            def connect(source,target,kind):
                item=editor.scene.items_by_id[source]
                dest=editor.scene.items_by_id[target]
                pos=editor.view.mapFromScene(item.port(kind))
                end=editor.view.mapFromScene(dest.mapToScene(QPointF(90,50)))
                QTest.mousePress(editor.view.viewport(),Qt.LeftButton,pos=pos)
                QTest.mouseMove(editor.view.viewport(),end,20)
                QTest.mouseRelease(editor.view.viewport(),Qt.LeftButton,pos=end)
                events()
            connect(b,c,"next")
            assert editor.state.nodes[b]["next_node_id"]==c
            connect(c,a,"relogin")
            assert editor.state.relogin(c,editor.session.catalog)==(True,a)
            before=editor.state.positions[c]
            item=editor.scene.items_by_id[c]
            pos=editor.view.mapFromScene(item.mapToScene(QPointF(80,45)))
            QTest.mousePress(editor.view.viewport(),Qt.LeftButton,pos=pos)
            for delta in (QPoint(20,15),QPoint(40,30),QPoint(60,50)):
                target=pos+delta
                event=QMouseEvent(QEvent.MouseMove,QPointF(target),QPointF(editor.view.viewport().mapToGlobal(target)),
                                  Qt.NoButton,Qt.LeftButton,Qt.NoModifier)
                QApplication.sendEvent(editor.view.viewport(),event)
            QTest.mouseRelease(editor.view.viewport(),Qt.LeftButton,pos=pos+QPoint(60,50))
            events()
            assert editor.state.positions[c]!=before
            editor.undo()
            events()
            assert editor.state.positions[c]==before
            editor.redo()
            events()
            assert editor.state.positions[c]!=before
            with patch.object(service,"save",side_effect=RuntimeError("保存故障")):
                assert not editor.save()
            assert c in editor.state.nodes and c not in service.load(t).initial.nodes
            assert warning.called
            assert editor.save()
            events()
            assert c in service.load(t).initial.nodes
        finally:
            with patch.object(QMessageBox,"question",return_value=QMessageBox.Discard):
                editor.close()
                events()
