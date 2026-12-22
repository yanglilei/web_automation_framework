"""编辑模板独立参数并查看与全局参数的差异。"""
import json

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QGridLayout,QLabel,QCheckBox,QPushButton,
                             QScrollArea,QWidget,QTabWidget,QPlainTextEdit,QSpinBox,QMessageBox)
from src.frame.common.exceptions import BusinessException
from src.frame.config.config_definition import TEMPLATE
from src.frame.config.config_registry import REGISTRY
from src.frame.config.config_validator import convert
from src.frame.dao.base_db import config_object
from src.ui.widgets.config_field import ConfigField
from src.ui.widgets.config_dialog import _display
from src.ui.widgets.desktop_style import use_theme
from src.ui.config_center.ui_global_settings import confirm_changes


class ReloginEditor(QWidget):
    def __init__(self, value):
        super().__init__()
        layout=QVBoxLayout(self)
        layout.setContentsMargins(0,0,0,0)
        self.base=dict(value)
        row=QHBoxLayout()
        row.addWidget(QLabel("最大重登次数"))
        self.count=QSpinBox()
        self.count.setRange(0,2147483647)
        self.count.setValue(value.get("max_task_relogin_times",3))
        row.addWidget(self.count)
        row.addStretch()
        layout.addLayout(row)
        self.keywords=QPlainTextEdit("\n".join(value.get("relogin_trigger_errors",[])))
        self.keywords.setPlaceholderText("每行一个异常触发关键词")
        self.keywords.setMaximumHeight(80)
        layout.addWidget(self.keywords)

    def set_value(self,value):
        self.base=dict(value)
        self.count.setValue(value.get("max_task_relogin_times",3))
        self.keywords.setPlainText("\n".join(value.get("relogin_trigger_errors",[])))

    def value(self):
        result=dict(self.base)
        if "max_task_relogin_times" in result or self.count.value()!=3:
            result["max_task_relogin_times"]=self.count.value()
        keywords=[word.strip() for word in self.keywords.toPlainText().splitlines() if word.strip()]
        if "relogin_trigger_errors" in result or keywords:
            result["relogin_trigger_errors"]=keywords
        return convert(REGISTRY.get("relogin_config"),result)


class TemplateDefaultsDialog(QDialog):
    def __init__(self, service,template_id,parent=None):
        super().__init__(parent)
        self.service,self.template_id=service,template_id
        self.row,self.raw,self.global_values,self.inherited,self.effective=service.defaults(template_id)
        self.controls={}
        self.setWindowTitle(f"模板默认参数 · {self.row['name']}")
        self.resize(900,650)
        use_theme(self, """
            QDialog { background:#f5f7fb; }
            QTabWidget::pane { background:white;border:1px solid #d9e3ee; }
            QTabBar::tab { padding:9px 16px;color:#475870; }
            QTabBar::tab:selected { background:white;color:#125eae;border-top:2px solid #1665c1; }
            QWidget#defaultsBody { background:white; }
            QLabel { color:#24364a; }
            QLineEdit,QComboBox,QPlainTextEdit,QSpinBox { background:white;border:1px solid #bccbdd;border-radius:4px;padding:5px; }
            QLineEdit:disabled,QComboBox:disabled,QPlainTextEdit:disabled,QSpinBox:disabled {
                background:#f2f5f9;color:#53657a;border-color:#dbe2eb;
            }
            QPushButton { background:white;border:1px solid #c8d5e4;border-radius:4px;padding:6px 13px; }
            QPushButton#primary { background:#1665c1;color:white;border-color:#1665c1; }
        """)
        layout=QVBoxLayout(self)
        layout.addWidget(QLabel("开启独立设置后覆盖全局默认，取消勾选后重新继承。"))
        self.tabs=QTabWidget()
        layout.addWidget(self.tabs,1)
        for category in REGISTRY.categories(TEMPLATE):
            scroll=QScrollArea()
            scroll.setWidgetResizable(True)
            body=QWidget()
            body.setObjectName("defaultsBody")
            grid=QGridLayout(body)
            grid.setColumnStretch(1,1)
            grid.setVerticalSpacing(10)
            grid.addWidget(QLabel("参数"),0,0)
            grid.addWidget(QLabel("模板生效值"),0,1)
            grid.addWidget(QLabel("全局或系统默认"),0,2)
            grid.addWidget(QLabel("独立设置"),0,3)
            for i,field in enumerate(REGISTRY.fields(TEMPLATE,category),1):
                val=self.effective.values[field.key]
                inherited=self.inherited.values[field.key]
                checked=self.effective.sources[field.key]==TEMPLATE
                check=QCheckBox("独立")
                check.setChecked(checked)
                editor=ReloginEditor(val) if field.key=="relogin_config" else ConfigField(field,val)
                editor.setEnabled(checked)
                check.toggled.connect(lambda flag,e=editor,v=inherited:self.toggle(flag,e,v))
                if field.key=="is_quit_browser_when_finished":
                    check.setChecked(True)
                    check.setEnabled(False)
                    editor.setEnabled(True)
                label=QLabel(field.label)
                label.setToolTip(field.description or field.key)
                grid.addWidget(label,i,0)
                grid.addWidget(editor,i,1)
                inherited_label = (f"{inherited.get('max_task_relogin_times',3)} 次 / "
                                   f"{len(inherited.get('relogin_trigger_errors',[]))} 个关键词"
                                   if field.key=="relogin_config" else _display(field,inherited))
                global_label=QLabel(inherited_label)
                global_label.setWordWrap(True)
                global_label.setMinimumWidth(120)
                global_label.setToolTip(self.inherited.source_name(field.key))
                grid.addWidget(global_label,i,2)
                grid.addWidget(check,i,3)
                self.controls[field.key]=(check,editor,checked,val)
            grid.setRowStretch(i+1,1)
            scroll.setWidget(body)
            self.tabs.addTab(scroll,category)
        advanced=QWidget()
        advanced_layout=QVBoxLayout(advanced)
        advanced_layout.addWidget(QLabel("未登记的模板独立参数，保留原 JSON 字段及类型。"))
        self.original_custom={k:v for k,v in self.raw.items() if not REGISTRY.get(k) and k!="login_interval"}
        self.custom=QPlainTextEdit(json.dumps(self.original_custom,ensure_ascii=False,indent=2))
        advanced_layout.addWidget(self.custom)
        self.tabs.addTab(advanced,"高级参数")
        footer=QHBoxLayout()
        footer.addStretch()
        cancel=QPushButton("取消")
        cancel.clicked.connect(self.reject)
        save=QPushButton("预览并保存")
        save.setObjectName("primary")
        save.clicked.connect(self.save)
        footer.addWidget(cancel)
        footer.addWidget(save)
        layout.addLayout(footer)

    @staticmethod
    def toggle(checked,editor,inherited):
        if not checked:
            editor.set_value(inherited)
        editor.setEnabled(checked)

    def changes(self):
        overrides,inherit={},set()
        for key,(check,editor,old_checked,old_value) in self.controls.items():
            if check.isChecked():
                value=editor.value()
                if not old_checked or value!=old_value:
                    overrides[key]=value
            elif old_checked:
                inherit.add(key)
        custom=config_object(self.custom.toPlainText(),"模板高级参数")
        return overrides,inherit,custom

    def save(self):
        try:
            overrides,inherit,custom=self.changes()
            changes=[]
            for key,value in overrides.items():
                field=REGISTRY.get(key)
                changes.append(f"{field.label}：{_display(field,self.effective.values[key])} → {_display(field,value)}（模板独立）")
            for key in inherit:
                field=REGISTRY.get(key)
                changes.append(f"{field.label}：{_display(field,self.effective.values[key])} → {_display(field,self.inherited.values[key])}（继承）")
            if custom!=self.original_custom:
                changes.append("高级参数\n"+json.dumps(self.original_custom,ensure_ascii=False,indent=2)
                               +"\n→\n"+json.dumps(custom,ensure_ascii=False,indent=2))
            if not changes:return
            if not confirm_changes(self,"模板参数变更预览","\n\n".join(changes)):return
            self.service.save_defaults(self.template_id,self.row,self.raw,self.global_values,overrides,inherit,custom)
            self.accept()
        except Exception as exc:
            QMessageBox.warning(self,"保存失败",str(exc))
