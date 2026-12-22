"""可复用的分组参数表单，仅返回差异，不负责持久化。"""
from functools import partial

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtWidgets import (QGridLayout, QLabel, QPushButton, QScrollArea, QTabWidget,
                             QVBoxLayout, QWidget)

from src.frame.common.exceptions import BusinessException
from src.frame.config.config_definition import SOURCE_NAMES
from .config_field import ConfigField
from .desktop_style import ACCENT, ERROR, use_theme


class ConfigForm(QWidget):
    changed = pyqtSignal()

    def __init__(self, resolved, scope, parent=None, *, keys=None):
        super().__init__(parent)
        self.resolved = resolved
        self.scope = scope
        self.fields, self.sources, self.undo, self.pages = {}, {}, {}, {}
        self.errors = {}
        self.tabs = QTabWidget()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.tabs)
        registry = resolved.registry
        for category in registry.categories(scope):
            group = [d for d in registry.fields(scope, category) if keys is None or d.key in keys]
            if not group:
                continue
            page = QScrollArea()
            page.setWidgetResizable(True)
            body = QWidget()
            body.setObjectName("configBody")
            grid = QGridLayout(body)
            grid.setContentsMargins(16, 18, 16, 18)
            grid.setVerticalSpacing(12)
            grid.setColumnStretch(1, 1)
            page.setWidget(body)
            self.tabs.addTab(page, category)
            for i, definition in enumerate(group):
                key = definition.key
                editor = ConfigField(definition, resolved.values[key])
                label = QLabel(definition.label)
                label.setToolTip(key)
                label.setBuddy(editor.editor)
                source = QLabel(resolved.source_name(key))
                source.setMinimumWidth(85)
                reset = QPushButton("撤销")
                reset.setAutoDefault(False)
                reset.setToolTip("恢复打开窗口时的值")
                reset.setEnabled(False)
                row = 3 * i
                grid.addWidget(label, row, 0)
                grid.addWidget(editor, row, 1)
                grid.addWidget(source, row, 2)
                grid.addWidget(reset, row, 3)
                if definition.description:
                    note = QLabel(definition.description)
                    note.setWordWrap(True)
                    note.setStyleSheet("color:#57677a;font-size:12px;")
                    grid.addWidget(note, row + 1, 1, 1, 3)
                error = QLabel()
                error.setTextFormat(Qt.PlainText)
                error.setWordWrap(True)
                error.setStyleSheet(f"color: {ERROR};")
                error.hide()
                grid.addWidget(error, row + 2, 1, 1, 3)
                self.errors[key] = error
                self.fields[key], self.sources[key], self.undo[key], self.pages[key] = editor, source, reset, page
                editor.changed.connect(partial(self._changed, key))
                reset.clicked.connect(partial(self.reset, key))
            grid.setRowStretch(len(group) * 3, 1)

    def reset(self, key):
        self.fields[key].set_value(self.resolved.values[key])
        self._changed(key)

    def _changed(self, key):
        label = self.sources[key]
        try:
            dirty = self.fields[key].value() != self.resolved.values[key]
            label.setText(SOURCE_NAMES[self.scope] + " · 已改" if dirty else self.resolved.source_name(key))
            use_theme(label, f"color: {ACCENT};" if dirty else "")
            self.errors[key].hide()
        except BusinessException as exc:
            dirty = True
            label.setText("格式错误")
            use_theme(label, f"color: {ERROR};")
            self.errors[key].setText(str(exc))
            self.errors[key].show()
        self.undo[key].setEnabled(dirty)
        self.changed.emit()

    def changes(self):
        edits = {}
        for key, editor in self.fields.items():
            try:
                value = editor.value()
            except BusinessException:
                self.tabs.setCurrentWidget(self.pages[key])
                self.pages[key].ensureWidgetVisible(editor)
                editor.setFocus()
                raise
            if value != self.resolved.values[key]:
                edits[key] = value
        return edits
