# scheduled_log_dao.py

from typing import Dict, Optional, Any, List, Tuple

from src.frame.common.decorator.singleton import singleton
from src.frame.common.exceptions import BusinessException
from src.frame.dao.base_db import BaseDB


@singleton
class ScheduledLogDAO(BaseDB):
    """tb_scheduled_log 表专属操作类"""

    def get_init_sql(self) -> str:
        """返回完整的建表/索引/触发器SQL"""
        sql = """
CREATE TABLE IF NOT EXISTS tb_scheduled_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER NOT NULL,
    execution_time TIMESTAMP NOT NULL,
    status INTEGER NOT NULL,
    result TEXT,
    exception TEXT,
    duration REAL,
    total_user INTEGER DEFAULT 0,
    success_user INTEGER DEFAULT 0,
    fail_user INTEGER DEFAULT 0,
    create_time TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (task_id) REFERENCES tb_scheduled_task(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_tb_scheduled_log_task_id ON tb_scheduled_log(task_id);
CREATE INDEX IF NOT EXISTS idx_tb_scheduled_log_execution_time ON tb_scheduled_log(execution_time);
"""
        return sql.strip()

    def add_one(self, log: Dict[str, Any]) -> int:
        """插入单条日志记录"""
        sql = """INSERT INTO tb_scheduled_log 
                 (task_id, execution_time, status, result, exception, duration, total_user, success_user, fail_user) 
                 VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)"""
        params = (
            log.get("task_id"),
            log.get("execution_time"),
            log.get("status"),
            log.get("result"),
            log.get("exception"),
            log.get("duration"),
            log.get("total_user", 0),
            log.get("success_user", 0),
            log.get("fail_user", 0)
        )
        with self.get_db_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(sql, params)
            return cursor.lastrowid

    def get_by_id(self, log_id: int) -> Optional[Dict[str, Any]]:
        """根据主键ID获取日志记录"""
        sql = "SELECT * FROM tb_scheduled_log WHERE id = ?"
        with self.get_db_connection() as conn:
            row = conn.execute(sql, (log_id,)).fetchone()
            return self.dict_from_row(row)

    def get_by_task_id(self, task_id: int) -> List[Dict[str, Any]]:
        """根据任务ID查询日志记录"""
        sql = "SELECT * FROM tb_scheduled_log WHERE task_id = ? ORDER BY execution_time DESC"
        with self.get_db_connection() as conn:
            rows = conn.execute(sql, (task_id,)).fetchall()
            return [self.dict_from_row(row) for row in rows]

    def update_by_id(self, log_id: int, update_info: Dict[str, Any]):
        """通用更新方法：支持更新任意字段（主键id除外）"""
        if "id" in update_info:
            raise ValueError("日志主键ID不可修改！")

        record = self.get_by_id(log_id)
        if not record:
            raise BusinessException("日志记录不存在！")

        update_fields = []
        params = []
        for field, value in update_info.items():
            update_fields.append(f"{field} = ?")
            params.append(value)
        if update_fields:
            update_fields.append("update_time = datetime('now', 'localtime')")
        params.append(log_id)
        sql = f"UPDATE tb_scheduled_log SET {','.join(update_fields)} WHERE id = ?"
        with self.get_db_connection() as conn:
            conn.execute(sql, params)

    def delete_by_id(self, log_id: int) -> bool:
        """删除日志记录"""
        sql = "DELETE FROM tb_scheduled_log WHERE id = ?"
        try:
            with self.get_db_connection() as conn:
                conn.execute(sql, (log_id,))
            return True
        except Exception as e:
            self.logger.exception(f"删除日志记录失败 | 日志ID：{log_id}")
            return False

    def get_all(self) -> List[Dict[str, Any]]:
        """查询所有日志记录"""
        sql = "SELECT * FROM tb_scheduled_log ORDER BY execution_time DESC"
        with self.get_db_connection() as conn:
            rows = conn.execute(sql).fetchall()
            return [self.dict_from_row(row) for row in rows]
