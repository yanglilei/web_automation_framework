from typing import Dict, List, Any

from src.frame.common.exceptions import BusinessException
from src.frame.dao.base_db import BaseDB, config_object
from src.frame.config.config_registry import REGISTRY
from src.frame.config.config_validator import convert


def node_ref(value):
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if not str(value).strip().isdecimal() or int(value) <= 0:
        raise BusinessException("节点 ID 必须为正整数或留空")
    return int(value)


def validate_start(conn, template_id, start):
    start = node_ref(start)
    if start is not None and not conn.execute(
            "SELECT 1 FROM tb_task_tmpl_node_mapping WHERE task_tmpl_id=? AND node_id=?",
            (template_id, start)).fetchone():
        raise BusinessException(f"起始节点 {start} 不在模板 {template_id} 中，请先调整起点")
    return start


def mapping_rows(conn, template_id):
    """编辑器需要原始字符串，历史无效 JSON 也必须能打开修复。"""
    rows = conn.execute("""
        SELECT m.id, m.task_tmpl_id, m.node_id, m.pre_node_id, m.next_node_id,
               m.node_params AS bind_node_params, n.node_params AS native_node_params,
               n.code, n.name, n.component_path, n.type, n.description, n.status
        FROM tb_task_tmpl_node_mapping m LEFT JOIN tb_node n ON m.node_id=n.id
        WHERE m.task_tmpl_id=? ORDER BY m.id
    """, (template_id,)).fetchall()
    return [dict(row) for row in rows]


def validate_links(conn, template_id, *, edited=None):
    """检查引用，允许循环以及尚未指定起点的草稿。"""
    template = conn.execute("SELECT start_node_id FROM tb_task_tmpl WHERE id=?", (template_id,)).fetchone()
    if not template:
        raise BusinessException(f"任务模板 {template_id} 不存在")
    validate_start(conn, template_id, template[0])
    rows = mapping_rows(conn, template_id)
    members = {row["node_id"] for row in rows}
    if len(rows) != len(members):
        raise BusinessException(f"模板 {template_id} 中同一节点重复绑定，请先移除多余记录")
    for row in rows:
        node = row["node_id"]
        # 允许逐条修复旧配置，即使其他节点也含有错误。
        if edited is not None and node not in edited:
            continue
        if row["code"] is None:
            raise BusinessException(f"模板 {template_id} 引用了不存在的节点 {node}")
        row["native_node_params"] = config_object(row["native_node_params"], f"节点 {node} 原始参数")
        row["bind_node_params"] = config_object(row["bind_node_params"], f"模板 {template_id} 节点 {node} 任务参数")
        params = row["node_params"] = {**row["native_node_params"], **row["bind_node_params"]}
        refs = [("上一步", row["pre_node_id"]), ("下一步", row["next_node_id"])]
        if convert(REGISTRY.get("is_support_relogin"), params.get("is_support_relogin", False)):
            refs.append(("重登", params.get("relogin_node_id")))
        for name, value in refs:
            target = node_ref(value)
            if target is None and name != "重登":
                continue
            if target not in members:
                raise BusinessException(f"模板 {template_id} 中节点 {node} 的{name}目标无效，请先调整连线")
            if name == "重登":
                params["relogin_node_id"] = target
    return rows


class TaskTmplNodeMappingDAO(BaseDB):
    """tb_task_tmpl_node_mapping 表专属操作类"""

    def get_init_sql(self):
        sql = """
        -- 任务-节点映射表
CREATE TABLE IF NOT EXISTS tb_task_tmpl_node_mapping (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_tmpl_id INTEGER NOT NULL,
    node_id INTEGER NOT NULL,
    pre_node_id INTEGER DEFAULT NULL,
    next_node_id INTEGER DEFAULT NULL,
    node_params TEXT NOT NULL DEFAULT '{}',
    FOREIGN KEY (task_tmpl_id) REFERENCES tb_task_tmpl(id) ON DELETE CASCADE,
    FOREIGN KEY (node_id) REFERENCES tb_node(id) ON DELETE RESTRICT
);
CREATE INDEX IF NOT EXISTS idx_tb_task_tmpl_node_mapping_task_tmpl_id ON tb_task_tmpl_node_mapping(task_tmpl_id);
CREATE INDEX IF NOT EXISTS idx_tb_task_tmpl_node_mapping_node_id ON tb_task_tmpl_node_mapping(node_id);
"""
        return sql.strip()

    def bind_task_node(self, mapping_info: Dict[str, Any]) -> bool:
        return self.update_by_task_tmpl_id(mapping_info["task_tmpl_id"], [mapping_info])

    def get_task_node_mapping(self, task_tmpl_id: str) -> List[Dict[str, Any]]:
        sql = "SELECT * FROM tb_task_tmpl_node_mapping WHERE task_tmpl_id = ?"
        with self.get_db_connection() as conn:
            rows = conn.execute(sql, (task_tmpl_id,)).fetchall()
        mapping_list = [self.dict_from_row(row) for row in rows]
        for mapping in mapping_list:
            mapping["node_params"] = config_object(mapping["node_params"], f"节点绑定 {mapping['id']} 参数")
        return mapping_list

    def get_task_node_params(self, task_tmpl_id: str, node_id: str) -> Dict[str, Any]:
        sql = "SELECT node_params FROM tb_task_tmpl_node_mapping WHERE task_tmpl_id = ? AND node_id = ?"
        with self.get_db_connection() as conn:
            row = conn.execute(sql, (task_tmpl_id, node_id)).fetchone()
        return config_object(row["node_params"], f"节点 {node_id} 任务参数") if row else {}

    def get_by_task_tmpl_id_and_node_id(self, task_tmpl_id: str, node_id: str) -> Dict[str, Any]:
        sql = "SELECT * FROM tb_task_tmpl_node_mapping WHERE task_tmpl_id = ? AND node_id = ?"
        with self.get_db_connection() as conn:
            row = conn.execute(sql, (task_tmpl_id, node_id)).fetchone()
        return self.dict_from_row(row) if row else {}

    def get_by_node_id(self, node_id: str) -> List[Dict[str, Any]]:
        sql = "SELECT * FROM tb_task_tmpl_node_mapping WHERE node_id = ?"
        with self.get_db_connection() as conn:
            rows = conn.execute(sql, (node_id,)).fetchall()
        mapping_list = [self.dict_from_row(row) for row in rows]
        for mapping in mapping_list:
            mapping["node_params"] = config_object(mapping["node_params"], f"节点绑定 {mapping['id']} 参数")
        return mapping_list

    def update_by_task_tmpl_id(self, task_tmpl_id, update_infos, *, start_node_id=None):
        """增量保存。未传入的节点或属性保持原样，移除必须通过显式删除。"""
        with self.get_db_connection(write=True) as conn:
            seen = set()
            for info in update_infos:
                node = node_ref(info.get("node_id"))
                if node is None or node in seen:
                    raise BusinessException("请选择有效且不重复的节点")
                seen.add(node)
                if not conn.execute("SELECT 1 FROM tb_node WHERE id=?", (node,)).fetchone():
                    raise BusinessException(f"节点 {node} 不存在，请刷新后再试")
                row = conn.execute("""SELECT id FROM tb_task_tmpl_node_mapping
                                      WHERE task_tmpl_id=? AND node_id=?""", (task_tmpl_id, node)).fetchone()
                if row:
                    record_id = row[0]
                else:
                    record_id = conn.execute("""INSERT INTO tb_task_tmpl_node_mapping
                        (task_tmpl_id,node_id) VALUES (?,?)""", (task_tmpl_id, node)).lastrowid
                self._patch(conn, record_id, info)
            if start_node_id is not None:
                start = validate_start(conn, task_tmpl_id, start_node_id)
                conn.execute("""UPDATE tb_task_tmpl SET start_node_id=?, update_time=CURRENT_TIMESTAMP
                                WHERE id=?""", (start, task_tmpl_id))
            validate_links(conn, task_tmpl_id)
        return True

    def _patch(self, conn, record_id, fields):
        changes = {key: node_ref(fields[key]) for key in ("pre_node_id", "next_node_id") if key in fields}
        if "bind_node_params" in fields or "node_params" in fields:
            params = fields.get("bind_node_params", fields.get("node_params"))
            changes["node_params"] = self.json_serialize(config_object(params, "任务参数"))
        if changes:
            assignments = ", ".join(f"{key}=?" for key in changes)
            conn.execute(f"UPDATE tb_task_tmpl_node_mapping SET {assignments} WHERE id=?",
                         (*changes.values(), record_id))

    def update_by_id(self, record_id: int, update_info: Dict[str, Any]) -> bool:
        with self.get_db_connection(write=True) as conn:
            row = conn.execute("SELECT task_tmpl_id,node_id FROM tb_task_tmpl_node_mapping WHERE id=?",
                               (record_id,)).fetchone()
            if not row:
                raise BusinessException("节点绑定已不存在，请刷新后再试")
            self._patch(conn, record_id, update_info)
            validate_links(conn, row[0], edited={row[1]})
        return True

    def delete_by_ids(self, ids: List[int]):
        if not ids:
            return True
        with self.get_db_connection(write=True) as conn:
            where = "id IN (" + ",".join("?" for _ in ids) + ")"
            templates = conn.execute(f"SELECT DISTINCT task_tmpl_id FROM tb_task_tmpl_node_mapping WHERE {where}",
                                     ids).fetchall()
            removed_starts = conn.execute(f"""
                SELECT DISTINCT t.id, t.start_node_id FROM tb_task_tmpl t
                JOIN tb_task_tmpl_node_mapping m ON m.task_tmpl_id=t.id AND m.node_id=t.start_node_id
                WHERE m.{where}
            """, ids).fetchall()
            conn.execute(f"DELETE FROM tb_task_tmpl_node_mapping WHERE {where}", ids)
            for template_id, start in removed_starts:
                # 如旧库存在重复绑定，只有最后一条起点绑定被移除时才清空起点。
                if conn.execute("""SELECT 1 FROM tb_task_tmpl_node_mapping
                    WHERE task_tmpl_id=? AND node_id=?""", (template_id, start)).fetchone():
                    continue
                conn.execute("""UPDATE tb_task_tmpl SET start_node_id=NULL, update_time=CURRENT_TIMESTAMP
                    WHERE id=?""", (template_id,))
                for row in mapping_rows(conn, template_id):
                    changes = {}
                    for key in ("pre_node_id", "next_node_id"):
                        if node_ref(row[key]) == start:
                            changes[key] = None
                    native = config_object(row["native_node_params"], "节点参数")
                    bound = config_object(row["bind_node_params"], "任务参数")
                    params = {**native, **bound}
                    if (convert(REGISTRY.get("is_support_relogin"), params.get("is_support_relogin", False))
                            and node_ref(params.get("relogin_node_id")) == start):
                        # 仅修改当前模板的绑定，保留节点库定义及其他模板的重登规则。
                        changes["bind_node_params"] = {**bound, "is_support_relogin": False, "relogin_node_id": None}
                    self._patch(conn, row["id"], changes)
            for template in templates:
                validate_links(conn, template[0])
        return True

    def _update_bound_node(self, template_id, node_id, fields):
        row = self.get_by_task_tmpl_id_and_node_id(template_id, node_id)
        if not row:
            raise BusinessException("该节点尚未绑定至模板")
        return self.update_by_id(row["id"], fields)

    def update_task_node_params(self, task_tmpl_id: str, node_id: str, node_params: Dict) -> bool:
        return self._update_bound_node(task_tmpl_id, node_id, {"node_params": node_params})

    def update_task_node_topology(self, task_tmpl_id: str, node_id: str, pre_node_id: str, next_node_id: str) -> bool:
        return self._update_bound_node(task_tmpl_id, node_id, {
            "pre_node_id": pre_node_id, "next_node_id": next_node_id
        })
