"""从任务批次预填用户来源和运行参数，保存时统一校验。"""
import json
from pathlib import Path

from PyQt5.QtCore import QSignalBlocker, Qt
from PyQt5.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
    QHeaderView, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QMessageBox, QPlainTextEdit,
    QPushButton, QSpinBox, QStackedWidget, QStyledItemDelegate, QTabWidget, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from src.frame.common.exceptions import BusinessException
from src.frame.config.config_definition import BATCH, GLOBAL, NODE
from src.frame.config.config_registry import is_system_key
from src.frame.dao.async_db_task_scheduler import AsyncTaskScheduler
from src.frame.dao.base_db import config_object
from src.frame.services import snapshot_service, user_import_service
from src.frame.services.execution_service import task_manager
from src.ui.widgets.config_form import ConfigForm
from src.ui.widgets.desktop_style import CANVAS, CONTROLS, TABS, use_theme


class PasswordDelegate(QStyledItemDelegate):
    def displayText(self, value, locale):
        return "••••••" if value else ""

    def createEditor(self, parent, option, index):
        editor = QLineEdit(parent)
        editor.setEchoMode(QLineEdit.PasswordEchoOnEdit)
        return editor


class BatchUsersForm(QWidget):
    def __init__(self, user_mode, user_info):
        super().__init__()
        layout = QVBoxLayout(self)
        self.mode = QComboBox()
        layout.addWidget(self.mode)
        self.sources = QStackedWidget()
        layout.addWidget(self.sources, 1)
        for label, code, page in (
            ("Excel 表格", 1, self._excel_form()),
            ("账号和密码", 2, self._accounts_form()),
            ("无用户（半自动）", 0, QLabel("此模式无需用户名单。")),
        ):
            self.mode.addItem(label, code)
            self.sources.addWidget(page)
        self.mode.currentIndexChanged.connect(self.sources.setCurrentIndex)
        self.mode.setCurrentIndex(self.mode.findData(user_mode))
        if user_mode == 1 and isinstance(user_info, dict):
            self._set_workbook(user_info)
        elif user_mode == 2 and isinstance(user_info, list):
            for user in user_info:
                self._add_account(user.get("username", ""), user.get("password", ""))

    def _excel_form(self):
        page = QWidget()
        layout = QFormLayout(page)
        self.path = QLineEdit()
        self.path.setPlaceholderText("输入 Excel 文件路径或选择文件")
        browse = QPushButton("选择文件…")
        browse.clicked.connect(self._browse)
        row = QHBoxLayout()
        row.addWidget(self.path, 1)
        row.addWidget(browse)
        layout.addRow("Excel 文件", row)
        self.sheet = QComboBox()
        self.sheet.setEditable(True)
        self.sheet.setInsertPolicy(QComboBox.NoInsert)
        self.sheet.activated.connect(self._detect_ranges)
        self.path.editingFinished.connect(self._path_changed)
        layout.addRow("工作表", self.sheet)
        self._workbook_path = ""
        self.cells = {}
        for prefix, label in (("username", "账号范围"), ("password", "密码范围")):
            row = QHBoxLayout()
            for suffix, hint in (("start_cell", "起始单元格"), ("end_cell", "截止单元格")):
                field = QLineEdit()
                field.setPlaceholderText(hint)
                field.setAccessibleName(label + hint)
                self.cells[f"{prefix}_{suffix}"] = field
                row.addWidget(field)
            layout.addRow(label, row)
        detect = QPushButton("识别表格范围")
        detect.clicked.connect(self._detect_ranges)
        layout.addRow(detect)
        return page

    def _set_workbook(self, info):
        self.path.setText(info.get("workbook_addr", ""))
        self._workbook_path = self.path.text().strip()
        sheet = info.get("sheet_name", "")
        with QSignalBlocker(self.sheet):
            self.sheet.clear()
            if self._workbook_path:
                try:
                    self.sheet.addItems(user_import_service.inspect_file(self._workbook_path))
                except BusinessException:
                    # 文件已移动时仍可打开任务，保留原路径和范围供用户替换。
                    pass
            self.sheet.setCurrentText(sheet)
        for key, field in self.cells.items():
            field.setText(info.get(key, ""))

    def _browse(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "选择 Excel 文件", str(Path(self.path.text()).parent), "Excel 文件 (*.xlsx)"
        )
        if path:
            self.path.setText(path)
            self._path_changed()

    def _path_changed(self):
        path = self.path.text().strip()
        if path == self._workbook_path:
            return
        self._workbook_path = path
        self.sheet.clear()
        for field in self.cells.values():
            field.clear()
        if path:
            try:
                self.sheet.addItems(user_import_service.inspect_file(path))
            except BusinessException as exc:
                QMessageBox.warning(self, "读取表格失败", str(exc))
                return
            self._detect_ranges()

    def _detect_ranges(self):
        try:
            info = user_import_service.detect_columns(self.path.text().strip(), self.sheet.currentText())
            for key, field in self.cells.items():
                field.setText(info[key])
        except Exception as exc:
            QMessageBox.warning(self, "无法识别范围", str(exc))

    def _accounts_form(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        self.accounts = QTableWidget(0, 2)
        self.accounts.setHorizontalHeaderLabels(["账号", "密码"])
        self.accounts.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.accounts.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.accounts.setItemDelegateForColumn(1, PasswordDelegate(self.accounts))
        layout.addWidget(self.accounts, 1)
        actions = QHBoxLayout()
        for label, handler in (("添加账号", self._new_account), ("粘贴账号…", self._paste_accounts),
                               ("移除所选", self._remove_accounts)):
            button = QPushButton(label)
            button.clicked.connect(handler)
            actions.addWidget(button)
        actions.addStretch()
        layout.addLayout(actions)
        return page

    def _add_account(self, username, password):
        row = self.accounts.rowCount()
        self.accounts.insertRow(row)
        self.accounts.setItem(row, 0, QTableWidgetItem(str(username)))
        self.accounts.setItem(row, 1, QTableWidgetItem(str(password)))
        return row

    def _new_account(self):
        row = self._add_account("", "")
        self.accounts.editItem(self.accounts.item(row, 0))

    def _paste_accounts(self):
        text, ok = QInputDialog.getMultiLineText(self, "粘贴账号", "每行一组账号和密码，以逗号或 Tab 分隔")
        if not ok:
            return
        users, errors = user_import_service.parse_text(text)
        if errors:
            QMessageBox.warning(self, "账号格式有误", "\n".join(errors[:20]))
            return
        for user in users:
            self._add_account(user["username"], user["password"])

    def _remove_accounts(self):
        for index in reversed(sorted(i.row() for i in self.accounts.selectionModel().selectedRows())):
            self.accounts.removeRow(index)

    def values(self):
        mode = self.mode.currentData()
        if mode == 1:
            path, sheet = self.path.text().strip(), self.sheet.currentText()
            if not path or not sheet or any(not field.text().strip() for field in self.cells.values()):
                raise BusinessException("请填写 Excel 文件、工作表、账号和密码范围")
            return mode, {"workbook_addr": str(Path(path).resolve()), "sheet_name": sheet,
                          **{key: field.text().strip().upper() for key, field in self.cells.items()}}
        if mode == 2:
            return mode, [
                {"username": self.accounts.item(row, 0).text().strip(), "password": self.accounts.item(row, 1).text()}
                for row in range(self.accounts.rowCount())
            ]
        return mode, {}


class BatchParameterForm(QWidget):
    def __init__(self, resolved, initial, keys):
        super().__init__()
        self.initial = initial
        self.baseline = {key: value for key, value in resolved.values.items() if not resolved.registry.get(key)}
        layout = QVBoxLayout(self)
        self.form = ConfigForm(resolved, BATCH, keys=keys)
        layout.addWidget(self.form, 1)
        layout.addWidget(QLabel("自定义参数（JSON）"))
        self.custom = QPlainTextEdit(json.dumps(self.baseline, ensure_ascii=False, indent=2))
        self.custom.setMaximumHeight(110)
        layout.addWidget(self.custom)

    def changes(self):
        custom = config_object(self.custom.toPlainText(), "自定义参数")
        registry = self.form.resolved.registry
        if any(registry.get(key) or is_system_key(key) for key in custom):
            raise BusinessException("自定义参数中不能包含已登记的参数或系统参数")
        edits = {key: value for key, value in self.initial.items() if registry.get(key)}
        edits.update(self.form.changes())
        edits.update({key: value for key, value in custom.items()
                      if key in self.initial or key not in self.baseline or value != self.baseline[key]})
        return edits


class BatchConfigDialog(QDialog):
    def __init__(self, service, draft, *, duplicate, parent=None):
        super().__init__(parent)
        self.service = service
        self.draft = draft
        self.duplicate = duplicate
        self.batch_id = None
        self.saving = False
        self.node_forms = {}
        batch, snapshot = draft.batch, draft.snapshot
        self.setWindowTitle("复制为新任务" if duplicate else "修改任务配置")
        self.resize(900, 690)
        self.setObjectName("batchConfigDialog")
        use_theme(self, CONTROLS + TABS + f"QDialog#batchConfigDialog {{ background: {CANVAS}; }}")
        layout = QVBoxLayout(self)
        details = QFormLayout()
        for label, value in (("来源批次" if duplicate else "批次", batch["batch_no"]),
                             ("任务模板", snapshot["task_tmpl"]["name"])):
            text = QLabel(value)
            text.setTextFormat(Qt.PlainText)
            text.setTextInteractionFlags(Qt.TextSelectableByMouse)
            details.addRow(label, text)
        self.priority = QSpinBox()
        self.priority.setRange(1, 10)
        self.priority.setValue(batch["priority"])
        details.addRow("优先级", self.priority)
        self.remark = QLineEdit(batch["remark"] or "")
        details.addRow("备注", self.remark)
        layout.addLayout(details)
        if draft.legacy:
            layout.addWidget(QLabel("旧批次将使用已保存的全局参数和当前模板配置生成快照。"))

        self.tabs = QTabWidget()
        self.users = BatchUsersForm(batch["user_mode"], batch["user_info"])
        self.tabs.addTab(self.users, "用户来源")
        resolved = snapshot_service.resolve_parameters(snapshot, snapshot["overrides"])
        keys = [field.key for field in resolved.registry.fields(BATCH) if GLOBAL in field.scopes or NODE not in field.scopes]
        self.parameters = BatchParameterForm(resolved, snapshot["overrides"], keys)
        self.tabs.addTab(self.parameters, "运行参数")
        self._add_node_tab(snapshot)
        layout.addWidget(self.tabs, 1)

        self.status = QLabel()
        self.status.setTextFormat(Qt.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        self.buttons.button(QDialogButtonBox.Save).setText("创建并加入待运行" if duplicate else "保存修改")
        self.buttons.button(QDialogButtonBox.Save).setProperty("role", "primary")
        self.buttons.button(QDialogButtonBox.Cancel).setText("取消")
        self.buttons.accepted.connect(self._save)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)

    def _add_node_tab(self, snapshot):
        self.node_tab = QWidget()
        layout = QVBoxLayout(self.node_tab)
        self.node = QComboBox()
        for node in snapshot["task_nodes"]:
            self.node.addItem(f"{node['name']}（{node['node_id']}）", str(node["node_id"]))
        layout.addWidget(self.node)
        self.node_stack = QStackedWidget()
        layout.addWidget(self.node_stack, 1)
        self.node.currentIndexChanged.connect(self._show_node)
        self.tabs.addTab(self.node_tab, "节点参数")
        self.tabs.currentChanged.connect(self._show_node)

    def _show_node(self):
        if self.tabs.currentWidget() is not self.node_tab:
            return
        node_id = self.node.currentData()
        if node_id not in self.node_forms:
            snapshot = self.draft.snapshot
            local = snapshot["node_overrides"].get(node_id, {})
            try:
                resolved = snapshot_service.resolve_parameters(snapshot, self.parameters.changes(), node_id, local)
            except BusinessException as exc:
                self.tabs.setCurrentWidget(self.parameters)
                self.status.setText(str(exc))
                return
            keys = [field.key for field in resolved.registry.fields(BATCH) if NODE in field.scopes]
            self.node_forms[node_id] = BatchParameterForm(resolved, local, keys)
            self.node_stack.addWidget(self.node_forms[node_id])
        self.node_stack.setCurrentWidget(self.node_forms[node_id])

    def _save(self):
        if self.saving:
            return
        invalid_tab = self.users
        try:
            mode, info = self.users.values()
            invalid_tab = self.parameters
            overrides = self.parameters.changes()
            invalid_tab = self.node_tab
            nodes = dict(self.draft.snapshot["node_overrides"])
            for node_id, form in self.node_forms.items():
                values = form.changes()
                if values:
                    nodes[node_id] = values
                else:
                    nodes.pop(node_id, None)
        except BusinessException as exc:
            self.tabs.setCurrentWidget(invalid_tab)
            self.status.setText(str(exc))
            return

        self.saving = True
        self.buttons.setEnabled(False)
        self.tabs.setEnabled(False)
        self.priority.setEnabled(False)
        self.remark.setEnabled(False)
        self.status.setText("正在保存任务…")
        try:
            manager = None if self.duplicate else task_manager()
            AsyncTaskScheduler().submit_task(
                self._save_draft, manager, mode, info, self.priority.value(), self.remark.text(), overrides, nodes,
                finished_callback=self._saved,
            )
        except Exception as exc:
            self._saved(False, str(exc), None)

    def _save_draft(self, manager, mode, info, priority, remark, overrides, nodes):
        params = dict(duplicate=self.duplicate, user_mode=mode, user_info=info, priority=priority, remark=remark,
                      overrides=overrides, node_overrides=nodes)
        if manager is None:
            return self.service.save_draft(self.draft, **params)
        with manager._registry_lock:
            manager.assert_available([self.draft.batch["batch_no"]])
            return self.service.save_draft(self.draft, **params)

    def _saved(self, success, message, batch_id):
        self.saving = False
        self.buttons.setEnabled(True)
        self.tabs.setEnabled(True)
        self.priority.setEnabled(True)
        self.remark.setEnabled(True)
        if success:
            self.batch_id = batch_id
            self.accept()
        else:
            self.status.setText(message)

    def reject(self):
        if not self.saving:
            super().reject()
