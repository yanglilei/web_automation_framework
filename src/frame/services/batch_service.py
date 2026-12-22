from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime
import json
from uuid import uuid4

from src.frame.common.exceptions import BusinessException
from src.frame.config.config_definition import GLOBAL, TEMPLATE, NODE
from src.frame.config.config_registry import REGISTRY
from src.frame.config.config_validator import convert, encode
from src.frame.dao.db_manager import db
from src.frame.dao.task_tmpl_config_dao import TaskTmplConfigDAO
from src.frame.services import snapshot_service as snapshots
from src.frame.services.user_import_service import account_digest, review_excel


def write_defaults(conn, template_id, updates, node_updates, scope):
    if scope not in (GLOBAL, TEMPLATE):
        return
    tmpl = TaskTmplConfigDAO._read(conn, template_id)
    for key, value in updates.items():
        definition = REGISTRY.get(key)
        if scope == GLOBAL:
            if definition and GLOBAL not in definition.scopes:
                raise BusinessException(f"{key} 不支持保存到全局")
            if not definition and not isinstance(value,str):
                raise BusinessException(f"自定义全局参数 {key} 请使用文本值")
            conn.execute("""INSERT INTO tb_data_dict(key,name,value) VALUES (?,?,?)
                ON CONFLICT(key) DO UPDATE SET value=excluded.value, update_time=CURRENT_TIMESTAMP""",
                (key, definition.label if definition else key, encode(definition, value) if definition else value))
        elif key in ("default_login_interval", "is_quit_browser_when_finished"):
            column = "login_interval" if key == "default_login_interval" else key
            conn.execute(f"UPDATE tb_task_tmpl SET {column}=?,update_time=CURRENT_TIMESTAMP WHERE id=?",
                         (int(convert(definition, value)), template_id))
            if key == "default_login_interval" and int(value) == 0:
                # 模板表中的 0 意味着继承，独立参数里的 0 是显式覆盖。
                tmpl[key] = 0
            else:
                tmpl.pop(key, None)
        elif definition and TEMPLATE not in definition.scopes:
            raise BusinessException(f"{key} 不支持保存到模板")
        else:
            tmpl[key] = convert(definition, value) if definition else value
    if scope == TEMPLATE:
        for node_id, changes in node_updates.items():
            row = conn.execute("SELECT id,node_params FROM tb_task_tmpl_node_mapping WHERE task_tmpl_id=? AND node_id=?",
                               (template_id, int(node_id))).fetchone()
            if not row:
                raise BusinessException("节点已移除，请刷新")
            params = json.loads(row["node_params"] or "{}")
            params.update(changes)
            conn.execute("UPDATE tb_task_tmpl_node_mapping SET node_params=? WHERE id=?",
                         (json.dumps(params, ensure_ascii=False), row["id"]))
        conn.execute("""INSERT INTO tb_task_tmpl_config(task_tmpl_id,task_tmpl_global_config_json) VALUES(?,?)
            ON CONFLICT(task_tmpl_id) DO UPDATE SET task_tmpl_global_config_json=excluded.task_tmpl_global_config_json,
            update_time=CURRENT_TIMESTAMP""", (template_id, json.dumps(tmpl, ensure_ascii=False)))
    elif node_updates:
        raise BusinessException("节点独立参数只能保存到模板或本次批次")


def create(conn, template_id, user_mode, user_info, *, overrides=None, node_overrides=None, scope="batch",
           priority=5, run_mode=None, batch_no=None, total_user=0):
    overrides, node_overrides = overrides or {}, node_overrides or {}
    # 先生成并校验完整快照，再在同一事务中保存默认值及批次。
    snapshot = snapshots.capture(conn, template_id, overrides, node_overrides)
    total_user = validate_users(snapshot, user_mode, user_info, total_user)
    write_defaults(conn, template_id, snapshot["overrides"], snapshot["node_overrides"], scope)
    if scope in (GLOBAL, TEMPLATE):
        snapshots.capture(conn, template_id)
    return insert_batch(conn, snapshot, user_mode, user_info, priority, total_user,
                        run_mode, batch_no=batch_no)


def validate_users(snapshot, user_mode, user_info, total_user=0):
    snapshot.pop("user_range_signature", None)
    if user_mode == 1:
        users, errors = review_excel(user_info)
        if errors:
            raise BusinessException("\n".join(errors[:20]))
        snapshot["user_range_signature"] = account_digest(u["username"] for u in users)
        total_user = len(users)
    elif user_mode == 2:
        if not isinstance(user_info, list) or not user_info or any(
                not isinstance(u, dict) or not str(u.get("username", "")).strip() or not str(u.get("password", "")).strip()
                for u in user_info):
            raise BusinessException("文本账号或密码无效")
        if len({u["username"] for u in user_info}) != len(user_info):
            raise BusinessException("存在重复账号")
        total_user = len(user_info)
    elif user_mode != 0:
        raise BusinessException("用户模式无效")
    return total_user


def insert_batch(conn, snapshot, user_mode, user_info, priority, total_user, run_mode, *, batch_no=None, remark=""):
    template = snapshot["task_tmpl"]
    template_id = template["id"]
    batch_no = batch_no or datetime.now().strftime("%Y%m%d%H%M%S") + "-" + uuid4().hex[:12]
    cur = conn.execute("""INSERT INTO tb_task_batch
        (task_tmpl_id,task_tmpl_name,business_type,project_id,project_name,user_info,priority,execute_status,
         user_mode,run_mode,batch_no,global_config,total_user,remark)
         VALUES(?,?,?,?,?,?,?,0,?,?,?,?,?,?)""",
        (template_id, template["name"], template["business_type"], template["project_id"], template["project_name"],
         json.dumps(user_info, ensure_ascii=False), priority, user_mode, run_mode or (2 if user_mode == 0 else 1),
         batch_no, json.dumps(snapshot["global_config"], ensure_ascii=False), total_user, remark))
    snapshots.save(conn, cur.lastrowid, snapshot)
    conn.execute("""INSERT INTO tb_user_preference(key,value) VALUES(?,?)
        ON CONFLICT(key) DO UPDATE SET value=excluded.value""", (f"recent:{template_id}", datetime.now().isoformat()))
    return cur.lastrowid


@dataclass(frozen=True)
class BatchDraft:
    batch: dict
    snapshot: dict
    legacy: bool


class BatchService:
    def __init__(self, database=db):
        self.db = database

    def create(self, template_id, user_mode, user_info, **kwargs):
        with self.db.task_batch_dao.get_db_connection(write=True) as conn:
            return create(conn, template_id, user_mode, user_info, **kwargs)

    def create_legacy_inputs(self, records):
        with self.db.task_batch_dao.get_db_connection(write=True) as conn:
            return [create(conn, row["task_tmpl_id"], row["user_mode"],
                           self.db.task_batch_dao.json_deserialize(row.get("user_info")), priority=row.get("priority", 5),
                           run_mode=row["run_mode"], batch_no=row["batch_no"]) for row in records]

    def _read_draft(self, conn, batch_id):
        row = conn.execute("SELECT * FROM tb_task_batch WHERE id=?", (batch_id,)).fetchone()
        if not row:
            raise BusinessException("任务批次不存在，请刷新列表")
        batch = self.db.task_batch_dao._read_batch(row)
        snapshot = snapshots.read(conn, batch)
        legacy = snapshot is None
        if legacy:
            snapshot = snapshots.capture(conn, batch["task_tmpl_id"], legacy_globals=batch["global_config"])
        return BatchDraft(batch, snapshot, legacy)

    def load_draft(self, batch_id, *, duplicate):
        with self.db.task_batch_dao.get_db_connection() as conn:
            conn.execute("BEGIN")
            draft = self._read_draft(conn, batch_id)
            if not duplicate and draft.batch["execute_status"] != 0:
                raise BusinessException("仅待运行任务可以修改配置")
            return draft

    def save_draft(self, draft, *, duplicate, user_mode, user_info, priority, remark, overrides, node_overrides):
        batch_id = draft.batch["id"]
        if type(priority) is not int or not 1 <= priority <= 10:
            raise BusinessException("优先级必须在 1 到 10 之间")
        with self.db.task_batch_dao.get_db_connection(write=True) as conn:
            current = self._read_draft(conn, batch_id)
            batch = current.batch
            if not duplicate and batch["execute_status"] != 0:
                raise BusinessException("仅待运行任务可以修改配置")
            fields = ("batch_no", "user_mode", "user_info", "run_mode", "priority", "remark")
            if (current.legacy != draft.legacy or current.snapshot != draft.snapshot or
                    any(batch[key] != draft.batch[key] for key in fields)):
                raise BusinessException("任务配置已变化，请重新打开配置页")
            if duplicate and not conn.execute(
                    "SELECT 1 FROM tb_task_tmpl WHERE id=? AND status=1", (batch["task_tmpl_id"],)
            ).fetchone():
                raise BusinessException("请先启用任务模板，再复制任务")

            if overrides == current.snapshot["overrides"] and node_overrides == current.snapshot["node_overrides"]:
                snapshot = deepcopy(current.snapshot)
            else:
                snapshot = snapshots.with_overrides(current.snapshot, overrides, node_overrides)
            total_user = validate_users(snapshot, user_mode, user_info)
            run_mode = batch["run_mode"] if user_mode == batch["user_mode"] else (2 if user_mode == 0 else 1)
            if duplicate:
                return insert_batch(conn, snapshot, user_mode, user_info, priority, total_user, run_mode, remark=remark)

            conn.execute("""UPDATE tb_task_batch SET user_mode=?,user_info=?,priority=?,remark=?,run_mode=?,total_user=?
                WHERE id=?""", (user_mode, json.dumps(user_info, ensure_ascii=False), priority, remark,
                                 run_mode, total_user, batch_id))
            snapshots.save(conn, batch_id, snapshot)
            return batch_id

    def preview_sync(self, ids, *, keep_overrides=True):
        with self.db.task_batch_dao.get_db_connection() as conn:
            conn.execute("BEGIN")
            result = []
            for batch_id in ids:
                row = conn.execute("SELECT * FROM tb_task_batch WHERE id=?", (batch_id,)).fetchone()
                if not row or row["execute_status"] != 0:
                    raise BusinessException("仅待运行批次可以同步")
                old, new = snapshots.sync_preview(conn, dict(row), keep_overrides=keep_overrides)
                result.append((batch_id, old, new))
            return result

    def sync(self, proposals, *, keep_overrides=True):
        with self.db.task_batch_dao.get_db_connection(write=True) as conn:
            for batch_id, old, new in proposals:
                row = conn.execute("SELECT * FROM tb_task_batch WHERE id=?", (batch_id,)).fetchone()
                if not row or row["execute_status"] != 0:
                    raise BusinessException("批次已提交或状态已变化")
                current_old, current_new = snapshots.sync_preview(conn, dict(row), keep_overrides=keep_overrides)
                if (old, new) != (current_old, current_new):
                    raise BusinessException("配置已变化，请重新预览同步")
                snapshots.save(conn, batch_id, new)
