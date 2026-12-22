import json
import sqlite3

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QDialog, QHBoxLayout, QLabel, QMessageBox, QPlainTextEdit, QPushButton, QVBoxLayout

from src.frame.common.exceptions import BusinessException
from src.frame.config.config_definition import BATCH, DEFAULT, GLOBAL, NODE
from .config_form import ConfigForm
from .desktop_style import use_theme


def _display(field, value):
    if value is None:
        return "未设置"
    if field.kind == "switch":
        return "开" if value else "关"
    if field.kind == "choice":
        return dict(field.choices)[value]
    return f"{value}{field.unit}" if value != "" else "空"


class ConfigDialog(QDialog):
    """全局设置允许确认保存。模板和节点预览没有写入入口。"""

    def __init__(self, service, parent=None, *, template_id=None, node_id=None):
        super().__init__(parent)
        self.service = service
        preview = template_id is not None
        self.setWindowTitle("参数预览" if preview else "全局参数表单")
        self.resize(810, 605)
        self.setObjectName("configDialog")
        use_theme(self, """
            QDialog#configDialog { background: #f5f7fb; }
            QTabWidget::pane { background: white; border: 1px solid #d9e0eb; }
            QTabBar::tab { padding: 9px 18px; color: #51647a; }
            QTabBar::tab:selected { color: #145cb0; background: white; border-top: 2px solid #226ac2; }
            QScrollArea { border: none; }
            QWidget#configBody { background: white; }
            QLabel { color: #21334a; }
            QLineEdit, QSpinBox, QDoubleSpinBox, QPlainTextEdit, QComboBox {
                border: 1px solid #bccbdd; border-radius: 4px; background: white; padding: 5px;
            }
            QPushButton { padding: 5px 12px; border-radius: 4px; border: 1px solid #c8d4e4;
                          background: white; color: #215994; }
            QPushButton:hover { background: #edf5ff; }
            QPushButton#save:enabled { background: #1665c1; color: white; border-color: #1665c1; }
            QPushButton:disabled { color: #91a0b3; border-color: #e1e7ee; background: #f8f9fb; }
            QPushButton:focus, QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus,
            QPlainTextEdit:focus, QComboBox:focus { border-color: #1665c1; }
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(14)
        if preview:
            self.original = service.preview(template_id, node_id)
            title = f"模板 {template_id}" + (f"  /  节点 {node_id}" if node_id is not None else "")
            intro = title + "    按统一规则预览参数和来源。试改不会保存，也不会影响执行中的任务。"
        else:
            self.expected = service.business_values()
            self.original = service.resolver.resolve(self.expected)
            intro = "各项右侧标明当前值的来源。保存时只更新已修改的全局参数。"
        header = QLabel(intro)
        header.setWordWrap(True)
        layout.addWidget(header)
        scope = BATCH if preview else GLOBAL
        keys = [f.key for f in self.original.registry.fields(scope)
                if NODE not in f.scopes or GLOBAL in f.scopes or self.original.sources[f.key] != DEFAULT]
        self.form = ConfigForm(self.original, scope, keys=keys)
        layout.addWidget(self.form)
        custom = [key for key in self.original.values if not self.original.registry.get(key)]
        if custom:
            extra = QPlainTextEdit()
            extra.setReadOnly(True)
            extra.setPlainText("\n".join(
                f"{key}  ·  {self.original.source_name(key)}\n"
                f"{json.dumps(self.original.values[key], ensure_ascii=False)}\n" for key in custom))
            self.form.tabs.addTab(extra, "自定义参数（只读）")
        footer = QHBoxLayout()
        footer.addStretch()
        close = QPushButton("关闭" if preview else "取消")
        close.clicked.connect(self.reject)
        footer.addWidget(close)
        if not preview:
            self.save_button = QPushButton("预览并保存")
            self.save_button.setObjectName("save")
            self.save_button.setEnabled(False)
            self.form.changed.connect(self._update_save)
            self.save_button.clicked.connect(self.save)
            footer.addWidget(self.save_button)
        layout.addLayout(footer)

    def _update_save(self):
        self.save_button.setEnabled(any(button.isEnabled() for button in self.form.undo.values()))

    def save(self):
        if not hasattr(self, "expected"):
            return
        try:
            changes = self.form.changes()
            if not changes:
                return
            updated = self.service.resolver.resolve({**self.expected, **changes})
            lines = []
            for diff in self.original.diff(updated):
                field = self.original.registry.get(diff.key)
                lines.append(f"{field.label}    {_display(field, diff.before)}  →  {_display(field, diff.after)}")
            confirm = QMessageBox(QMessageBox.Question, "确认更新全局参数", "\n".join(lines),
                                  QMessageBox.Save | QMessageBox.Cancel, self)
            confirm.setTextFormat(Qt.PlainText)
            confirm.setDefaultButton(QMessageBox.Cancel)
            if confirm.exec_() != QMessageBox.Save:
                return
            self.service.save_changes(changes, self.expected)
        except (BusinessException, OSError, sqlite3.Error) as exc:
            QMessageBox.warning(self, "保存失败", str(exc))
            return
        self.accept()


def open_config(parent, service, **context):
    try:
        dialog = ConfigDialog(service, parent, **context)
    except (BusinessException, sqlite3.Error) as exc:
        QMessageBox.warning(parent, "无法打开参数表单", f"{exc}\n请先在对应配置列表中修正原值。")
        return False
    dialog.setAttribute(Qt.WA_DeleteOnClose)
    return dialog.exec_() == QDialog.Accepted
