"""流程图草稿、布局与原执行关系的原子保存。"""
from copy import deepcopy
from dataclasses import dataclass
import json
import math

from src.frame.common.exceptions import BusinessException
from src.frame.config.config_definition import NODE
from src.frame.config.config_registry import REGISTRY,is_system_key
from src.frame.config.config_validator import convert
from src.frame.dao.base_db import config_object
from src.frame.dao.db_manager import db
from src.frame.dao.task_node_mapping_dao import mapping_rows,node_ref,validate_links
from src.frame.dao.task_tmpl_config_dao import TaskTmplConfigDAO


def safe_ref(value):
    try:
        return node_ref(value)
    except BusinessException:
        return None


@dataclass
class WorkflowState:
    start_node_id: object
    nodes: dict
    positions: dict

    def clone(self):
        return deepcopy(self)

    def bound(self,node_id):
        return config_object(self.nodes[node_id]["bind_node_params"],f"节点 {node_id} 任务参数")

    def effective(self,node_id,catalog):
        native=config_object(catalog[node_id]["node_params"],f"节点 {node_id} 原始参数")
        return {**native,**self.bound(node_id)}

    def relogin(self,node_id,catalog):
        params=self.effective(node_id,catalog)
        enabled=convert(REGISTRY.get("is_support_relogin"),params.get("is_support_relogin",False))
        return enabled, node_ref(params.get("relogin_node_id")) if enabled else None

    def connect(self,source,target):
        if source not in self.nodes or (target is not None and target not in self.nodes):
            raise BusinessException("请选择流程中的有效节点")
        old=safe_ref(self.nodes[source]["next_node_id"])
        if old==target and self.nodes[source]["next_node_id"] in (target,None,""):
            return
        if old in self.nodes and safe_ref(self.nodes[old]["pre_node_id"])==source:
            self.nodes[old]["pre_node_id"]=None
        self.nodes[source]["next_node_id"]=target
        if target is not None and safe_ref(self.nodes[target]["pre_node_id"]) is None:
            self.nodes[target]["pre_node_id"]=source

    def connect_relogin(self,source,target):
        if source not in self.nodes or (target is not None and target not in self.nodes):
            raise BusinessException("请选择流程中的有效重登节点")
        params=self.bound(source)
        params.update(is_support_relogin=target is not None,relogin_node_id=target)
        self.nodes[source]["bind_node_params"]=params

    def add(self,node_id,position):
        if node_id in self.nodes:
            raise BusinessException("该节点已在当前模板中")
        self.nodes[node_id]={"node_id":node_id,"pre_node_id":None,"next_node_id":None,"bind_node_params":{}}
        self.positions[node_id]=tuple(position)
        if len(self.nodes)==1 and self.start_node_id is None:
            self.start_node_id=node_id

    def remove(self,node_id,catalog):
        if node_id not in self.nodes:return
        self.nodes.pop(node_id)
        self.positions.pop(node_id,None)
        if safe_ref(self.start_node_id)==node_id:
            self.start_node_id=None
        for key,row in self.nodes.items():
            if safe_ref(row["next_node_id"])==node_id:row["next_node_id"]=None
            if safe_ref(row["pre_node_id"])==node_id:row["pre_node_id"]=None
            try:
                enabled,target=self.relogin(key,catalog)
                if not enabled:
                    target=safe_ref(self.effective(key,catalog).get("relogin_node_id"))
            except (BusinessException,KeyError):
                # 历史坏参数保留原文，校验会指出需修复的节点。
                continue
            if target==node_id:
                self.connect_relogin(key,None)

    def auto_layout(self):
        positions={}
        order=list(self.nodes)
        start=safe_ref(self.start_node_id)
        if start in self.nodes:
            order.remove(start)
            order.insert(0,start)
        column=0
        for root in order:
            if root in positions:continue
            current=root
            row=0
            while current in self.nodes and current not in positions:
                positions[current]=(80.+(column+row//6)*290.,70.+(row%6)*160.)
                current=safe_ref(self.nodes[current]["next_node_id"])
                row+=1
            column+=max(1,(row+5)//6)
        self.positions=positions


@dataclass
class WorkflowSession:
    template: dict
    catalog: dict
    initial: WorkflowState
    original_rows: list
    raw_layout: str | None
    global_values: dict
    template_params: dict
    notices: list


class WorkflowService:
    def __init__(self,database=db):
        self.db=database
        self.dao=database.task_tmpl_node_mapping_dao

    @staticmethod
    def _layout(conn,template_id):
        row=conn.execute("SELECT positions FROM tb_workflow_layout WHERE task_tmpl_id=?",(template_id,)).fetchone()
        return row[0] if row else None

    @staticmethod
    def _position(value):
        if (not isinstance(value,(list,tuple)) or len(value)!=2 or
                any(type(n) not in (int,float) or not math.isfinite(n) or abs(n)>1_000_000 for n in value)):
            raise BusinessException("节点画布位置无效")
        return tuple(float(n) for n in value)

    def load(self,template_id):
        with self.dao.get_db_connection() as conn:
            conn.execute("BEGIN")
            return self._load(conn,template_id)

    def _load(self,conn,template_id):
        row=conn.execute("SELECT * FROM tb_task_tmpl WHERE id=?",(template_id,)).fetchone()
        if not row:
            raise BusinessException("模板不存在，请刷新")
        template=dict(row)
        rows=mapping_rows(conn,template_id)
        catalog={r["id"]:dict(r) for r in conn.execute("SELECT * FROM tb_node ORDER BY type,name,id")}
        raw_layout=self._layout(conn,template_id)
        globals_now={r["key"]:r["value"] for r in conn.execute("SELECT key,value FROM tb_data_dict") if not is_system_key(r["key"])}
        notices=[]
        try:
            template_params=TaskTmplConfigDAO._read(conn,template_id)
        except BusinessException as exc:
            template_params={}
            notices.append(str(exc))
        nodes={}
        for item in rows:
            node_id=item["node_id"]
            if node_id in nodes:
                raise BusinessException("模板存在重复节点绑定，请先在列表配置中移除重复记录")
            nodes[node_id]={k:item[k] for k in ("node_id","pre_node_id","next_node_id","bind_node_params")}
        state=WorkflowState(template["start_node_id"],nodes,{})
        state.auto_layout()
        if raw_layout is not None:
            try:
                values=config_object(raw_layout,"流程布局")
                saved={int(key):self._position(value) for key,value in values.items()}
                for key in nodes:
                    if key in saved:state.positions[key]=saved[key]
            except (BusinessException,ValueError,TypeError):
                notices.append("旧画布布局无效，已使用自动布局；保存后更新布局")
        return WorkflowSession(template,catalog,state,rows,raw_layout,globals_now,template_params,notices)

    def validate(self,state,catalog):
        errors,warnings=[],[]
        try:
            start=node_ref(state.start_node_id)
            if start is None:
                warnings.append("尚未设置起始节点，保存后仍需设置起点才能运行")
            elif start not in state.nodes:
                errors.append("起始节点不在当前流程中")
        except BusinessException as exc:
            errors.append(str(exc))
        for node_id,row in state.nodes.items():
            name=catalog.get(node_id,{}).get("name",str(node_id))
            if node_id not in catalog:
                errors.append(f"{name}：节点库定义不存在")
                continue
            try:
                if row["node_id"]!=node_id:raise BusinessException("节点标识不一致")
                self._position(state.positions[node_id])
                params=state.effective(node_id,catalog)
                for key,value in params.items():
                    field=REGISTRY.get(key)
                    if field and NODE in field.scopes:
                        convert(field,value)
                for key,label in (("pre_node_id","上一步"),("next_node_id","下一步")):
                    target=node_ref(row[key])
                    if target is not None and target not in state.nodes:
                        raise BusinessException(f"{label}目标不在流程中")
                enabled,target=state.relogin(node_id,catalog)
                if enabled and target not in state.nodes:
                    raise BusinessException("已启用重登，但目标节点无效")
                if not catalog[node_id]["status"]:
                    warnings.append(f"{name}：节点库定义已停用")
                if not catalog[node_id]["component_path"]:
                    errors.append(f"{name}：缺少组件路径")
            except (BusinessException,KeyError,ValueError,TypeError) as exc:
                errors.append(f"{name}：{exc}")
        if safe_ref(state.start_node_id) in state.nodes:
            reached=set()
            pending=[safe_ref(state.start_node_id)]
            while pending:
                current=pending.pop()
                if current in reached or current not in state.nodes:continue
                reached.add(current)
                pending.append(safe_ref(state.nodes[current]["next_node_id"]))
                try:
                    enabled,target=state.relogin(current,catalog)
                    if enabled:pending.append(target)
                except (BusinessException,KeyError):pass
            if len(reached)<len(state.nodes):
                names=[catalog.get(k,{}).get("name",str(k)) for k in state.nodes if k not in reached]
                warnings.append("从起点无法到达："+ "、".join(names))
        return errors,warnings

    def save(self,session,state):
        errors,_=self.validate(state,session.catalog)
        if errors:raise BusinessException("\n".join(errors))
        template_id=session.template["id"]
        with self.dao.get_db_connection(write=True) as conn:
            current=conn.execute("SELECT start_node_id FROM tb_task_tmpl WHERE id=?",(template_id,)).fetchone()
            if (not current or current[0]!=session.template["start_node_id"]
                    or mapping_rows(conn,template_id)!=session.original_rows
                    or self._layout(conn,template_id)!=session.raw_layout):
                raise BusinessException("流程已在其他窗口修改，请保留草稿并重新打开模板核对")
            current_catalog={r["id"]:dict(r) for r in conn.execute("SELECT * FROM tb_node")}
            for node_id in state.nodes:
                if current_catalog.get(node_id)!=session.catalog.get(node_id):
                    raise BusinessException("节点库定义已改变，请核对后重新打开模板")
            original={row["node_id"]:row for row in session.original_rows}
            for node_id,row in original.items():
                if node_id not in state.nodes:
                    conn.execute("DELETE FROM tb_task_tmpl_node_mapping WHERE id=?",(row["id"],))
            for node_id,row in state.nodes.items():
                params=config_object(row["bind_node_params"],"任务参数")
                pre,next_id=node_ref(row["pre_node_id"]),node_ref(row["next_node_id"])
                previous=original.get(node_id)
                if previous is None:
                    conn.execute("""INSERT INTO tb_task_tmpl_node_mapping(task_tmpl_id,node_id,pre_node_id,next_node_id,node_params)
                        VALUES(?,?,?,?,?)""",(template_id,node_id,pre,next_id,json.dumps(params,ensure_ascii=False)))
                else:
                    try:
                        previous_params=config_object(previous["bind_node_params"],"任务参数")
                    except BusinessException:
                        previous_params=None
                    raw=previous["bind_node_params"] if params==previous_params else json.dumps(params,ensure_ascii=False)
                    try:
                        if pre==node_ref(previous["pre_node_id"]):pre=previous["pre_node_id"]
                    except BusinessException:pass
                    try:
                        if next_id==node_ref(previous["next_node_id"]):next_id=previous["next_node_id"]
                    except BusinessException:pass
                    # 保存布局时不修改有效的业务参数及记录 ID。
                    if previous["pre_node_id"]!=pre or previous["next_node_id"]!=next_id or previous["bind_node_params"]!=raw:
                        conn.execute("""UPDATE tb_task_tmpl_node_mapping SET pre_node_id=?,next_node_id=?,node_params=? WHERE id=?""",
                                     (pre,next_id,raw,previous["id"]))
            business_changed=(session.initial.start_node_id!=state.start_node_id or session.initial.nodes!=state.nodes)
            if business_changed:
                conn.execute("UPDATE tb_task_tmpl SET start_node_id=?,update_time=CURRENT_TIMESTAMP WHERE id=?",
                             (node_ref(state.start_node_id),template_id))
            validate_links(conn,template_id)
            payload=json.dumps({str(k):self._position(state.positions[k]) for k in state.nodes},
                               ensure_ascii=False,allow_nan=False)
            conn.execute("""INSERT INTO tb_workflow_layout(task_tmpl_id,positions) VALUES (?,?)
                ON CONFLICT(task_tmpl_id) DO UPDATE SET positions=excluded.positions,updated_at=CURRENT_TIMESTAMP""",
                (template_id,payload))
            saved=self._load(conn,template_id)
        return saved
