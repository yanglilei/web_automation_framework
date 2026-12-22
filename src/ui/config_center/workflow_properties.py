"""流程节点属性，保留原始绑定参数并提供类型化编辑。"""
import json

from PyQt5.QtCore import Qt,pyqtSignal
from PyQt5.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QFormLayout,QLabel,QPushButton,QComboBox,
                             QCheckBox,QPlainTextEdit,QGroupBox,QScrollArea,QListView,QSizePolicy,QStyledItemDelegate)
from src.frame.common.exceptions import BusinessException
from src.frame.config.config_definition import NODE
from src.frame.config.config_registry import REGISTRY, node_type_parameters
from src.frame.config.config_resolver import ConfigResolver
from src.frame.config.config_validator import convert
from src.frame.dao.base_db import config_object
from src.frame.services.workflow_service import safe_ref
from src.ui.widgets.config_field import ConfigField
from src.ui.config_center.workflow_canvas import TYPE_NAMES


class WorkflowProperties(QWidget):
    apply_requested=pyqtSignal()
    discard_requested=pyqtSignal()
    dirty_changed=pyqtSignal()
    start_requested=pyqtSignal(int)
    remove_requested=pyqtSignal(int)

    def __init__(self):
        super().__init__()
        self.node_id=None
        self.dirty=False
        self.loading=False
        self.controls={}
        self.layout_root=QVBoxLayout(self)
        self.layout_root.setContentsMargins(8,8,8,8)
        self.heading=QLabel("节点属性")
        self.heading.setStyleSheet("font-size:16px;font-weight:bold;color:#24364a")
        self.layout_root.addWidget(self.heading)
        self.scroll=QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.layout_root.addWidget(self.scroll,1)
        footer=QHBoxLayout()
        self.discard=QPushButton("撤销未应用")
        self.discard.clicked.connect(self.discard_requested)
        self.apply=QPushButton("应用属性")
        self.apply.setObjectName("primary")
        self.apply.clicked.connect(self.apply_requested)
        footer.addWidget(self.discard)
        footer.addWidget(self.apply)
        self.layout_root.addLayout(footer)
        self.clear()

    def _body(self):
        body=QWidget()
        layout=QVBoxLayout(body)
        layout.setContentsMargins(2,4,4,8)
        layout.setSpacing(10)
        self.scroll.setWidget(body)
        return layout

    def clear(self):
        self.node_id=None
        self.controls={}
        layout=self._body()
        label=QLabel("选择画布中的节点，查看属性和执行关系。")
        label.setWordWrap(True)
        layout.addWidget(label)
        layout.addStretch()
        self.dirty=False
        self.apply.setEnabled(False)
        self.discard.setEnabled(False)

    def changed(self,*_):
        if not self.loading:
            self.dirty=True
            self.apply.setEnabled(True)
            self.discard.setEnabled(True)
            self.dirty_changed.emit()

    @staticmethod
    def _combo(state,catalog,current):
        combo=QComboBox()
        combo.setView(QListView(combo))
        combo.setItemDelegate(QStyledItemDelegate(combo))
        combo.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed)
        combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        combo.setMinimumContentsLength(10)
        combo.currentTextChanged.connect(combo.setToolTip)
        combo.addItem("无",None)
        for node_id in state.nodes:
            row=catalog.get(node_id,{})
            combo.addItem(row.get("name",str(node_id))+" · "+row.get("code",str(node_id)),node_id)
        ref=safe_ref(current)
        index=combo.findData(ref)
        if current not in (None,"") and (ref is None or index<0):
            combo.addItem(f"无效引用：{current}",current)
            index=combo.count()-1
        combo.setCurrentIndex(max(0,index))
        return combo

    def load(self,state,session,node_id):
        self.loading=True
        try:
            self.node_id=node_id
            self.controls={}
            layout=self._body()
            row=state.nodes[node_id]
            native_row=session.catalog.get(node_id,{})
            title=QLabel(native_row.get("name",f"节点 {node_id}"))
            title.setTextFormat(Qt.PlainText)
            title.setWordWrap(True)
            title.setStyleSheet("font-size:16px;font-weight:600;color:#21364f")
            layout.addWidget(title)
            meta=QLabel(f"{TYPE_NAMES.get(native_row.get('type'),native_row.get('type','未知'))} · {native_row.get('code','')}")
            meta.setTextFormat(Qt.PlainText)
            meta.setStyleSheet("color:#65768a")
            layout.addWidget(meta)
            if native_row.get("component_path"):
                component=QLabel(native_row["component_path"])
                component.setTextFormat(Qt.PlainText)
                component.setWordWrap(True)
                component.setStyleSheet("color:#65768a;font-size:11px")
                layout.addWidget(component)
            buttons=QHBoxLayout()
            start=QPushButton("当前起点" if safe_ref(state.start_node_id)==node_id else "设为起点")
            start.setEnabled(safe_ref(state.start_node_id)!=node_id)
            start.clicked.connect(lambda:self.start_requested.emit(node_id))
            remove=QPushButton("从流程移除")
            remove.clicked.connect(lambda:self.remove_requested.emit(node_id))
            buttons.addWidget(start)
            buttons.addWidget(remove)
            layout.addLayout(buttons)
            details=QGroupBox("执行关系")
            form=QFormLayout(details)
            self.next_node=self._combo(state,session.catalog,row["next_node_id"])
            self.pre_node=self._combo(state,session.catalog,row["pre_node_id"])
            form.addRow("下一步",self.next_node)
            form.addRow("上一步",self.pre_node)
            self.next_initial=self.next_node.currentData()
            self.pre_initial=self.pre_node.currentData()
            issues=[]
            try:
                native=config_object(native_row.get("node_params"),"节点原始参数")
            except BusinessException as exc:
                native={}
                issues.append(str(exc)+"，请在节点库修复")
            try:
                bound=state.bound(node_id)
                raw=json.dumps(bound,ensure_ascii=False,indent=2)
            except BusinessException as exc:
                bound={}
                raw=str(row["bind_node_params"])
                issues.append(str(exc)+"，请在下方高级参数修复")
            effective={**native,**bound}
            try:
                enabled=convert(REGISTRY.get("is_support_relogin"),effective.get("is_support_relogin",False))
            except BusinessException as exc:
                enabled=False
                issues.append(str(exc))
            self.relogin=QCheckBox("启用异常重登")
            self.relogin.setChecked(enabled)
            self.target=self._combo(state,session.catalog,effective.get("relogin_node_id"))
            self.target.setEnabled(enabled)
            self.relogin_initial=(enabled,self.target.currentData())
            self.relogin.toggled.connect(self.target.setEnabled)
            form.addRow(self.relogin)
            form.addRow("重登目标",self.target)
            layout.addWidget(details)
            for combo in (self.next_node,self.pre_node,self.target):
                combo.currentIndexChanged.connect(self.changed)
            self.relogin.toggled.connect(self.changed)
            # 继承已登记参数时使用统一解析器，旧坏值仍可从高级原文修复。
            try:
                resolver=ConfigResolver()
                inherited=resolver.resolve(session.global_values,session.template_params,template_fields=session.template,node_defaults=native)
                resolved=resolver.resolve(session.global_values,session.template_params,bound,template_fields=session.template,node_defaults=native)
            except BusinessException:
                inherited=resolved=None
            scope=set(node_type_parameters(native_row.get("type")))
            scope=scope|{"is_support_hot_reload"}|set(native)|set(bound)
            group=QGroupBox("任务参数")
            group_layout=QVBoxLayout(group)
            for field in REGISTRY.fields(NODE):
                key=field.key
                if key not in scope or key in ("is_support_relogin","relogin_node_id"):continue
                base=inherited.values[key] if inherited else native.get(key,field.default)
                current=resolved.values[key] if resolved else effective.get(key,field.default)
                try:
                    base=convert(field,base)
                    current=convert(field,current)
                except BusinessException as exc:
                    issues.append(str(exc))
                    base=convert(field,field.default)
                    current=base
                checked=key in bound
                check=QCheckBox("独立覆盖")
                check.setChecked(checked)
                label_row=QHBoxLayout()
                label=QLabel(field.label)
                label.setToolTip(key+" "+field.description)
                label_row.addWidget(label)
                label_row.addStretch()
                source=QLabel("节点默认" if key in native else inherited.source_name(key) if inherited else "系统默认")
                source.setStyleSheet("color:#64748b;font-size:11px")
                label_row.addWidget(source)
                label_row.addWidget(check)
                editor=ConfigField(field,current)
                editor.setEnabled(checked)
                check.toggled.connect(lambda on,e=editor,v=base:self._toggle(on,e,v))
                editor.changed.connect(self.changed)
                check.toggled.connect(self.changed)
                group_layout.addLayout(label_row)
                group_layout.addWidget(editor)
                self.controls[key]=(check,editor,checked,current)
            if not self.controls:group_layout.addWidget(QLabel("可在高级参数中查看和编辑绑定值。"))
            layout.addWidget(group)
            advanced=QGroupBox("高级参数（当前模板绑定 JSON）")
            advanced_layout=QVBoxLayout(advanced)
            self.raw=QPlainTextEdit(raw)
            self.raw.setMinimumHeight(115)
            self.raw.setTabChangesFocus(True)
            self.raw.textChanged.connect(self.changed)
            advanced_layout.addWidget(self.raw)
            note=QLabel("普通参数通过上方控件修改；保留组件特有的自定义字段。")
            note.setWordWrap(True)
            note.setStyleSheet("color:#64748b;font-size:11px")
            advanced_layout.addWidget(note)
            layout.addWidget(advanced)
            if issues:
                warning=QLabel("\n".join(issues))
                warning.setTextFormat(Qt.PlainText)
                warning.setWordWrap(True)
                warning.setStyleSheet("color:#b42318")
                layout.insertWidget(2,warning)
            layout.addStretch()
            self.dirty=False
            self.apply.setEnabled(False)
            self.discard.setEnabled(False)
        finally:self.loading=False

    @staticmethod
    def _toggle(checked,editor,value):
        if not checked:editor.set_value(value)
        editor.setEnabled(checked)

    def apply_to(self,state,catalog):
        if self.node_id is None or not self.dirty:return
        node_id=self.node_id
        params=config_object(self.raw.toPlainText(),"任务参数")
        for key,(check,editor,old_checked,old_value) in self.controls.items():
            if check.isChecked():
                value=editor.value()
                if not old_checked or value!=old_value:params[key]=value
            elif old_checked:params.pop(key,None)
        state.nodes[node_id]["bind_node_params"]=params
        target=self.next_node.currentData()
        if target!=self.next_initial:state.connect(node_id,safe_ref(target))
        previous=self.pre_node.currentData()
        if previous!=self.pre_initial:
            if previous is not None and previous not in state.nodes:raise BusinessException("上一步目标无效")
            state.nodes[node_id]["pre_node_id"]=previous
        relogin=(self.relogin.isChecked(),self.target.currentData())
        if relogin!=self.relogin_initial:
            if relogin[0] and relogin[1] not in state.nodes:
                raise BusinessException("启用重登时请选择目标节点")
            state.connect_relogin(node_id,relogin[1] if relogin[0] else None)
