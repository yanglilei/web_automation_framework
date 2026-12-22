"""节点库参数的可视化编辑与 JSON 编辑共用同一份业务数据。"""
import json
from functools import partial

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtWidgets import (QCheckBox, QComboBox, QGridLayout, QGroupBox, QHBoxLayout,
                             QLabel, QLineEdit, QPlainTextEdit, QPushButton, QScrollArea,
                             QStackedWidget, QVBoxLayout, QWidget)

from src.frame.common.exceptions import BusinessException
from src.frame.config.config_definition import NODE, ConfigDefinition
from src.frame.config.config_registry import REGISTRY, node_type_parameters
from src.frame.config.config_validator import convert
from src.frame.dao.base_db import config_object
from .config_field import ConfigField


VALUE_TYPES = (("text", "文本"), ("integer", "整数"), ("decimal", "小数"),
               ("switch", "布尔"), ("array", "数组"), ("object", "对象"), ("null", "空值"))
JSON_FIELD = ConfigDefinition("value", "参数值", "节点参数", "json", {})


def _kind(value):
    return {str: "text", int: "integer", float: "decimal", bool: "switch",
            list: "array", dict: "object", type(None): "null"}[type(value)]


def _json(value):
    return json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)


def _definition(key):
    field = REGISTRY.get(key)
    return field if field and NODE in field.scopes else None


def _validated(params):
    params = config_object(params, "节点参数")
    for key, value in params.items():
        if not isinstance(key, str) or not key.strip():
            raise BusinessException("参数名称不能为空")
        field = _definition(key)
        if field:
            # 校验旧格式但保留原始值，避免仅打开表单就改变参数的类型。
            convert(field, value)
    return params


class ParameterValue(QWidget):
    changed = pyqtSignal()

    def __init__(self, value, definition=None, parent=None):
        super().__init__(parent)
        self.original = value
        self.dirty = False
        self.definition = definition
        self.layout = QHBoxLayout(self)
        self.layout.setContentsMargins(0, 0, 0, 0)
        self.types = QComboBox()
        for kind, label in VALUE_TYPES:
            self.types.addItem(label, kind)
        self.layout.addWidget(self.types)
        self.editor = None
        self.kind = _kind(value)
        try:
            if definition:
                self.editor = ConfigField(definition, value)
                self.editor.changed.connect(self._changed)
                self.types.hide()
                self.layout.addWidget(self.editor, 1)
        except BusinessException:
            # 旧值不符合当前定义时保留原值，允许按实际类型修正。
            self.editor = None
        if self.editor is None:
            self.types.setCurrentIndex(self.types.findData(self.kind))
            self._create_editor(value)
            self.types.currentIndexChanged.connect(self._change_type)

    def _changed(self):
        self.dirty = True
        self.changed.emit()

    def _create_editor(self, value):
        if self.kind == "switch":
            field = ConfigDefinition("value", "参数值", "节点参数", "switch", False)
            self.editor = ConfigField(field, str(value).lower() in ("true", "1"))
            self.editor.changed.connect(self._changed)
        elif self.kind == "null":
            self.editor = QLabel("null")
        else:
            text = value if isinstance(value, str) else _json(value)
            if self.kind in ("array", "object") or (self.kind == "text" and "\n" in text):
                self.editor = QPlainTextEdit(text)
                self.editor.setFixedHeight(74)
                self.editor.textChanged.connect(self._changed)
            else:
                self.editor = QLineEdit(text)
                self.editor.textChanged.connect(self._changed)
        self.layout.addWidget(self.editor, 1)

    def _change_type(self):
        try:
            value = self.value()
        except BusinessException:
            value = self.editor.toPlainText() if isinstance(self.editor, QPlainTextEdit) else self.editor.text()
        self.layout.removeWidget(self.editor)
        self.editor.deleteLater()
        self.kind = self.types.currentData()
        if value is None or value == "":
            value = {"text": "", "integer": 0, "decimal": 0.0, "switch": False,
                     "array": [], "object": {}, "null": None}[self.kind]
        self._create_editor(value)
        self._changed()

    def value(self):
        if not self.dirty:
            return self.original
        if isinstance(self.editor, ConfigField):
            return self.editor.value()
        if self.kind == "null":
            return None
        text = self.editor.toPlainText() if isinstance(self.editor, QPlainTextEdit) else self.editor.text()
        if self.kind == "text":
            return text
        try:
            if self.kind in ("array", "object"):
                value = convert(JSON_FIELD, text)
            else:
                value = json.loads(text)
                if self.kind == "decimal" and type(value) in (int, float):
                    value = float(value)
            if _kind(value) != self.kind:
                raise ValueError("选择的类型与参数值不一致")
            _json(value)
            return value
        except (ValueError, KeyError, TypeError, OverflowError) as exc:
            raise BusinessException(f"参数值格式错误：{exc}") from exc


class FixedParameter(QWidget):
    def __init__(self, definition, params):
        super().__init__()
        self.definition = definition
        self.enabled = QCheckBox("已设置")
        self.enabled.setToolTip("编辑值会自动勾选；取消勾选表示未配置。")
        self.enabled.setChecked(definition.key in params)
        self.editor = ParameterValue(params.get(definition.key, definition.default), definition)
        self.editor.changed.connect(self._value_changed)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.editor, 1)
        layout.addWidget(self.enabled)

    def _value_changed(self):
        if self.definition.key == "login_url" and isinstance(self.editor.editor, ConfigField):
            self.enabled.setChecked(self.editor.value() != "")
        else:
            self.enabled.setChecked(True)

    def value(self):
        if not self.enabled.isChecked():
            return False, None
        value = self.editor.value()
        if self.definition.key == "login_url" and self.editor.dirty and value == "":
            return False, None
        return True, value


class NodeParamsEditor(QWidget):
    def __init__(self, node_type, value=None, parent=None):
        super().__init__(parent)
        self.node_type = node_type
        self.fixed = {}
        self.custom = []
        self.setMinimumWidth(540)
        self.stack = QStackedWidget()
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setMinimumHeight(290)
        self.stack.addWidget(self.scroll)
        self.raw = QPlainTextEdit()
        self.raw.setMinimumHeight(290)
        self.stack.addWidget(self.raw)
        self.mode = QPushButton("高级 JSON 编辑")
        self.mode.setAutoDefault(False)
        self.mode.clicked.connect(self.toggle_mode)
        self.error = QLabel()
        self.error.setTextFormat(Qt.PlainText)
        self.error.setWordWrap(True)
        self.error.setStyleSheet("color:#b42318")
        self.error.hide()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.mode, 0, Qt.AlignLeft)
        layout.addWidget(self.stack)
        layout.addWidget(self.error)
        try:
            self._render(config_object(value, "节点参数"))
        except BusinessException as exc:
            self._render({})
            self.raw.setPlainText(str(value))
            self._show_raw(True)
            self._show_error(str(exc))

    def _render(self, params):
        body = QWidget()
        layout = QVBoxLayout(body)
        self.fixed = {}
        self.custom = []
        keys = node_type_parameters(self.node_type)
        if keys:
            group = QGroupBox("固定参数")
            grid = QGridLayout(group)
            for index, key in enumerate(keys):
                definition = REGISTRY.get(key)
                label = QLabel(f"{definition.label}\n{key}")
                label.setToolTip(key)
                row = FixedParameter(definition, params)
                self.fixed[key] = row
                grid.addWidget(label, index, 0)
                grid.addWidget(row, index, 1)
            layout.addWidget(group)
        group = QGroupBox("自定义参数")
        group_layout = QVBoxLayout(group)
        hint = QLabel("填写参数名称，选择数据类型并输入对应的值。")
        hint.setWordWrap(True)
        group_layout.addWidget(hint)
        self.rows = QVBoxLayout()
        group_layout.addLayout(self.rows)
        add = QPushButton("+ 添加参数")
        add.setAutoDefault(False)
        add.clicked.connect(lambda: self._add_row("", ""))
        group_layout.addWidget(add, 0, Qt.AlignLeft)
        for key, value in params.items():
            if key not in self.fixed:
                self._add_row(key, value)
        layout.addWidget(group)
        layout.addStretch()
        self.scroll.setWidget(body)

    def _add_row(self, key, value):
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        name = QLineEdit(key)
        name.setPlaceholderText("参数名称")
        name.setMaximumWidth(135)
        editor = ParameterValue(value, _definition(key))
        delete = QPushButton("删除")
        delete.setAutoDefault(False)
        layout.addWidget(name)
        layout.addWidget(editor, 1)
        layout.addWidget(delete)
        entry = [row, name, editor]
        self.custom.append(entry)
        delete.clicked.connect(partial(self._delete_row, entry))
        name.editingFinished.connect(partial(self._update_custom_definition, entry))
        self.rows.addWidget(row)

    def _update_custom_definition(self, entry):
        row, name, editor = entry
        definition = _definition(name.text())
        if definition == editor.definition:
            return
        try:
            value = editor.value()
        except BusinessException:
            return
        if definition and not editor.dirty and value == "":
            value = definition.default
        replacement = ParameterValue(value, definition)
        row.layout().replaceWidget(editor, replacement)
        editor.deleteLater()
        entry[2] = replacement

    def _delete_row(self, entry):
        self.custom.remove(entry)
        self.rows.removeWidget(entry[0])
        entry[0].deleteLater()

    def _show_error(self, message):
        self.error.setText(message)
        self.error.setVisible(bool(message))

    def _show_raw(self, enabled):
        self.stack.setCurrentIndex(int(enabled))
        self.mode.setText("返回可视化表单" if enabled else "高级 JSON 编辑")

    def toggle_mode(self):
        try:
            params = self.value()
        except BusinessException as exc:
            self._show_error(str(exc))
            return
        if self.stack.currentIndex():
            self._render(params)
            self._show_raw(False)
        else:
            self.raw.setPlainText(_json(params))
            self._show_raw(True)
        self._show_error("")

    def set_node_type(self, node_type):
        if self.node_type == node_type:
            return True
        try:
            params = self.value()
        except BusinessException as exc:
            self._show_error(str(exc))
            return False
        self.node_type = node_type
        self._render(params)
        self._show_error("")
        return True

    def value(self):
        if self.stack.currentIndex():
            return _validated(self.raw.toPlainText())
        result = {}
        for key, row in self.fixed.items():
            present, value = row.value()
            if present:
                result[key] = value
        for _, name, editor in self.custom:
            key = name.text()
            if not key.strip():
                raise BusinessException("自定义参数名称不能为空")
            if key in self.fixed or key in result:
                raise BusinessException(f"参数名称重复：{key}")
            try:
                result[key] = editor.value()
            except BusinessException as exc:
                raise BusinessException(f"{key}：{exc}") from exc
        return _validated(result)
