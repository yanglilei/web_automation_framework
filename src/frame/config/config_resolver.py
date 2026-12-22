"""分层解析仅处理内存副本，不写回任何 DAO。"""
from copy import deepcopy
from dataclasses import dataclass
from typing import Any

from src.frame.common.exceptions import BusinessException
from src.frame.dao.base_db import config_object
from .config_definition import BATCH, DEFAULT, GLOBAL, NODE, TEMPLATE, SOURCE_NAMES
from .config_registry import DRIVER_KEYS, REGISTRY, ConfigRegistry, is_system_key
from .config_validator import convert, encode


@dataclass(frozen=True)
class ConfigChange:
    key: str
    action: str
    before: Any
    after: Any
    old_source: str | None
    new_source: str | None


@dataclass
class ResolvedConfig:
    values: dict
    sources: dict
    registry: ConfigRegistry

    def source_name(self, key):
        return SOURCE_NAMES[self.sources[key]]

    def diff(self, other):
        changes = []
        for key in sorted(self.values.keys() | other.values.keys()):
            old, new = self.values.get(key), other.values.get(key)
            a, b = self.sources.get(key), other.sources.get(key)
            if key not in self.values:
                action = "新增"
            elif key not in other.values:
                action = "移除"
            elif old != new or type(old) is not type(new):
                action = "修改"
            elif a != b:
                action = "来源变化"
            else:
                continue
            changes.append(ConfigChange(key, action, deepcopy(old), deepcopy(new), a, b))
        return changes

    def runtime(self):
        """只输出明确配置的参数，保留组件自行提供的默认值。"""
        result = {"global_config": {}, "task_tmpl": {}, "task_tmpl_config": {}, "node_params": {}}
        for key, value in self.values.items():
            source = self.sources[key]
            if source == DEFAULT:
                continue
            field = self.registry.get(key)
            if key in DRIVER_KEYS and field:
                result["global_config"][key] = encode(field, value) if value is not None else None
            elif key == "default_login_interval":
                result["global_config"][key] = str(value)
                result["task_tmpl"]["login_interval"] = value if source != GLOBAL else 0
            elif key == "is_quit_browser_when_finished":
                result["task_tmpl"][key] = int(value)
            elif key == "relogin_config":
                result["task_tmpl_config"][key] = deepcopy(value)
            elif source == NODE or (field and NODE in field.scopes and
                                    (GLOBAL not in field.scopes or source == BATCH)):
                result["node_params"][key] = deepcopy(value)
            elif not field and source == TEMPLATE:
                result["task_tmpl_config"][key] = deepcopy(value)
            else:
                result["global_config"][key] = deepcopy(value)
        # 旧考试组件读取嵌套的整数开关，Playwright 驱动读取扁平字符串。
        global_values = result["global_config"]
        if "driver_config" in global_values or "headless_mode" in global_values:
            nested = dict(config_object(global_values.get("driver_config"), "浏览器配置"))
            if "headless_mode" in global_values:
                nested["headless_mode"] = int(global_values["headless_mode"])
            global_values["driver_config"] = nested
        return result


def driver_fields(data):
    """旧配置允许嵌套 driver_config。相同层级的扁平键优先。"""
    nested = data.get("driver_config")
    fields = config_object(nested, "浏览器配置") if nested is not None else {}
    return {key: data[key] if key in data else fields[key] for key in DRIVER_KEYS if key in data or key in fields}


class ConfigResolver:
    def __init__(self, registry=REGISTRY):
        self.registry = registry

    def resolve(self, global_config=None, template_config=None, node_config=None, batch_config=None,
                *, template_fields=None, node_defaults=None):
        values, sources = {}, {}
        for field in self.registry.fields():
            values[field.key] = convert(field, field.default)
            sources[field.key] = DEFAULT

        def apply(scope, data):
            layer = dict(config_object(data, SOURCE_NAMES[scope] + "参数"))
            if scope != NODE and self.registry.get("browser_type"):
                layer.update(driver_fields(layer))
            for key, value in layer.items():
                if is_system_key(key):
                    continue
                field = self.registry.get(key)
                if field and scope not in field.scopes:
                    raise BusinessException(f"{field.label} 不支持在{SOURCE_NAMES[scope]}设置")
                values[key] = convert(field, value) if field else deepcopy(value)
                sources[key] = scope

        apply(GLOBAL, global_config)
        template = dict(config_object(template_config, "模板参数"))
        # 模板表字段的旧语义独立于可覆盖参数，0 表示继承。
        fields = template_fields or {}
        interval = fields.get("login_interval", template.pop("login_interval", None))
        if interval not in (None, "", 0, "0"):
            template["default_login_interval"] = interval
        if "is_quit_browser_when_finished" in fields:
            template["is_quit_browser_when_finished"] = fields["is_quit_browser_when_finished"]
        apply(TEMPLATE, template)
        apply(NODE, node_defaults)
        apply(NODE, node_config)
        apply(BATCH, batch_config)
        return ResolvedConfig(values, sources, self.registry)
