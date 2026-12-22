from dataclasses import dataclass
from typing import Any, Callable


GLOBAL = "global"
TEMPLATE = "template"
NODE = "node"
BATCH = "batch"
DEFAULT = "default"
SOURCE_NAMES = {DEFAULT: "系统默认", GLOBAL: "全局", TEMPLATE: "模板", NODE: "节点", BATCH: "本次批次"}
COMMON_SCOPES = (GLOBAL, TEMPLATE, BATCH)
ALL_SCOPES = (GLOBAL, TEMPLATE, NODE, BATCH)
KINDS = ("text", "integer", "decimal", "switch", "choice", "multi", "file", "json")


@dataclass(frozen=True)
class ConfigDefinition:
    key: str
    label: str
    category: str
    kind: str
    default: Any
    scopes: tuple = COMMON_SCOPES
    unit: str = ""
    description: str = ""
    common: bool = False
    choices: tuple = ()  # (存储值, 显示名称)
    minimum: float = 0
    maximum: float = 2147483647
    decimals: int = 3
    optional: bool = False
    validator: Callable[[Any], None] | None = None
