"""Release upgrade and rollback guards; all writes target temporary SQLite files."""
from contextlib import closing
import asyncio
import sqlite3
from unittest.mock import Mock,patch
import pytest

with patch.object(sqlite3,"connect",side_effect=AssertionError("导入不得连接业务库")):
    from src.frame.dao import base_db,migrations
    from src.frame.dao.db_manager import db
    from src.frame.services.batch_service import BatchService
    from src.frame.dto.driver_config import DriverConfigFormatter
    from src.frame.common.playwright_driver_manager import WebDriverManager


def test_previous_version_upgrade_guard_and_backup(tmp_path,monkeypatch):
    target=tmp_path/"upgrade.db"
    monkeypatch.setattr(base_db,"DB_FILE_PATH",str(target))
    current=migrations.MIGRATIONS
    with patch.object(migrations,"MIGRATIONS",current[:-1]):
        db.init_database()
    p=db.project_dao.add_one({"name":"P","remark":""})
    t=db.task_tmpl_dao.add_one(dict(project_id=p,domain="local",name="T",business_type="learning",login_interval=0))
    n=db.node_dao.add_one(dict(code="a",name="A",component_path="local",type="login"))
    db.task_tmpl_node_mapping_dao.update_by_task_tmpl_id(t,[{"node_id":n}],start_node_id=n)
    batch_id=BatchService().create(t,0,{})
    db.init_database()
    with closing(sqlite3.connect(target)) as old:
        assert old.execute("SELECT execute_status FROM tb_task_batch WHERE id=?",(batch_id,)).fetchone()[0]==0
        with pytest.raises(sqlite3.OperationalError,match="monster_snapshot_writer"):
            old.execute("UPDATE tb_task_batch SET action_id=99 WHERE id=?",(batch_id,))
        with pytest.raises(sqlite3.OperationalError,match="monster_snapshot_writer"):
            old.execute("DELETE FROM tb_task_batch WHERE id=?",(batch_id,))
    db.task_batch_dao.update_by_id(batch_id,{"priority":6})
    assert db.task_batch_dao.get_by_id(batch_id)["priority"]==6
    backup,=sorted((tmp_path/"backups").glob("*.db"))
    with closing(sqlite3.connect(backup)) as old:
        assert old.execute("SELECT MAX(version) FROM tb_schema_version").fetchone()[0]==len(current)-1
        assert old.execute("SELECT COUNT(*) FROM tb_batch_config_snapshot").fetchone()[0]==1
        assert not old.execute("SELECT 1 FROM sqlite_master WHERE name='guard_batch_update'").fetchone()


def test_browser_context_options_are_mutually_exclusive():
    manager=WebDriverManager(Mock())
    manager.get_screen_resolution=Mock(return_value=(1280,720))
    headless=asyncio.run(manager._set_context_options(DriverConfigFormatter.format({"headless_mode":"1"})))
    assert headless["viewport"]=={"width":1280,"height":720}
    assert not headless.get("no_viewport")
    headed=asyncio.run(manager._set_context_options(DriverConfigFormatter.format({"headless_mode":"0"})))
    assert headed["no_viewport"] is True and "viewport" not in headed
