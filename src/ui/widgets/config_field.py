import json

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtGui import QColor, QPainter, QPen
from PyQt5.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QHBoxLayout,
                             QLineEdit, QListWidget, QListWidgetItem, QPlainTextEdit, QPushButton,
                             QSpinBox, QWidget)

from src.frame.config.config_validator import convert
from .desktop_style import desktop_theme


class Switch(QCheckBox):
    """保留复选框的键盘和辅助功能，使用滑块区分开关状态。"""

    def __init__(self, accent="#1665c1"):
        super().__init__()
        self.accent = QColor(accent)
        desktop_theme().changed.connect(self.update)
        self.setFixedSize(52, 28)
        self.setCursor(Qt.PointingHandCursor)

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def paintEvent(self, event):
        accent = QColor(desktop_theme().color(self.accent.name()))
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        if not self.isEnabled():
            painter.setOpacity(0.5)
        painter.setBrush(accent if self.isChecked() else QColor("#687788"))
        painter.drawRoundedRect(3, 3, 46, 22, 11, 11)
        painter.setBrush(Qt.white)
        painter.drawEllipse(29 if self.isChecked() else 5, 5, 18, 18)
        if self.hasFocus():
            painter.setPen(QPen(accent.darker(112), 1, Qt.DotLine))
            painter.setBrush(Qt.NoBrush)
            painter.drawRoundedRect(1, 1, 50, 26, 13, 13)


class ConfigField(QWidget):
    changed = pyqtSignal()

    def __init__(self, definition, value, parent=None, *, switch_accent="#1665c1"):
        super().__init__(parent)
        self.definition = definition
        kind = definition.kind
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        if kind in ("integer", "decimal"):
            editor = QSpinBox() if kind == "integer" else QDoubleSpinBox()
            if kind == "decimal":
                editor.setDecimals(definition.decimals)
            editor.setRange(definition.minimum - int(definition.optional), definition.maximum)
            if definition.optional:
                editor.setSpecialValueText("未设置")
            if definition.unit:
                editor.setSuffix(" " + definition.unit)
            signal = editor.valueChanged
        elif kind == "switch":
            editor = Switch(switch_accent)
            signal = editor.toggled
        elif kind == "choice":
            editor = QComboBox()
            for code, name in definition.choices:
                editor.addItem(name, code)
            signal = editor.currentIndexChanged
        elif kind == "multi":
            editor = QListWidget()
            editor.setMaximumHeight(125)
            for code, name in definition.choices:
                item = QListWidgetItem(name, editor)
                item.setData(Qt.UserRole, code)
                item.setCheckState(Qt.Unchecked)
            signal = editor.itemChanged
        elif kind == "json":
            editor = QPlainTextEdit()
            editor.setMaximumHeight(125)
            signal = editor.textChanged
        else:
            editor = QLineEdit()
            signal = editor.textChanged
        self.editor = editor
        layout.addWidget(editor)
        if kind == "switch":
            layout.addStretch()
        if kind == "file":
            browse = QPushButton("浏览…")
            browse.setAutoDefault(False)
            browse.clicked.connect(self._choose_file)
            layout.addWidget(browse)
        editor.setAccessibleName(definition.label)
        editor.setToolTip(definition.description or definition.key)
        self.setFocusProxy(editor)
        self.set_value(value)
        signal.connect(lambda *_: self.changed.emit())

    def _choose_file(self):
        path, _ = QFileDialog.getOpenFileName(self, self.definition.label, self.editor.text())
        if path:
            self.editor.setText(path)

    def set_value(self, value):
        value = convert(self.definition, value)
        kind, editor = self.definition.kind, self.editor
        blocked = editor.blockSignals(True)
        try:
            if kind in ("integer", "decimal"):
                editor.setValue(value if value is not None else editor.minimum())
            elif kind == "switch":
                editor.setChecked(value)
            elif kind == "choice":
                editor.setCurrentIndex(editor.findData(value))
            elif kind == "multi":
                for i in range(editor.count()):
                    item = editor.item(i)
                    item.setCheckState(Qt.Checked if item.data(Qt.UserRole) in value else Qt.Unchecked)
            elif kind == "json":
                editor.setPlainText(json.dumps(value, ensure_ascii=False, indent=2))
            else:
                editor.setText(value or "")
        finally:
            editor.blockSignals(blocked)

    def value(self):
        kind, editor = self.definition.kind, self.editor
        if kind in ("integer", "decimal"):
            raw = editor.value()
            if self.definition.optional and raw == editor.minimum():
                raw = None
        elif kind == "switch":
            raw = editor.isChecked()
        elif kind == "choice":
            raw = editor.currentData()
        elif kind == "multi":
            raw = [editor.item(i).data(Qt.UserRole) for i in range(editor.count())
                   if editor.item(i).checkState() == Qt.Checked]
        elif kind == "json":
            raw = editor.toPlainText()
        else:
            raw = editor.text()
        return convert(self.definition, raw)
