"""应用启动时使用同一个写事务建表、升级和记录版本。"""
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from src.frame.common.exceptions import BusinessException


def _backup(path, version):
    folder = path.parent / "backups"
    folder.mkdir(exist_ok=True)
    name = f"{path.stem}-v{version}-{datetime.now():%Y%m%d-%H%M%S}-{uuid4().hex[:8]}.db"
    target = folder / name
    partial = target.with_suffix(".partial")
    # 迁移连接已持有写锁，另开只读连接备份，包含已提交的 WAL。
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as source, \
            closing(sqlite3.connect(partial)) as dest:
        source.backup(dest)
        if dest.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise BusinessException("数据库备份校验失败，已停止升级")
    partial.rename(target)
    return target


def _protect_config(conn, logger):
    # 旧版模板配置使用 INSERT OR REPLACE，但关联字段没有唯一索引。
    for table, key in (("tb_task_tmpl_config", "task_tmpl_id"), ("tb_data_dict", "key")):
        older = f"id NOT IN (SELECT MAX(id) FROM {table} GROUP BY {key})"
        if conn.execute(f"SELECT 1 FROM {table} WHERE {older} LIMIT 1").fetchone():
            archive = f"{table}_v0_duplicates"
            conn.execute(f"CREATE TABLE {archive} AS SELECT * FROM {table} WHERE {older}")
            count = conn.execute(f"DELETE FROM {table} WHERE {older}").rowcount
            logger.warning(f"{table} 重复项按最大 ID 保留，其余 {count} 条原始记录归档至 {archive}")
        indexes = conn.execute(f"PRAGMA index_list({table})").fetchall()
        if not any(idx[2] and not idx[4] and
                   [r[2] for r in conn.execute("SELECT * FROM pragma_index_info(?)", (idx[1],))] == [key]
                   for idx in indexes):
            conn.execute(f"CREATE UNIQUE INDEX uq_{table}_{key} ON {table}({key})")

    conn.execute("""
        CREATE TRIGGER protect_template_batches BEFORE DELETE ON tb_task_tmpl
        WHEN EXISTS (SELECT 1 FROM tb_task_batch WHERE task_tmpl_id = OLD.id)
        BEGIN
            SELECT RAISE(ABORT, '模板仍有关联批次，请改为停用模板');
        END
    """)


def _batch_configuration(conn, logger):
    conn.execute("""CREATE TABLE IF NOT EXISTS tb_batch_config_snapshot (
        batch_id INTEGER PRIMARY KEY REFERENCES tb_task_batch(id) ON DELETE CASCADE,
        payload TEXT NOT NULL,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        synced_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    )""")
    conn.execute("""CREATE TABLE IF NOT EXISTS tb_user_preference (
        key TEXT PRIMARY KEY, value TEXT NOT NULL
    )""")


def _workflow_layout(conn, logger):
    conn.execute("""CREATE TABLE IF NOT EXISTS tb_workflow_layout (
        task_tmpl_id INTEGER PRIMARY KEY REFERENCES tb_task_tmpl(id) ON DELETE CASCADE,
        positions TEXT NOT NULL DEFAULT '{}',
        updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    )""")


def _release_guard(conn, logger):
    # 通过连接能力检查拦截旧版写入，避免其按实时模板执行快照批次。
    for operation in ("INSERT", "UPDATE", "DELETE"):
        conn.execute(f"""CREATE TRIGGER guard_batch_{operation.lower()} BEFORE {operation} ON tb_task_batch
            WHEN monster_snapshot_writer() <> 1
            BEGIN SELECT RAISE(ABORT, '请使用支持配置快照的新版程序'); END""")


MIGRATIONS = (_protect_config, _batch_configuration, _workflow_layout, _release_guard)


def migrate(conn, schema, logger):
    """调用方负责事务。不要用 executescript，它会提前提交当前事务。"""
    if not conn.in_transaction:
        raise RuntimeError("数据库迁移需要独立写事务")
    tables = {row[0] for row in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
    version = 0
    if "tb_schema_version" in tables:
        version = conn.execute("SELECT COALESCE(MAX(version), 0) FROM tb_schema_version").fetchone()[0]
    if version > len(MIGRATIONS):
        raise BusinessException("数据库版本高于当前程序，请使用新版程序")
    path = conn.execute("PRAGMA database_list").fetchone()[2]
    if tables and path and version < len(MIGRATIONS):
        backup = _backup(Path(path), version)
        logger.info(f"升级前数据库已备份到 {backup}")

    statement = ""
    for line in schema.splitlines(keepends=True):
        statement += line
        if sqlite3.complete_statement(statement):
            conn.execute(statement)
            statement = ""
    if statement.strip():
        conn.execute(statement)
    conn.execute("""CREATE TABLE IF NOT EXISTS tb_schema_version (
        version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    )""")
    for index, step in enumerate(MIGRATIONS[version:], start=version + 1):
        step(conn, logger)
        conn.execute("INSERT INTO tb_schema_version (version) VALUES (?)", (index,))
