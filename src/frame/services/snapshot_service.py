"""在调用方事务内生成和读取独立的执行配置。"""
from copy import deepcopy
import json

from src.frame.common.exceptions import BusinessException
from src.frame.config.config_definition import NODE
from src.frame.config.config_registry import REGISTRY, is_system_key
from src.frame.config.config_resolver import ConfigResolver
from src.frame.config.config_validator import convert
from src.frame.dao.base_db import config_object
from src.frame.dao.task_node_mapping_dao import validate_links, node_ref
from src.frame.dao.task_tmpl_config_dao import TaskTmplConfigDAO


def clean(values):
    return {key: deepcopy(value) for key, value in values.items() if not is_system_key(key)}


def capture(conn, template_id, overrides=None, node_overrides=None, *, legacy_globals=None):
    row = conn.execute("SELECT * FROM tb_task_tmpl WHERE id=?", (template_id,)).fetchone()
    if not row or row["status"] != 1:
        raise BusinessException("模板不存在或已停用")
    template = dict(row)
    project = conn.execute("SELECT name FROM tb_project WHERE id=?", (template["project_id"],)).fetchone()
    if not project:
        raise BusinessException("模板所属项目不存在")
    template["project_name"] = project["name"]
    nodes = validate_links(conn, template_id)
    if template["start_node_id"] not in {n["node_id"] for n in nodes}:
        raise BusinessException("请先配置有效的起始节点")
    raw_global = clean(dict(conn.execute("SELECT key,value FROM tb_data_dict"))
                       if legacy_globals is None else config_object(legacy_globals, "旧批次全局参数"))
    raw_template = clean(TaskTmplConfigDAO._read(conn, template_id))
    snapshot = {
        "version": 1, "task_tmpl": template, "task_nodes": nodes,
        "base_global": raw_global, "base_template": raw_template,
        "base_template_fields": {key: template[key] for key in
                                 ("login_interval", "is_quit_browser_when_finished")},
        "base_nodes": {
            str(node["node_id"]): {"native": clean(node["native_node_params"]),
                                   "binding": clean(node["bind_node_params"])}
            for node in nodes
        },
    }
    return with_overrides(snapshot, overrides, node_overrides)


def resolve_parameters(snapshot, overrides, node_id=None, node_changes=None):
    node = snapshot["base_nodes"][str(node_id)] if node_id is not None else {}
    return ConfigResolver().resolve(
        snapshot["base_global"], snapshot["base_template"], node.get("binding"),
        {**(overrides or {}), **(node_changes or {})},
        template_fields=snapshot.get("base_template_fields", snapshot["task_tmpl"]),
        node_defaults=node.get("native"),
    )


def with_overrides(snapshot, overrides, node_overrides):
    result = deepcopy(snapshot)
    template, nodes = result["task_tmpl"], result["task_nodes"]
    overrides = clean(config_object(overrides, "批次覆盖"))
    node_overrides = {str(key): clean(config_object(value, "节点独立参数"))
                      for key, value in (node_overrides or {}).items() if value}
    for changes in node_overrides.values():
        for key in changes:
            field = REGISTRY.get(key)
            if field and NODE not in field.scopes:
                raise BusinessException(f"{field.label} 不允许在单个节点中覆盖")
    if set(node_overrides) - {str(n["node_id"]) for n in nodes}:
        raise BusinessException("独立节点参数指向已移除的节点，请先调整批次覆盖")
    resolved = resolve_parameters(result, overrides)
    runtime = resolved.runtime()
    # 旧快照可能没有单独记录原始模板字段。现有覆盖仍随批次保留。
    result.setdefault("base_template_fields", {
        key: template[key] for key in ("login_interval", "is_quit_browser_when_finished")
    })
    template.update(result["base_template_fields"])
    template.update(runtime["task_tmpl"])
    node_sources = {}
    for node in nodes:
        key = str(node["node_id"])
        local = node_overrides.get(key, {})
        base = result["base_nodes"][key]
        node_resolved = resolve_parameters(result, overrides, key, local)
        node_sources[key] = node_resolved.sources
        node["node_params"] = {**base["native"], **base["binding"], **local,
                               **node_resolved.runtime()["node_params"]}
        node.pop("native_node_params", None)
        node.pop("bind_node_params", None)
    result.update(global_config=runtime["global_config"],
                  task_tmpl_config={**result["base_template"], **runtime["task_tmpl_config"]},
                  overrides=overrides, node_overrides=node_overrides,
                  sources=resolved.sources, node_sources=node_sources)
    validate(result, template["id"])
    return result


def validate(snapshot, template_id):
    try:
        if snapshot["version"] != 1 or snapshot["task_tmpl"]["id"] != template_id:
            raise ValueError("版本或模板不匹配")
        nodes = snapshot["task_nodes"]
        members = {node["node_id"] for node in nodes}
        if len(nodes) != len(members) or snapshot["task_tmpl"]["start_node_id"] not in members:
            raise ValueError("起始节点无效")
        for node in nodes:
            if node["task_tmpl_id"] != template_id or not node["component_path"] or not node["type"]:
                raise ValueError("节点定义无效")
            params = config_object(node["node_params"], "节点参数")
            for key,value in params.items():
                field = REGISTRY.get(key)
                if field and NODE in field.scopes:
                    convert(field, value)
            targets = [node_ref(node.get("pre_node_id")), node_ref(node.get("next_node_id"))]
            if params.get("is_support_relogin"):
                target = node_ref(params.get("relogin_node_id"))
                if target not in members:
                    raise ValueError("重登节点无效")
            if any(target is not None and target not in members for target in targets):
                raise ValueError("节点连线无效")
        config_object(snapshot["global_config"], "全局参数")
        config_object(snapshot["task_tmpl_config"], "模板参数")
        from src.frame.dto.driver_config import DriverConfigFormatter
        DriverConfigFormatter.format(snapshot["global_config"])
    except (KeyError, ValueError, TypeError) as exc:
        raise BusinessException(f"批次快照无效：{exc}") from exc


def read(conn, batch):
    row = conn.execute("SELECT payload FROM tb_batch_config_snapshot WHERE batch_id=?", (batch["id"],)).fetchone()
    if row:
        snapshot = config_object(row[0], "批次配置快照")
        validate(snapshot, batch["task_tmpl_id"])
        return snapshot
    return None


def save(conn, batch_id, snapshot):
    conn.execute("""INSERT INTO tb_batch_config_snapshot(batch_id,payload) VALUES (?,?)
        ON CONFLICT(batch_id) DO UPDATE SET payload=excluded.payload,synced_at=CURRENT_TIMESTAMP""",
        (batch_id, json.dumps(snapshot, ensure_ascii=False, allow_nan=False)))
    template = snapshot["task_tmpl"]
    conn.execute("""UPDATE tb_task_batch SET global_config=?, task_tmpl_name=?, business_type=?,
        project_id=?, project_name=?, update_time=CURRENT_TIMESTAMP WHERE id=?""",
        (json.dumps(snapshot["global_config"], ensure_ascii=False), template["name"], template["business_type"],
         template["project_id"], template["project_name"], batch_id))


def sync_preview(conn, batch, *, keep_overrides=True):
    previous = read(conn, batch)
    if previous is None:
        # 旧批次仅能恢复已保存的全局值；模板和节点来自当前定义。
        replacement = capture(conn, batch["task_tmpl_id"], legacy_globals=batch["global_config"])
        if batch["user_mode"] == 1:
            from src.frame.services.user_import_service import signature
            replacement["user_range_signature"] = signature(json.loads(batch["user_info"]))
    else:
        replacement = capture(conn, batch["task_tmpl_id"],
                              previous["overrides"] if keep_overrides else {},
                              previous["node_overrides"] if keep_overrides else {})
        if "user_range_signature" in previous:
            replacement["user_range_signature"] = previous["user_range_signature"]
    return previous, replacement


def sync_conflicts(previous, replacement):
    """提示被保留的独立覆盖与最新默认值之间的变化。"""
    if previous is None:
        return []
    result = []
    missing = object()
    for key in previous.get("overrides", {}):
        if any(previous.get(layer, {}).get(key,missing) != replacement.get(layer, {}).get(key,missing)
               for layer in ("base_global","base_template")):
            result.append(key)
    for node_id,fields in previous.get("node_overrides", {}).items():
        old = previous.get("base_nodes", {}).get(node_id,{})
        new = replacement.get("base_nodes", {}).get(node_id,{})
        for key in fields:
            if any(old.get(layer,{}).get(key,missing) != new.get(layer,{}).get(key,missing)
                   for layer in ("native","binding")):
                result.append(f"节点 {node_id} / {key}")
    return result
