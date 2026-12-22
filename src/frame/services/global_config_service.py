"""全局设置与参数预览的入口。预览和临时覆盖永远不写库。"""
from src.frame.common.exceptions import BusinessException
from src.frame.config.config_definition import GLOBAL
from src.frame.config.config_registry import REGISTRY, is_system_key
from src.frame.config.config_resolver import ConfigResolver
from src.frame.config.config_validator import encode
from src.frame.dao.db_manager import db


class GlobalConfigService:
    def __init__(self, database=db, registry=REGISTRY):
        self.db = database
        self.dao = database.data_dict_dao
        self.registry = registry
        self.resolver = ConfigResolver(registry)

    def business_values(self):
        return {r["key"]: r["value"] for r in self.dao.get_all() if not is_system_key(r["key"])}

    def preview(self, template_id=None, node_id=None, overrides=None):
        template, config, node = {}, {}, {}
        if template_id is not None:
            template = self.db.task_tmpl_dao.get_by_id(template_id)
            if not template:
                raise BusinessException("所选模板已不存在")
            config = self.db.task_tmpl_config_dao.get_by_task_tmpl_id(template_id)
        if node_id is not None:
            rows = self.db.node_dao.get_by_task_tmpl_id(template_id, raw=True)
            node = next((row for row in rows if row["node_id"] == node_id), None)
            if not node:
                raise BusinessException("该节点未绑定到当前模板")
        return self.resolver.resolve(self.business_values(), config, node.get("bind_node_params"), overrides,
                                     template_fields=template, node_defaults=node.get("native_node_params"))

    def _prepare(self, data):
        fields = dict(data)
        key = self.dao._key(fields.get("key"))
        if is_system_key(key):
            raise BusinessException("系统内部状态不能作为业务参数编辑")
        fields["key"] = key
        field = self.registry.get(key)
        if field:
            if GLOBAL not in field.scopes:
                raise BusinessException(f"{field.label} 不支持全局设置")
            fields["name"] = field.label
            fields["value"] = encode(field, fields["value"])
        return fields

    def add_one(self, data):
        return self.dao.add_one(self._prepare(data))

    def update_by_id(self, record_id, data):
        row = self.dao.get_by_id(record_id)
        if not row or is_system_key(row["key"]):
            raise BusinessException("该参数不存在或为系统内部状态")
        values = {k: row[k] for k in ("key", "value", "name", "remark")}
        return self.dao.update_by_id(record_id, self._prepare({**values, **data}))

    def save_changes(self, changes, expected):
        """只提交本次修改，防止旧窗口覆盖其他窗口的新值。"""
        prepared = []
        for key, value in changes.items():
            field = self.registry.get(key)
            if not field:
                raise BusinessException("请在参数列表中编辑自定义参数")
            prepared.append(self._prepare({"key": key, "value": value}))
        with self.dao.get_db_connection(write=True) as conn:
            for data in prepared:
                key = data["key"]
                row = conn.execute("SELECT value FROM tb_data_dict WHERE key=?", (key,)).fetchone()
                if (row is None) != (key not in expected) or (row and row[0] != expected[key]):
                    raise BusinessException(f"{data['name']} 已在其他窗口修改，请刷新后重试")
                conn.execute("""INSERT INTO tb_data_dict(key,name,value) VALUES (?,?,?)
                    ON CONFLICT(key) DO UPDATE SET value=excluded.value, update_time=datetime('now','localtime')""",
                    (key, data["name"], data["value"]))
        return True
