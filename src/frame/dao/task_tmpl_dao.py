from typing import Dict, List, Optional, Any, Tuple

from src.frame.common.decorator.singleton import singleton
from src.frame.common.exceptions import BusinessException
from src.frame.dao.base_db import BaseDB
from src.frame.dao.task_node_mapping_dao import node_ref, validate_start


@singleton
class TaskTmplDAO(BaseDB):
    """tb_task_tmpl 表专属操作类"""

    def get_init_sql(self) -> str:
        """返回完整的建表/索引/触发器SQL"""
        sql = """
-- 任务模板表
CREATE TABLE IF NOT EXISTS tb_task_tmpl (    
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL,  -- 所属项目ID
    domain TEXT NOT NULL,  -- 域名
    business_type TEXT NOT NULL,  -- 业务类型：learning/exam/login/score/choose_course/upload/download/collect
    name TEXT NOT NULL,
    login_interval INTEGER NOT NULL,
    is_quit_browser_when_finished INTEGER NOT NULL DEFAULT 0,
    start_node_id INTEGER DEFAULT NULL,
    status INTEGER NOT NULL DEFAULT 1,  -- ✅ 新增：0-停用，1-启用
    start_mode INTEGER NOT NULL DEFAULT 1, -- 启动模式：0-无用户；1-有用户
    create_time TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    update_time TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_tb_task_tmpl_business_type ON tb_task_tmpl(business_type);
    """
        return sql.strip()

    def add_one(self, task_info: Dict[str, Any]) -> int:
        sql = """INSERT INTO tb_task_tmpl (project_id, domain, business_type, name, login_interval,
                                      is_quit_browser_when_finished, start_mode, start_node_id)
                 VALUES (?, ?, ?, ?, ?, ?, ?, ?)"""
        if node_ref(task_info.get("start_node_id")) is not None:
            raise BusinessException("请先创建模板并绑定节点，再设置起始节点")
        params = (task_info["project_id"], task_info["domain"], task_info["business_type"],
                  task_info.get("name").strip() if task_info.get("name") else "",
                  task_info["login_interval"], task_info.get("is_quit_browser_when_finished", 0),
                  task_info.get("start_mode", 1), None)
        with self.get_db_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(sql, params)
            return cursor.lastrowid  # ✅ 返回自增主键

    def batch_add(self, task_infos: List[Dict[str, Any]]) -> bool:
        sql = """INSERT INTO tb_task_tmpl (project_id, domain, business_type, name, login_interval,
                                      is_quit_browser_when_finished, start_mode, start_node_id)
                 VALUES (?, ?, ?, ?, ?, ?, ?, ?)"""
        data_tuples = []
        for data in task_infos:
            if node_ref(data.get("start_node_id")) is not None:
                raise BusinessException("导入新模板时请留空起始节点，绑定节点后再设置")
            data_tuple = (
                data.get("project_id"),  # 必填
                data.get("domain"),  # 必填
                data.get("business_type"),  # 必填
                data.get("name").strip() if data.get("name") else "",  # 必填
                data.get("login_interval"),  # 必填
                # 可选字段：不传则用默认值0
                data.get("is_quit_browser_when_finished", 1),
                # 可选字段：不传则用默认值1
                data.get("start_mode", 1),
                # 可选字段：不传则用默认值None
                None
            )
            data_tuples.append(data_tuple)

        with self.get_db_connection() as conn:
            conn.cursor().executemany(sql, data_tuples)

    def get_by_name(self, task_name: str) -> Optional[Dict[str, Any]]:
        sql = "SELECT * FROM tb_task_tmpl WHERE name = ?"
        with self.get_db_connection() as conn:
            row = conn.execute(sql, (task_name,)).fetchone()
            return self.dict_from_row(row)

    # ✅ 新增快捷方法：单独更新起始节点（UI配置节点后调用，最常用）
    def update_start_node_id(self, task_tmpl_id: int, start_node_id: int) -> bool:
        """
        配置节点后，单独更新任务模板的起始节点ID
        :param task_tmpl_id: 任务模板自增主键ID
        :param start_node_id: 选中的首个节点ID
        :return: 操作结果True/False
        """
        return self.update_by_id(task_tmpl_id, {"start_node_id": start_node_id})

    def get_by_id(self, task_tmpl_id: int) -> Optional[Dict[str, Any]]:
        sql = "SELECT * FROM tb_task_tmpl WHERE id = ?"
        with self.get_db_connection() as conn:
            row = conn.execute(sql, (task_tmpl_id,)).fetchone()
        return self.dict_from_row(row)

    def get_by_project_id(self, project_id: int) -> List[Dict[str, Any]]:
        sql = "SELECT * FROM tb_task_tmpl WHERE project_id = ?"
        with self.get_db_connection() as conn:
            rows = conn.execute(sql, (project_id,)).fetchall()
            return [self.dict_from_row(row) for row in rows]

    def get_task_list(self, business_type: Optional[str] = None) -> List[Dict[str, Any]]:
        sql = "SELECT * FROM tb_task_tmpl"
        params = []
        if business_type: sql += " WHERE business_type = ?"; params.append(business_type)
        with self.get_db_connection() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [self.dict_from_row(row) for row in rows]

    # ========== ✅ 新增：分页核心方法（3个，完整支撑翻页） ==========
    def get_total_count(self, business_type: Optional[str] = None, name: Optional[str] = None) -> int:
        """获取任务模板总条数（支持按业务类型筛选，分页必备）"""
        sql = "SELECT COUNT(*) AS total FROM tb_task_tmpl"
        params = []
        where_conditions = []  # 条件集合，自动拼接

        # 条件1：业务类型精准筛选（原有）
        if business_type and business_type.strip():
            where_conditions.append("business_type = ?")
            params.append(business_type.strip())
        # 条件2：新增任务模板名称模糊筛选（核心优化）
        if name and name.strip():
            where_conditions.append("name LIKE ?")
            params.append(f"%{name.strip()}%")

        # 拼接多条件（多个条件用AND连接，无则不拼接）
        if where_conditions:
            sql += " WHERE " + " AND ".join(where_conditions)

        with self.get_db_connection() as conn:
            row = conn.execute(sql, params).fetchone()
        return row["total"] if row else 0

    def get_list_by_page(self,
                         page_num: int = 1,
                         page_size: int = 10,
                         business_type: Optional[str] = None,
                         name: Optional[str] = None) -> List[Dict[str, Any]]:
        """
        分页查询任务模板列表（核心翻页方法）
        :param page_num: 当前页码，默认1（前端UI通用规则，从1开始）
        :param page_size: 每页条数，默认10
        :param business_type: 可选，按业务类型筛选，None则查全部
        :param name: 可选，按任务模板名称筛选，支持全模糊查询，None则查全部
        :return: 当前页任务模板数据列表
        """
        # 边界值校验（防异常）
        if page_num < 1: page_num = 1
        if page_size < 1 or page_size > 100: page_size = 10  # 限制最大页条数，防性能问题

        # SQLite分页核心语法：LIMIT 条数 OFFSET 偏移量（偏移量=(页码-1)*页大小）
        offset = (page_num - 1) * page_size
        sql = "SELECT t1.*, t2.name as project_name FROM tb_task_tmpl t1 left join tb_project t2 on t1.project_id=t2.id"
        params = []
        where_conditions = []

        # 拼接筛选条件
        if business_type and business_type.strip():
            where_conditions.append("t1.business_type = ?")
            params.append(business_type.strip())
        if name and name.strip():
            where_conditions.append("t1.name LIKE ?")
            params.append(f"%{name.strip()}%")

        if where_conditions:
            sql += " WHERE " + " AND ".join(where_conditions)
        # 拼接分页+排序（按创建时间倒序，最新任务模板在前，符合业务习惯）
        sql += " ORDER BY create_time DESC LIMIT ? OFFSET ?"
        params.extend([page_size, offset])

        # 执行查询
        with self.get_db_connection() as conn:
            rows = conn.execute(sql, params).fetchall()
            return [self.dict_from_row(row) for row in rows]

    def get_page_data(self,
                      page_num: int = 1,
                      page_size: int = 10,
                      business_type: Optional[str] = None,
                      name: Optional[str] = None) -> Tuple[List[Dict[str, Any]], int]:
        """
        ✅ 对外统一调用【推荐】- 标准化分页数据返回（Qt UI直接绑定）
        :return: 包含总条数、总页数、分页参数、数据的完整字典
        """
        total_count = self.get_total_count(business_type, name)  # 总条数
        # total_page = math.ceil(total_count / page_size) if total_count > 0 else 1  # 总页数
        task_list = self.get_list_by_page(page_num, page_size, business_type, name)  # 当前页数据
        return task_list, total_count
        # 标准化返回格式（UI端无需二次处理，直接取值）
        # return {
        #     "page_num": page_num,  # 当前页码
        #     "page_size": page_size,  # 每页条数
        #     "total_count": total_count,  # 数据总条数
        #     "total_page": total_page,  # 总页数
        #     "has_next": page_num < total_page,  # 是否有下一页
        #     "has_prev": page_num > 1,  # 是否有上一页
        #     "data": task_list  # 当前页任务模板数据列表
        # }

    def delete_by_id(self, task_tmpl_id: str) -> bool:
        return self.delete_by_ids([task_tmpl_id])

    def delete_by_ids(self, task_tmpl_ids: List[int]):
        if not task_tmpl_ids:
            return True
        placeholders = ",".join("?" for _ in task_tmpl_ids)
        with self.get_db_connection(write=True) as conn:
            used = conn.execute(f"""SELECT task_tmpl_id FROM tb_task_batch
                WHERE task_tmpl_id IN ({placeholders}) LIMIT 1""", task_tmpl_ids).fetchone()
            if used:
                raise BusinessException(f"模板 {used[0]} 存在关联批次，未删除任何模板。请改为停用")
            conn.execute(f"DELETE FROM tb_task_tmpl WHERE id IN ({placeholders})", task_tmpl_ids)
        return True

    def update_by_id(self, task_tmpl_id: str, update_info: Dict[str, Any]) -> bool:
        allowed = {"project_id", "domain", "business_type", "name", "login_interval",
                   "is_quit_browser_when_finished", "start_node_id", "status", "start_mode"}
        if not update_info or not update_info.keys() <= allowed:
            raise BusinessException("模板修改字段无效")
        fields = dict(update_info)
        with self.get_db_connection(write=True) as conn:
            if "start_node_id" in fields:
                fields["start_node_id"] = validate_start(conn, task_tmpl_id, fields["start_node_id"])
            assignments = ", ".join(f"{key}=?" for key in fields)
            cursor = conn.execute(f"""UPDATE tb_task_tmpl SET {assignments},
                update_time=datetime('now','localtime') WHERE id=?""", (*fields.values(), task_tmpl_id))
            if not cursor.rowcount:
                raise BusinessException("模板已不存在，请刷新后再试")
        return True

    def update_task_basic_info(self, task_tmpl_id: str, task_name: str = None, business_type: str = None) -> bool:
        """
        快捷方法：单独更新任务模板名称/业务类型【高频使用】
        :param task_tmpl_id: 任务模板ID
        :param task_name: 新任务模板名称（可选，不传则不更新）
        :param business_type: 新业务类型（可选，不传则不更新）
        :return: 操作结果 True/False
        """
        update_fields = []
        params = []
        if task_name:
            update_fields.append("name = ?")
            params.append(task_name)
        if business_type:
            update_fields.append("business_type = ?")
            params.append(business_type)

        if not update_fields:
            raise ValueError("请传入至少一个待更新字段：task_name / business_type")

        params.append(task_tmpl_id)

        update_fields.append("update_time = datetime('now', 'localtime')")
        sql = f"UPDATE tb_task_tmpl SET {','.join(update_fields)} WHERE id = ?"

        try:
            with self.get_db_connection() as conn:
                conn.execute(sql, params)
            return True
        except:
            self.logger.exception(f"更新任务模板基础信息失败 | 任务模板ID：{task_tmpl_id}")
            return False

    def get_all(self) -> List[Dict[str, Any]]:
        sql = """SELECT t1.*, t2.name as project_name FROM tb_task_tmpl t1 left join tb_project t2 on t1.project_id=t2.id"""
        with self.get_db_connection() as conn:
            rows = conn.execute(sql).fetchall()
            rows_ = [self.dict_from_row(row) for row in rows]
            return rows_
