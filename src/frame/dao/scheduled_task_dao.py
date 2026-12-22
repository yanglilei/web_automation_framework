import logging
from typing import List, Dict, Optional, Any, Tuple

from .base_db import BaseDB


class ScheduledTaskDAO(BaseDB):
    def get_init_sql(self) -> str:
        """
        返回定时任务表的初始化SQL（核心修改：新增task_batch_ids字段存储关联的普通任务ID列表）
        取消关系表，用JSON字段存储多个普通任务ID，简化操作
        """
        return """
        CREATE TABLE IF NOT EXISTS tb_scheduled_task (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            task_name TEXT NOT NULL,  -- 定时任务名称
            task_desc TEXT DEFAULT '',  -- 定时任务描述
            trigger_type TEXT NOT NULL,  -- 触发器类型：interval/date/cron
            trigger_params TEXT NOT NULL,  -- 触发器参数（JSON格式）
            task_batch_ids TEXT DEFAULT '[]',  -- 关联的普通任务ID列表（JSON数组）
            start_date TIMESTAMP,  -- 任务开始时间
            end_date TIMESTAMP,  -- 任务结束时间
            timezone TEXT DEFAULT 'Asia/Shanghai',  -- 时区
            is_enabled INTEGER NOT NULL DEFAULT 0,  -- 是否启用：0-禁用 1-启用
            is_running INTEGER NOT NULL DEFAULT 0,  -- 是否运行中：0-未运行 1-运行中
            create_time TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            update_time TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            remark TEXT DEFAULT ''  -- 备注
        );

        """

        # -- 定时任务表更新时间触发器
        # CREATE TRIGGER IF NOT EXISTS update_scheduled_task_time
        # AFTER UPDATE ON tb_scheduled_task
        # FOR EACH ROW
        # BEGIN
        #     UPDATE tb_scheduled_task SET update_time = CURRENT_TIMESTAMP WHERE id = old.id;
        # END;

    def save_scheduled_task(self, task_data: Dict) -> int:
        """
        保存/更新定时任务
        :param task_data: 任务数据，包含：
               task_name, task_desc, trigger_type, trigger_params, task_batch_ids,
               start_date, end_date, timezone, is_enabled, remark
        :return: 新增/更新的任务ID
        """
        # 序列化JSON字段
        task_data["trigger_params"] = self.json_serialize(task_data.get("trigger_params", {}))
        task_data["task_batch_ids"] = self.json_serialize(task_data.get("task_batch_ids", []))

        # 处理时间字段（None转为NULL）
        for time_field in ["start_date", "end_date"]:
            if task_data.get(time_field) is None:
                task_data[time_field] = None

        if task_data.get("id"):
            # 更新操作
            sql = """
            UPDATE tb_scheduled_task 
            SET task_name=?, task_desc=?, trigger_type=?, trigger_params=?, task_batch_ids=?,
                start_date=?, end_date=?, timezone=?, is_enabled=?, remark=?
            WHERE id=?
            """
            params = [
                task_data["task_name"], task_data["task_desc"], task_data["trigger_type"],
                task_data["trigger_params"], task_data["task_batch_ids"], task_data["start_date"],
                task_data["end_date"], task_data["timezone"], task_data["is_enabled"],
                task_data["remark"], task_data["id"]
            ]
            with self.get_db_connection() as conn:
                cursor = conn.cursor()
                cursor.execute(sql, params)
                return task_data["id"]
        else:
            # 新增操作
            sql = """
            INSERT INTO tb_scheduled_task (
                task_name, task_desc, trigger_type, trigger_params, task_batch_ids,
                start_date, end_date, timezone, is_enabled, remark
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """
            params = [
                task_data["task_name"], task_data["task_desc"], task_data["trigger_type"],
                task_data["trigger_params"], task_data["task_batch_ids"], task_data["start_date"],
                task_data["end_date"], task_data["timezone"], task_data["is_enabled"],
                task_data["remark"]
            ]
            with self.get_db_connection() as conn:
                cursor = conn.cursor()
                cursor.execute(sql, params)
                return cursor.lastrowid

    def get_scheduled_task_by_id(self, task_id: int) -> Optional[Dict]:
        """根据ID获取定时任务（反序列化JSON字段）"""
        sql = "SELECT * FROM tb_scheduled_task WHERE id = ?"
        with self.get_db_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(sql, (task_id,))
            row = cursor.fetchone()
            if not row:
                return None

            task_dict = self.dict_from_row(row)
            # 反序列化JSON字段
            task_dict["trigger_params"] = self.json_deserialize(task_dict["trigger_params"])
            task_dict["task_batch_ids"] = self.json_deserialize(task_dict["task_batch_ids"])
            return task_dict

    def update_task_status(self, task_id: int, is_running: int, is_enabled: Optional[int] = None) -> None:
        """更新任务运行状态/启用状态"""
        if is_enabled is not None:
            sql = "UPDATE tb_scheduled_task SET is_running=?, is_enabled=? WHERE id=?"
            params = (is_running, is_enabled, task_id)
        else:
            sql = "UPDATE tb_scheduled_task SET is_running=? WHERE id=?"
            params = (is_running, task_id)

        with self.get_db_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(sql, params)

    def get_scheduled_task_list(self, filter_params: Dict = None) -> List[Dict]:
        """获取定时任务列表（反序列化JSON字段）"""
        filter_params = filter_params or {}
        sql = "SELECT * FROM tb_scheduled_task"
        params = []

        if filter_params:
            where_clause = " AND ".join([f"{k} = ?" for k in filter_params.keys()])
            sql += f" WHERE {where_clause}"
            params = list(filter_params.values())

        sql += " ORDER BY create_time DESC"

        with self.get_db_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(sql, params)
            rows = cursor.fetchall()

            # 反序列化每个任务的JSON字段
            task_list = []
            for row in rows:
                task_dict = self.dict_from_row(row)
                task_dict["trigger_params"] = self.json_deserialize(task_dict["trigger_params"])
                task_dict["task_batch_ids"] = self.json_deserialize(task_dict["task_batch_ids"])
                task_list.append(task_dict)
            return task_list

    def get_page_data(self,
                      page_num: int = 1,
                      page_size: int = 10,
                      project_name: Optional[str] = None,
                      task_tmpl_name: Optional[str] = None,
                      ) -> Tuple[List[Dict[str, Any]], int]:
        """
        ✅ 对外统一调用【推荐】- 标准化分页数据返回（Qt UI直接绑定）
        :param page_num: 当前页码，默认1（前端UI通用规则，从1开始）
        :param page_size: 每页条数，默认10
        :param project_name: 可选，按项目名称筛选，支持模糊查询，None则查全部
        :param task_tmpl_name: 可选，按任务模板名称筛选，None则查全部
        :return: 包含总条数、总页数、分页参数、数据的完整字典
        """
        total_count = self.get_total_count(project_name, task_tmpl_name)  # 总条数
        # total_page = math.ceil(total_count / page_size) if total_count > 0 else 1  # 总页数
        task_list = self.get_list_by_page(page_num, page_size, project_name, task_tmpl_name)  # 当前页数据
        return task_list, total_count
        # 标准化返回格式（UI端无需二次处理，直接取值）
        # return {
        #     "page_num": page_num,  # 当前页码
        #     "page_size": page_size,  # 每页条数
        #     "total_count": total_count,  # 数据总条数
        #     "total_page": total_page,  # 总页数
        #     "has_next": page_num < total_page,  # 是否有下一页
        #     "has_prev": page_num > 1,  # 是否有上一页
        #     "data": task_list  # 当前页任务数据列表
        # }

    def get_total_count(self, project_name: Optional[str] = None,
                        task_tmpl_name: Optional[str] = None) -> int:
        """
        获取任务批次总条数
        :param project_name: 可选，按项目名称筛选，支持模糊查询，None则查全部
        :param task_tmpl_name: 可选，按任务模板名称筛选，None则查全部
        """
        sql = "SELECT COUNT(*) AS total FROM tb_scheduled_task"
        where_criteria, params = self.create_query_criteria(project_name, task_tmpl_name)
        sql += where_criteria
        with self.get_db_connection() as conn:
            row = conn.execute(sql, params).fetchone()
        return row["total"] if row else 0

    def create_query_criteria(self, project_name: Optional[str] = None,
                              task_tmpl_name: Optional[str] = None) -> Tuple[
        str, List[Any]]:
        """
        创建查询条件
        :param project_name: 可选，按项目名称筛选，支持全模糊查询，None则查全部
        :param task_tmpl_name: 可选，按任务模板名筛选，None则查全部
        :return: Tuple[str, List[Any]] (where子句, 查询参数列表)
        """
        where_conditions = []
        params = []
        # 拼接筛选条件
        if project_name and project_name.strip():
            where_conditions.append("project_name LIKE ?")
            params.append(f"%{project_name.strip()}%")

        if task_tmpl_name is not None:
            where_conditions.append("task_tmpl_name=?")
            params.append(f"%{task_tmpl_name}%")

        sql = ""
        if where_conditions:
            sql += " WHERE " + "and ".join(where_conditions)

        return sql, params

    def get_list_by_page(self,
                         page_num: int = 1,
                         page_size: int = 10,
                         project_name: Optional[str] = None,
                         task_tmpl_name: Optional[int] = None) -> List[Dict]:
        """
        分页查询任务批次列表（核心翻页方法）
        :param page_num: 当前页码，默认1（前端UI通用规则，从1开始）
        :param page_size: 每页条数，默认10
        :param project_name: 可选，按项目名称筛选，支持模糊查询，None则查全部
        :param task_tmpl_name: 可选，按任务模板名筛选，None则查全部
        :return: 当前页任务数据列表
        """
        # 边界值校验（防异常）
        if page_num < 1: page_num = 1
        if page_size < 1 or page_size > 100: page_size = 10  # 限制最大页条数，防性能问题
        # SQLite分页核心语法：LIMIT 条数 OFFSET 偏移量（偏移量=(页码-1)*页大小）
        offset = (page_num - 1) * page_size

        sql = "SELECT * FROM tb_scheduled_task"
        where_criteria, params = self.create_query_criteria(project_name, task_tmpl_name)
        sql += where_criteria

        # 拼接分页+排序（按创建时间倒序，最新任务在前，符合业务习惯）
        sql += " ORDER BY create_time DESC LIMIT ? OFFSET ?"
        params.extend([page_size, offset])

        # 执行查询
        with self.get_db_connection() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [self.dict_from_row(row) for row in rows]