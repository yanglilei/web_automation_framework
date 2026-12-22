from typing import Dict, Any

from src.frame.dao.base_db import BaseDB, config_object


class TaskTmplConfigDAO(BaseDB):
    """tb_task_tmpl_config 表专属操作类"""

    def get_init_sql(self):
        sql = """
        -- 任务模板全局配置表
CREATE TABLE IF NOT EXISTS tb_task_tmpl_config (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_tmpl_id INTEGER NOT NULL UNIQUE,
    task_tmpl_global_config_json TEXT NOT NULL DEFAULT '{}',
    create_time TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    update_time TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (task_tmpl_id) REFERENCES tb_task_tmpl(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_tb_task_tmpl_config_task_tmpl_id ON tb_task_tmpl_config(task_tmpl_id);"""
        return sql.strip()

    def save_task_tmpl_config(self, task_tmpl_id: int, config_dict: Dict[str, Any]) -> bool:
        return self.update_task_tmpl_config(task_tmpl_id, config_dict, is_cover=True)

    @staticmethod
    def _read(conn, task_tmpl_id):
        row = conn.execute("SELECT task_tmpl_global_config_json FROM tb_task_tmpl_config WHERE task_tmpl_id=?",
                           (task_tmpl_id,)).fetchone()
        return config_object(row[0], f"模板 {task_tmpl_id} 配置") if row else {}

    def get_by_task_tmpl_id(self, task_tmpl_id: int) -> Dict[str, Any]:
        with self.get_db_connection() as conn:
            return self._read(conn, task_tmpl_id)

    def get_single_task_tmpl_config(self, task_tmpl_id: int, config_key: str) -> Dict[str, Any]:
        return self.get_by_task_tmpl_id(task_tmpl_id).get(config_key, {})

    def update_task_tmpl_config(self, task_tmpl_id: int, new_config: Dict[str, Any], is_cover: bool = False) -> bool:
        config = config_object(new_config, f"模板 {task_tmpl_id} 配置")
        if "task_tmpl_id" in config:
            raise ValueError("任务模板配置主键 task_tmpl_id 不可修改")
        with self.get_db_connection(write=True) as conn:
            if not is_cover:
                config = {**self._read(conn, task_tmpl_id), **config}
            conn.execute("""INSERT INTO tb_task_tmpl_config (task_tmpl_id,task_tmpl_global_config_json)
                VALUES (?,?) ON CONFLICT(task_tmpl_id) DO UPDATE SET
                task_tmpl_global_config_json=excluded.task_tmpl_global_config_json,
                update_time=CURRENT_TIMESTAMP""", (task_tmpl_id, self.json_serialize(config)))
        return True

    def update_single_config_item(self, task_tmpl_id: int, config_key: str, item_value: Dict | str) -> bool:
        return self.update_task_tmpl_config(task_tmpl_id, {config_key: item_value})

    # ========== ✅ 新增：标准删除方法（完整CRUD必备） ==========
    def delete_task_tmpl_config(self, task_tmpl_id: str) -> bool:
        """
        删除指定任务模板的全局配置
        ✅ 备注：删除tb_task_tmpl任务模板时，会触发外键级联删除此表数据；此方法用于手动单独删除
        """
        sql = "DELETE FROM tb_task_tmpl_config WHERE task_tmpl_id = ?"
        try:
            with self.get_db_connection() as conn:
                conn.execute(sql, (task_tmpl_id,))
            return True
        except:
            self.logger.exception(f"删除任务模板全局配置失败 | 任务模板ID：{task_tmpl_id}")
            return False
