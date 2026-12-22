"""配置保护回归测试。数据库导入、升级、失败注入均与本机业务库隔离。"""
import sqlite3
from contextlib import closing
from unittest.mock import Mock, patch

import pytest

# 即使将来误改为导入时升级，也不能触碰开发机上的配置库。
with patch.object(sqlite3, "connect", side_effect=AssertionError("导入期间不应打开数据库")):
    from src.frame.common.exceptions import BusinessException
    from src.frame.dao import base_db, migrations
    from src.frame.dao.db_manager import db


@pytest.fixture
def path(tmp_path, monkeypatch):
    target = tmp_path / "测试配置.db"
    monkeypatch.setattr(base_db, "DB_FILE_PATH", str(target))
    return target


@pytest.fixture
def setup_db(path):
    db.init_database()
    template = db.task_tmpl_dao.add_one(dict(project_id=1, domain="mock", name="测试",
                                             business_type="learning", login_interval=0))
    for code in ("A", "B", "C", "D"):
        db.node_dao.add_one(dict(code=code, name=code, component_path="mock", type="login"))
    db.task_tmpl_node_mapping_dao.update_by_task_tmpl_id(template, [
        {"node_id": 1, "node_params": {"delay": 5}, "next_node_id": 2},
        {"node_id": 2, "pre_node_id": 1},
    ], start_node_id=1)
    return template


def legacy(path):
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.executescript("""
            CREATE TABLE tb_data_dict(id INTEGER PRIMARY KEY,key TEXT,name TEXT,value TEXT,remark TEXT,
                                      update_time TEXT,create_time TEXT);
            CREATE TABLE tb_task_tmpl_config(id INTEGER PRIMARY KEY,task_tmpl_id INTEGER,
                                             task_tmpl_global_config_json TEXT,update_time TEXT);
            INSERT INTO tb_data_dict(id,key,name,value)
                VALUES(1,'a','旧','1'), (2,'a','新','2'), (3,'b','其他','3');
            INSERT INTO tb_task_tmpl_config(id,task_tmpl_id,task_tmpl_global_config_json)
                VALUES(4,1,'{"x":1}'), (6,1,'{"x":2}');
        """)


def test_migration_backs_up_before_ddl_and_runs_once(path):
    legacy(path)
    db.init_database()
    db.init_database()
    backup, = (path.parent / "backups").glob("*.db")
    with closing(sqlite3.connect(backup)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM tb_data_dict").fetchone()[0] == 3
        assert not conn.execute("SELECT 1 FROM sqlite_master WHERE name='tb_schema_version'").fetchone()
    with db.get_db_connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM tb_schema_version").fetchone()[0] == len(migrations.MIGRATIONS)
        assert conn.execute("SELECT value FROM tb_data_dict_v0_duplicates").fetchone()[0] == "1"
        assert conn.execute("SELECT id FROM tb_task_tmpl_config_v0_duplicates").fetchone()[0] == 4
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("INSERT INTO tb_data_dict(key,name) VALUES('a','重复')")
    assert db.task_tmpl_config_dao.get_by_task_tmpl_id(1) == {"x": 2}
    assert db.data_dict_dao.get_by_key("a")["value"] == "2"
    assert db.data_dict_dao.get_by_key("b")["value"] == "3"


def test_first_access_includes_committed_wal_and_migrates_once(path):
    legacy(path)
    with closing(sqlite3.connect(path)) as writer:
        writer.execute("PRAGMA wal_autocheckpoint=0")
        writer.execute("UPDATE tb_data_dict SET value='WAL' WHERE id=3")
        writer.commit()
        assert path.with_name(path.name + "-wal").stat().st_size > 0
        with patch.object(migrations, "_backup", wraps=migrations._backup) as backup:
            assert db.data_dict_dao.get_by_key("b")["value"] == "WAL"
            assert db.task_tmpl_config_dao.get_by_task_tmpl_id(1) == {"x": 2}
            backup.assert_called_once()
    copy, = (path.parent / "backups").glob("*.db")
    with closing(sqlite3.connect(copy)) as conn:
        assert conn.execute("SELECT value FROM tb_data_dict WHERE id=3").fetchone()[0] == "WAL"


def test_fresh_database_and_future_version(path):
    db.init_database()
    db.init_database()
    assert not (path.parent / "backups").exists()
    with db.get_db_connection() as conn:
        conn.execute("INSERT INTO tb_schema_version(version) VALUES(999)")
    with pytest.raises(BusinessException, match="版本"):
        db.init_database()


def test_backup_failure_prevents_upgrade(path):
    legacy(path)
    with patch.object(migrations, "_backup", side_effect=OSError("磁盘已满")):
        with pytest.raises(OSError):
            db.init_database()
    with db.get_db_connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM tb_data_dict").fetchone()[0] == 3
        assert not conn.execute("SELECT 1 FROM sqlite_master WHERE name='tb_schema_version'").fetchone()


def test_migration_failure_rolls_back_ddl_and_data(path):
    legacy(path)

    def fail(conn, logger):
        raise RuntimeError("模拟升级中断")

    with patch.object(migrations, "MIGRATIONS", migrations.MIGRATIONS + (fail,)):
        with pytest.raises(RuntimeError, match="中断"):
            db.init_database()
    with db.get_db_connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM tb_data_dict").fetchone()[0] == 3
        assert not conn.execute("SELECT 1 FROM sqlite_master WHERE name='tb_schema_version'").fetchone()
    db.init_database()
    assert db.data_dict_dao.get_by_key("a")["value"] == "2"


def test_incremental_save_and_patch_keep_existing_links(setup_db):
    dao = db.task_tmpl_node_mapping_dao
    old = dao.get_by_task_tmpl_id_and_node_id(setup_db, 1)
    for _ in range(2):
        dao.update_by_task_tmpl_id(setup_db, [{"node_id": 3}, {"node_id": 1}])
    assert len(dao.get_task_node_mapping(setup_db)) == 3
    assert dao.get_by_task_tmpl_id_and_node_id(setup_db, 1) == old
    assert db.task_tmpl_dao.get_by_id(setup_db)["start_node_id"] == 1
    dao.update_by_id(old["id"], {"bind_node_params": '{"delay":9}'})
    assert dao.get_by_task_tmpl_id_and_node_id(setup_db, 1)["next_node_id"] == 2
    dao.update_task_node_topology(setup_db, 1, "", 3)
    assert dao.get_task_node_params(setup_db, 1) == {"delay": 9}


def test_save_rolls_back_links_and_start_on_failure(setup_db):
    dao = db.task_tmpl_node_mapping_dao
    before = dao.get_task_node_mapping(setup_db)
    with pytest.raises(BusinessException, match="下一步"):
        dao.update_by_task_tmpl_id(setup_db, [
            {"node_id": 3}, {"node_id": 1, "next_node_id": 4}
        ], start_node_id=3)
    assert dao.get_task_node_mapping(setup_db) == before
    assert db.task_tmpl_dao.get_by_id(setup_db)["start_node_id"] == 1
    with db.get_db_connection() as conn:
        conn.execute("""CREATE TRIGGER fail_start BEFORE UPDATE OF start_node_id ON tb_task_tmpl
            BEGIN SELECT RAISE(ABORT, '写入中断'); END""")
    with pytest.raises(sqlite3.IntegrityError):
        dao.update_by_task_tmpl_id(setup_db, [{"node_id": 3}], start_node_id=3)
    assert dao.get_task_node_mapping(setup_db) == before


def test_remove_checks_start_links_and_relogin(setup_db):
    dao = db.task_tmpl_node_mapping_dao
    a = dao.get_by_task_tmpl_id_and_node_id(setup_db, 1)["id"]
    b = dao.get_by_task_tmpl_id_and_node_id(setup_db, 2)["id"]
    with pytest.raises(BusinessException, match="下一步"):
        dao.delete_by_ids([b])
    with pytest.raises(BusinessException, match="起始节点"):
        db.task_tmpl_dao.update_start_node_id(setup_db, 4)
    with pytest.raises(BusinessException, match="引用"):
        db.node_dao.delete_by_ids([1, 4])
    assert db.node_dao.get_by_id(4)
    dao.update_by_id(a, {"next_node_id": "", "node_params": {"is_support_relogin": True, "relogin_node_id": 2}})
    with pytest.raises(BusinessException, match="重登"):
        dao.delete_by_ids([b])
    dao.update_by_id(a, {"bind_node_params": {}})
    dao.delete_by_ids([b])
    assert len(dao.get_task_node_mapping(setup_db)) == 1


def test_remove_start_clears_references_and_keeps_node_definition(setup_db):
    dao = db.task_tmpl_node_mapping_dao
    a = dao.get_by_task_tmpl_id_and_node_id(setup_db, 1)["id"]
    b = dao.get_by_task_tmpl_id_and_node_id(setup_db, 2)["id"]
    dao.update_by_id(b, {"next_node_id": 1, "node_params": {
        "is_support_relogin": True, "relogin_node_id": 1, "delay": 9}})
    dao.delete_by_ids([a])
    assert db.task_tmpl_dao.get_by_id(setup_db)["start_node_id"] is None
    row, = db.node_dao.get_by_task_tmpl_id(setup_db)
    assert row["node_id"] == 2
    assert row["pre_node_id"] is None and row["next_node_id"] is None
    assert row["node_params"] == {"is_support_relogin": False, "relogin_node_id": None, "delay": 9}
    assert db.node_dao.get_by_id(1)
    db.task_tmpl_dao.update_start_node_id(setup_db, 2)
    dao.delete_by_ids([b])
    assert db.task_tmpl_dao.get_by_id(setup_db)["start_node_id"] is None


def test_remove_start_rolls_back_if_other_selected_node_is_referenced(setup_db):
    dao = db.task_tmpl_node_mapping_dao
    dao.update_by_task_tmpl_id(setup_db, [{"node_id": 3, "next_node_id": 2}])
    a = dao.get_by_task_tmpl_id_and_node_id(setup_db, 1)["id"]
    b = dao.get_by_task_tmpl_id_and_node_id(setup_db, 2)["id"]
    with pytest.raises(BusinessException, match="下一步"):
        dao.delete_by_ids([a, b])
    assert db.task_tmpl_dao.get_by_id(setup_db)["start_node_id"] == 1
    assert len(dao.get_task_node_mapping(setup_db)) == 3


def test_cycle_allowed(setup_db):
    dao = db.task_tmpl_node_mapping_dao
    dao.update_by_task_tmpl_id(setup_db, [{"node_id": 2, "next_node_id": 1}])
    assert dao.get_by_task_tmpl_id_and_node_id(setup_db, 2)["next_node_id"] == 1


def test_template_delete_cannot_cascade_to_batches(setup_db):
    other = db.task_tmpl_dao.add_one(dict(project_id=1, domain="mock", name="空模板",
                                         business_type="learning", login_interval=0))
    with db.get_db_connection() as conn:
        conn.execute("""INSERT INTO tb_task_batch(task_tmpl_id,task_tmpl_name,business_type,project_id,
                     project_name,user_info,priority,queue_time,execute_status,user_mode,run_mode,batch_no)
                     VALUES(?,'测试','learning',1,'测试','','5',CURRENT_TIMESTAMP,2,0,2,'b1')""", (setup_db,))
    with pytest.raises(BusinessException, match="关联批次"):
        db.task_tmpl_dao.delete_by_ids([other, setup_db])
    assert db.task_tmpl_dao.get_by_id(other)
    assert db.task_tmpl_dao.delete_by_id(other)
    with pytest.raises(sqlite3.IntegrityError, match="关联批次"):
        with db.get_db_connection() as conn:
            conn.execute("DELETE FROM tb_task_tmpl WHERE id=?", (setup_db,))
    assert db.task_batch_dao.get_by_batch_no("b1")["global_config"] == {}
    with pytest.raises(BusinessException):
        db.task_batch_dao.update_by_batch_no("b1", {"global_config": "[1]"})
    with db.get_db_connection() as conn:
        conn.execute("UPDATE tb_task_batch SET global_config='{' WHERE batch_no='b1'")
    with pytest.raises(BusinessException, match="b1"):
        db.task_batch_dao.get_by_batch_no("b1")
    db.task_batch_dao.update_by_batch_no("b1", {"global_config": {"x": 3}})
    assert db.task_batch_dao.get_by_batch_no("b1")["global_config"] == {"x": 3}


def test_unique_config_keys_and_atomic_template_update(setup_db):
    data = db.data_dict_dao
    data.add_one({"key": "alpha", "name": "甲", "value": "1"})
    beta = data.add_one({"key": "beta", "name": "乙", "value": "2"})
    with pytest.raises(BusinessException):
        data.add_one({"key": " alpha ", "name": "重复", "value": "3"})
    with pytest.raises(BusinessException):
        data.update_data_dict(beta, {"key": "alpha"})
    tmpl = db.task_tmpl_config_dao
    tmpl.save_task_tmpl_config(setup_db, {"x": 1})
    tmpl.update_single_config_item(setup_db, "y", "值")
    assert tmpl.get_by_task_tmpl_id(setup_db) == {"x": 1, "y": "值"}
    with db.get_db_connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM tb_task_tmpl_config").fetchone()[0] == 1
        conn.execute("UPDATE tb_task_tmpl_config SET task_tmpl_global_config_json='bad'")
    with pytest.raises(BusinessException, match="模板"):
        tmpl.update_single_config_item(setup_db, "z", 1)
    with db.get_db_connection() as conn:
        assert conn.execute("SELECT task_tmpl_global_config_json FROM tb_task_tmpl_config").fetchone()[0] == "bad"


@pytest.mark.parametrize("bad", ["[1]", "{", "null", '{"x":1,"x":2}', '{"x":NaN}'])
def test_invalid_config_never_overwrites_good_values(setup_db, bad):
    dao = db.task_tmpl_node_mapping_dao
    with pytest.raises(BusinessException, match="JSON"):
        dao.update_task_node_params(setup_db, 1, bad)
    assert dao.get_task_node_params(setup_db, 1) == {"delay": 5}
    with pytest.raises(BusinessException, match="JSON"):
        db.node_dao.update_by_id(1, {"node_params": bad})
    assert db.node_dao.get_by_id(1)["node_params"] == {}


def test_ui_add_only_selected_and_no_selection_is_safe(setup_db):
    from src.ui.config_center import ui_node
    page = Mock(task_tmpl_id=setup_db, task_node_mapping_dao=db.task_tmpl_node_mapping_dao)
    with patch.object(ui_node, "QMessageBox"):
        page.get_selected_rows.return_value = []
        ui_node.UINodeInTaskConfigPage.save_task_config(page)
        page.chosen_node_signal.emit.assert_not_called()
        page.get_selected_rows.return_value = [{"id": 3, "node_params": "ignored"}]
        ui_node.UINodeInTaskConfigPage.save_task_config(page)
        page.chosen_node_signal.emit.assert_called_once()
    assert db.task_tmpl_dao.get_by_id(setup_db)["start_node_id"] == 1
    assert len(db.node_dao.get_by_task_tmpl_id(setup_db)) == 3


def test_editor_can_repair_invalid_rows_one_at_a_time(setup_db):
    from src.ui.config_center.ui_task_tmpl_node_mapping import UITaskNodeMapping
    with db.get_db_connection(write=True) as conn:
        conn.execute("UPDATE tb_task_tmpl_node_mapping SET node_params='{'")
    page = Mock(task_tmpl_id=setup_db, node_dao=db.node_dao)
    for node_id in [1, 2]:
        with pytest.raises(BusinessException, match="JSON"):
            db.node_dao.get_by_task_tmpl_id(setup_db)
        rows, _ = UITaskNodeMapping.get_records(page, {})
        row = next(item for item in rows if item["node_id"] == node_id)
        assert row["bind_node_params"] == "{" and "JSON" in row["param_error"]
        db.task_tmpl_node_mapping_dao.update_by_id(row["id"], {"bind_node_params": '{"ok":true}'})
    rows = db.node_dao.get_by_task_tmpl_id(setup_db)
    assert [row["node_params"] for row in rows] == [{"ok": True}, {"ok": True}]


def test_draft_requires_start_before_execution(setup_db):
    from src.frame.task_manager import TaskManager
    manager = TaskManager(Mock())
    batch = {"task_tmpl_id": setup_db, "priority": 1, "execute_status": 0, "batch_no": "b1"}
    db.task_tmpl_dao.update_start_node_id(setup_db, None)
    with pytest.raises(BusinessException, match="起始节点"):
        manager.load_config([batch])
    db.task_tmpl_dao.update_start_node_id(setup_db, 2)
    config, = manager.load_config([batch])
    assert config["task_tmpl"]["start_node_id"] == 2
    assert config["task_nodes"][0]["node_params"] == {"delay": 5}


def test_template_editor_preserves_raw_values(setup_db, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PyQt5.QtWidgets import QApplication, QDialog, QMessageBox, QPushButton
    from src.frame.base.ui.base_table_widget import BaseTableWidget
    from src.ui.config_center.ui_task_tmpl import UITaskTmpl
    app = QApplication.instance() or QApplication([])
    if not isinstance(app, QApplication):
        pytest.skip("当前进程已创建 QCoreApplication，请独立运行配置测试")
    db.project_dao.add_one({"name": "项目一", "remark": ""})
    db.project_dao.add_one({"name": "项目二", "remark": ""})
    original = dict(project_id=2, business_type="exam", start_mode=0, status=0,
                    is_quit_browser_when_finished=0, start_node_id=1)
    db.task_tmpl_dao.update_by_id(setup_db, original)
    with patch.object(BaseTableWidget, "first_load_data"), patch.object(QDialog, "exec_"), \
            patch.object(QMessageBox, "warning") as warning:
        page = UITaskTmpl()
        page.do_update = Mock()
        data = db.task_tmpl_dao.get_by_id(setup_db)
        page.render_edit_dialog(0, data, page.get_edit_metadata())
        page.edit_fields["name"].widget.setText("新名称")
        save = next(w for w in page.edit_dialog.findChildren(QPushButton) if w.text() == "保存")
        save.click()
        warning.assert_not_called()
        page.do_update.assert_called_once()
        record_id, changes = page.do_update.call_args.args
        assert record_id == setup_db
        db.task_tmpl_dao.update_by_id(record_id, changes)
        result = db.task_tmpl_dao.get_by_id(record_id)
        assert result["name"] == "新名称"
        assert {key: result[key] for key in original} == original
        page.close()
