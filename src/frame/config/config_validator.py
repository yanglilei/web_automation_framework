import json
import math
import re
from copy import deepcopy
from decimal import Decimal, InvalidOperation

from src.frame.common.exceptions import BusinessException
from .config_definition import ConfigDefinition


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"存在重复字段 {key}")
        result[key] = value
    return result


def convert(field: ConfigDefinition, raw):
    """表单、数据字典和执行适配器共用同一套转换规则。"""
    if field.optional and (raw is None or raw == ""):
        return None
    try:
        value = _parse(field, raw)
        if field.validator:
            field.validator(value)
        return value
    except (TypeError, ValueError, InvalidOperation, OverflowError) as exc:
        raise BusinessException(f"{field.label}（{field.key}）格式无效，{exc}") from exc


def _parse(field, raw):
    if field.kind in ("text", "file"):
        if not isinstance(raw, str):
            raise ValueError("需要文本")
        return raw
    if field.kind == "switch":
        options = {"1": True, "0": False, "true": True, "false": False}
        value = str(raw).strip().lower()
        if value not in options:
            raise ValueError("需要 0、1、true 或 false")
        return options[value]
    if field.kind in ("integer", "decimal"):
        text = str(raw).strip()
        if field.kind == "integer":
            if not re.fullmatch(r"[+-]?[0-9]+", text):
                raise ValueError("需要整数")
            value = int(text)
        else:
            decimal = Decimal(text)
            if not decimal.is_finite() or decimal != decimal.quantize(Decimal(1).scaleb(-field.decimals)):
                raise ValueError(f"需要最多 {field.decimals} 位小数的有限数值")
            value = float(decimal)
        if not field.minimum <= value <= field.maximum or not math.isfinite(value):
            raise ValueError(f"范围应为 {field.minimum} 至 {field.maximum}{field.unit}")
        return value
    if field.kind == "choice":
        for code, _ in field.choices:
            if str(raw) == str(code):
                return code
        raise ValueError("选项无效")
    if field.kind in ("json", "multi"):
        value = json.loads(raw, object_pairs_hook=_unique) if isinstance(raw, str) else deepcopy(raw)
        json.dumps(value, allow_nan=False)
        if field.kind == "multi":
            codes = [code for code, _ in field.choices]
            if not isinstance(value, list) or any(item not in codes for item in value):
                raise ValueError("请选择列表中的有效选项")
            if len(set(value)) != len(value):
                raise ValueError("不能重复选择")
        elif not isinstance(value, (dict, list)):
            raise ValueError("需要 JSON 对象或数组")
        return value
    raise ValueError("未支持的参数类型")


def encode(field, value):
    """SQLite 数据字典使用文本，JSON 不丢失嵌套类型。"""
    value = convert(field, value)
    if value is None:
        return ""
    if field.kind == "switch":
        return "1" if value else "0"
    if field.kind in ("json", "multi"):
        return json.dumps(value, ensure_ascii=False, allow_nan=False)
    return str(value)
