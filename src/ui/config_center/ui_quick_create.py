import json
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path

from PyQt5.QtCore import QEvent, QPoint, QSignalBlocker, QSortFilterProxyModel, Qt, QTimer, pyqtSignal
from PyQt5.QtWidgets import (
    QButtonGroup, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QFrame,
    QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListView, QMessageBox,
    QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy, QSpinBox, QStackedWidget,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from src.frame.common import constants
from src.frame.common.activate_manager import ActivationManager
from src.frame.common.exceptions import BusinessException
from src.frame.config.config_definition import BATCH, GLOBAL, NODE, TEMPLATE
from src.frame.config.config_registry import node_type_parameters
from src.frame.dao.db_manager import db
from src.frame.dao.async_db_task_scheduler import AsyncTaskScheduler
from src.frame.services.batch_service import BatchService
from src.frame.services.execution_service import task_manager
from src.frame.services.global_config_service import GlobalConfigService
from src.frame.services import user_import_service as imports
from src.ui.widgets.config_form import ConfigForm
from src.ui.widgets.config_field import Switch
from src.ui.widgets.desktop_style import CANVAS, CONTROLS, TABS, set_tone, use_theme


class TemplateComboBox(QComboBox):
    def __init__(self):
        super().__init__()
        self.setToolTip("展开后输入模板名称筛选")

        # Windows 的 Qt.Popup 不会取得输入法焦点，搜索面板需要可激活的窗口。
        self._popup = QFrame(self, Qt.Tool | Qt.FramelessWindowHint)
        self._popup.setObjectName("quickTemplatePopup")
        self._popup.setFrameShape(QFrame.StyledPanel)
        self._popup.setAutoFillBackground(True)
        layout = QVBoxLayout(self._popup)
        layout.setContentsMargins(6, 6, 6, 6)

        self._search = QLineEdit()
        self._search.setPlaceholderText("输入模板名称筛选")
        self._search.setClearButtonEnabled(True)
        layout.addWidget(self._search)

        self._filtered = QSortFilterProxyModel(self)
        self._filtered.setSourceModel(self.model())
        self._filtered.setFilterCaseSensitivity(Qt.CaseInsensitive)
        self._results = QListView()
        self._results.setModel(self._filtered)
        self._results.setEditTriggers(QListView.NoEditTriggers)
        self._results.setFocusPolicy(Qt.NoFocus)
        layout.addWidget(self._results, 1)
        self._no_results = QLabel("没有匹配的模板")
        self._no_results.setAlignment(Qt.AlignCenter)
        layout.addWidget(self._no_results, 1)

        self._search.textChanged.connect(self._filter)
        self._search.returnPressed.connect(lambda: self._select(self._results.currentIndex()))
        self._results.clicked.connect(self._select)
        self._popup.installEventFilter(self)
        self._search.installEventFilter(self)

    def showPopup(self):
        self._search.clear()
        self._filter("")
        selected = self._filtered.mapFromSource(self.model().index(self.currentIndex(), 0))
        if selected.isValid():
            self._results.setCurrentIndex(selected)

        bounds = self.screen().availableGeometry()
        origin = self.mapToGlobal(QPoint(0, 0))
        width = min(self.width(), bounds.width())
        below = bounds.bottom() + 1 - origin.y() - self.height()
        above = origin.y() - bounds.top()
        open_above = below < 260 and above > below
        height = min(260, above if open_above else below)
        x = min(max(origin.x(), bounds.left()), bounds.right() + 1 - width)
        y = origin.y() - height if open_above else origin.y() + self.height()
        self._popup.setGeometry(x, y, width, height)
        self._popup.show()
        self._popup.activateWindow()
        self._results.scrollTo(self._results.currentIndex())
        self._search.setFocus(Qt.PopupFocusReason)

    def hidePopup(self):
        self._popup.hide()
        super().hidePopup()

    def eventFilter(self, watched, event):
        if watched is self._popup and event.type() == QEvent.WindowDeactivate:
            self.hidePopup()
        if watched is self._search and event.type() == QEvent.KeyPress:
            if event.key() == Qt.Key_Escape:
                self._dismiss_popup()
                return True
            if event.key() in (Qt.Key_Down, Qt.Key_Up):
                step = 1 if event.key() == Qt.Key_Down else -1
                row = self._results.currentIndex().row() + step
                index = self._filtered.index(row, 0)
                if index.isValid():
                    self._results.setCurrentIndex(index)
                    self._results.scrollTo(index)
                return True
        return super().eventFilter(watched, event)

    def _dismiss_popup(self):
        self.hidePopup()
        self.window().activateWindow()
        self.setFocus(Qt.PopupFocusReason)

    def _filter(self, text):
        self._filtered.setFilterFixedString(text.strip())
        has_results = self._filtered.rowCount() > 0
        self._results.setVisible(has_results)
        self._no_results.setVisible(not has_results)
        self._results.setCurrentIndex(self._filtered.index(0, 0))

    def _select(self, index):
        if index.isValid():
            self.setCurrentIndex(self._filtered.mapToSource(index).row())
            self._dismiss_popup()


class ExcelPath(QLineEdit):
    file_dropped = pyqtSignal(str)
    def __init__(self):
        super().__init__()
        self.setAcceptDrops(True)
        self.setPlaceholderText("拖入 Excel 或点击浏览")

    def dragEnterEvent(self, event):
        if self._workbook_path(event):
            event.acceptProposedAction()

    def dropEvent(self, event):
        path = self._workbook_path(event)
        if path:
            event.acceptProposedAction()
            self.file_dropped.emit(path)

    @staticmethod
    def _workbook_path(event):
        urls = event.mimeData().urls()
        if len(urls) == 1 and urls[0].isLocalFile():
            path = urls[0].toLocalFile()
            if path.lower().endswith(".xlsx"):
                return path


@dataclass
class UserReview:
    info: dict | list
    count: int
    sample: list
    errors: list
    sheets: tuple = ()
    used_default_columns: bool = False


class SourceStack(QStackedWidget):
    def sizeHint(self):
        return self.currentWidget().sizeHint() if self.currentWidget() else super().sizeHint()

    def minimumSizeHint(self):
        return self.currentWidget().minimumSizeHint() if self.currentWidget() else super().minimumSizeHint()


class QuickCreatePage(QWidget):
    batch_open_requested = pyqtSignal(int)

    def __init__(self):
        super().__init__()
        self.service = BatchService()
        self.scheduler = AsyncTaskScheduler()
        self.config = GlobalConfigService()
        self.activation = ActivationManager()
        self.template_id = None
        self.templates_loaded = False
        self.overrides = {}
        self.node_overrides = {}
        self.submitting = False
        self.last_batch_id = None
        self.resolved = None
        self.review = None
        self.review_revision = 0
        self.review_running = False
        self.loaded_path = None
        self.mapping_detected = False
        self.used_default_columns = False

        self.setObjectName("quickCreate")
        use_theme(self, CONTROLS + TABS + f"""
            QWidget#quickCreate, QWidget#quickContent, QDialog {{ background: {CANVAS}; }}
            QLineEdit[dropTarget="true"] {{ border-style: dashed; }}
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(12)
        title = QLabel("创建任务批次")
        title.setProperty("pageTitle", True)
        layout.addWidget(title)

        self.scroll = QScrollArea()
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        layout.addWidget(self.scroll, 1)
        content = QWidget()
        content.setObjectName("quickContent")
        self.scroll.setWidget(content)
        self.content_grid = QGridLayout(content)
        self.content_grid.setContentsMargins(0, 0, 2, 0)
        self.content_grid.setSpacing(12)
        self.content_grid.setAlignment(Qt.AlignTop)

        self.form = QWidget()
        form = QVBoxLayout(self.form)
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(12)
        form.addWidget(self._template_card())
        form.addWidget(self._source_card())
        form.addWidget(self._settings_card())
        self.content_grid.addWidget(self.form, 0, 0, Qt.AlignTop)
        self.task_summary, summary = self._card("创建摘要")
        self.summary_values = {}
        fields = QFormLayout()
        fields.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        for key, label in (("template", "任务模板"), ("users", "用户来源"),
                           ("options", "运行设置"), ("priority", "优先级"), ("scope", "保存范围")):
            value = QLabel("—")
            value.setTextFormat(Qt.PlainText)
            value.setWordWrap(True)
            value.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            self.summary_values[key] = value
            fields.addRow(label, value)
        summary.addLayout(fields)
        self.content_grid.addWidget(self.task_summary, 1, 0)
        self.content_grid.setColumnStretch(0, 1)
        self.wide_layout = False
        self._add_footer(layout)

        self.review_timer = QTimer(self)
        self.review_timer.setSingleShot(True)
        self.review_timer.setInterval(220)
        self.review_timer.timeout.connect(self._review_inputs)
        self.refresh_templates()
        self._source_changed()

    @staticmethod
    def _card(title=None):
        card = QFrame()
        card.setProperty("card", True)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(8)
        if title:
            label = QLabel(title)
            label.setProperty("heading", True)
            layout.addWidget(label)
        return card, layout

    def _template_card(self):
        card, layout = self._card("任务模板")
        row = QHBoxLayout()
        self.templates = TemplateComboBox()
        self.templates.setAccessibleName("选择任务模板")
        self.templates.setPlaceholderText("选择或搜索模板")
        self.templates.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.templates.setMinimumContentsLength(8)
        self.templates.currentIndexChanged.connect(self.template_changed)
        self.star = QPushButton("☆ 收藏")
        self.star.clicked.connect(self.toggle_favorite)
        refresh = QPushButton("刷新")
        refresh.setAccessibleName("刷新任务模板")
        refresh.clicked.connect(self.refresh_templates)
        row.addWidget(self.templates, 1)
        row.addWidget(self.star)
        row.addWidget(refresh)
        layout.addLayout(row)
        return card

    def _source_card(self):
        card, layout = self._card("用户来源")
        row = QHBoxLayout()
        self.mode = QComboBox(self)
        self.mode.hide()
        self.source_buttons = QButtonGroup(self)
        for name, code in (("Excel 导入", 1), ("文本导入", 2), ("无用户（半自动）", 0)):
            self.mode.addItem(name, code)
            button = QPushButton(name)
            button.setProperty("mode", True)
            button.setCheckable(True)
            self.source_buttons.addButton(button, code)
            row.addWidget(button)
        row.addStretch(1)
        self.source_buttons.idClicked.connect(lambda code: self.mode.setCurrentIndex(self.mode.findData(code)))
        layout.addLayout(row)
        self.stack = SourceStack()
        self.stack.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
        self.stack.addWidget(self.excel_page())
        self.text = QPlainTextEdit()
        self.text.setAccessibleName("文本用户名单")
        self.text.setPlaceholderText("每行一组账号和密码，以逗号或 Tab 分隔")
        self.text.setFixedHeight(110)
        self.text.textChanged.connect(self._invalidate_review)
        self.stack.addWidget(self.text)
        self.stack.addWidget(QLabel("半自动模式无需导入用户名单。"))
        layout.addWidget(self.stack)

        self.review_panel = QWidget()
        review = QVBoxLayout(self.review_panel)
        review.setContentsMargins(0, 0, 0, 0)
        review.setSpacing(8)
        status = QHBoxLayout()
        self.summary = QLabel()
        self.summary.setTextFormat(Qt.PlainText)
        self.summary.setWordWrap(True)
        status.addWidget(self.summary, 1)
        self.preview = QPushButton("查看名单")
        self.preview.setCheckable(True)
        self.preview.toggled.connect(self._toggle_preview)
        status.addWidget(self.preview)
        review.addLayout(status)
        self.review_details = QWidget()
        details = QVBoxLayout(self.review_details)
        details.setContentsMargins(0, 0, 0, 0)
        self.error_details = QPlainTextEdit()
        self.error_details.setAccessibleName("用户名单校验问题")
        self.error_details.setReadOnly(True)
        self.error_details.setFixedHeight(100)
        details.addWidget(self.error_details)
        self.user_preview = QTableWidget(0, 2)
        self.user_preview.setAccessibleName("脱敏用户名单预览")
        self.user_preview.setHorizontalHeaderLabels(["序号", "脱敏账号"])
        header = self.user_preview.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.Stretch)
        self.user_preview.setEditTriggers(QTableWidget.NoEditTriggers)
        self.user_preview.verticalHeader().hide()
        self.user_preview.setAlternatingRowColors(True)
        self.user_preview.setFixedHeight(168)
        details.addWidget(self.user_preview)
        self.preview_note = QLabel()
        self.preview_note.setProperty("muted", True)
        details.addWidget(self.preview_note)
        self.review_details.hide()
        review.addWidget(self.review_details)
        layout.addWidget(self.review_panel)
        self.mode.currentIndexChanged.connect(self._source_changed)
        return card

    def _settings_card(self):
        card, layout = self._card("运行设置")
        row = QHBoxLayout()
        self.param_summary = QLabel("选择模板后查看运行设置")
        self.param_summary.setTextFormat(Qt.PlainText)
        self.param_summary.setWordWrap(True)
        row.addWidget(self.param_summary, 1)
        self.show_settings = QPushButton("展开设置")
        self.show_settings.setCheckable(True)
        self.show_settings.toggled.connect(self._toggle_settings)
        row.addWidget(self.show_settings)
        layout.addLayout(row)

        self.settings = QWidget()
        settings = QGridLayout(self.settings)
        settings.setContentsMargins(0, 4, 0, 0)
        self.common_fields = {}
        interval = QSpinBox()
        interval.setRange(0, 2147483647)
        interval.setSuffix(" 秒")
        interval.setAccessibleName("登录间隔")
        self.common_fields["default_login_interval"] = interval
        settings.addWidget(QLabel("登录间隔"), 0, 0)
        settings.addWidget(interval, 0, 1)
        interval.valueChanged.connect(lambda value: self.set_common("default_login_interval", value))
        for index, (key, name) in enumerate((
            ("headless_mode", "无头模式"), ("incognito_mode", "无痕模式"),
            ("is_quit_browser_when_finished", "结束后关闭"),
        )):
            editor = Switch()
            editor.setAccessibleName(name)
            self.common_fields[key] = editor
            line, column = divmod(index + 1, 2)
            settings.addWidget(QLabel(name), line, column * 2)
            settings.addWidget(editor, line, column * 2 + 1)
            editor.toggled.connect(lambda value, field=key: self.set_common(field, value))

        self.priority = QSpinBox()
        self.priority.setRange(1, 10)
        self.priority.setValue(5)
        self.priority.setAccessibleName("批次优先级")
        self.priority.valueChanged.connect(self._settings_changed)
        settings.addWidget(QLabel("优先级"), 2, 0)
        settings.addWidget(self.priority, 2, 1)
        self.scope = QComboBox()
        for name, code in (("仅本次生效", BATCH), ("保存到模板", TEMPLATE), ("更新全局默认", GLOBAL)):
            self.scope.addItem(name, code)
        self.scope.setAccessibleName("保存范围")
        self.scope.currentIndexChanged.connect(self._settings_changed)
        settings.addWidget(QLabel("保存范围"), 2, 2)
        settings.addWidget(self.scope, 2, 3)
        actions = QHBoxLayout()
        self.setting_actions = []
        for name, handler in (("运行参数…", self.edit_parameters), ("节点参数…", self.edit_node_parameters),
                              ("恢复模板默认", self.restore_defaults)):
            button = QPushButton(name)
            button.clicked.connect(handler)
            actions.addWidget(button)
            self.setting_actions.append(button)
        actions.addStretch(1)
        settings.addLayout(actions, 3, 0, 1, 4)
        self.settings.hide()
        layout.addWidget(self.settings)
        return card

    def _add_footer(self, layout):
        footer, content = self._card()
        row = QHBoxLayout()
        self.submit_status = QLabel()
        self.submit_status.setTextFormat(Qt.PlainText)
        self.submit_status.setWordWrap(True)
        self.submit_status.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        row.addWidget(self.submit_status, 1)
        self.queue = QPushButton("加入待运行")
        self.queue.clicked.connect(lambda: self.submit(False))
        row.addWidget(self.queue)
        self.run = QPushButton("创建并运行")
        self.run.setProperty("role", "primary")
        self.run.clicked.connect(lambda: self.submit(True))
        row.addWidget(self.run)
        content.addLayout(row)
        self.open_batch = QPushButton("查看批次")
        self.open_batch.setProperty("role", "primary")
        self.open_batch.setToolTip("在运行中心定位此次创建的批次")
        self.open_batch.clicked.connect(self._open_last_batch)
        row.addWidget(self.open_batch)
        self.continue_button = QPushButton("继续创建")
        self.continue_button.clicked.connect(self._continue_creation)
        row.addWidget(self.continue_button)
        self.open_batch.hide()
        self.continue_button.hide()
        layout.addWidget(footer)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        wide = event.size().width() >= 860
        if wide == self.wide_layout:
            return
        self.wide_layout = wide
        self.content_grid.removeWidget(self.task_summary)
        self.task_summary.setMaximumWidth(285 if wide else 16777215)
        self.content_grid.addWidget(self.task_summary, 0 if wide else 1, int(wide), Qt.AlignTop)
        self.content_grid.setColumnMinimumWidth(1, 255 if wide else 0)
        self.content_grid.setColumnStretch(0, 1)

    def _toggle_settings(self, expanded):
        self.settings.setVisible(expanded)
        self.show_settings.setText("收起设置" if expanded else "展开设置")

    def _toggle_preview(self, expanded):
        self.review_details.setVisible(expanded)
        self.preview.setText("收起详情" if expanded else
                             "查看问题" if self.review and self.review.errors else "查看名单")

    def excel_page(self):
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        path_row = QHBoxLayout()
        self.path = ExcelPath()
        self.path.setAccessibleName("Excel 文件路径")
        self.path.setProperty("dropTarget", True)
        self.path.setPlaceholderText("拖入 .xlsx，或点击选择文件")
        self.path.textChanged.connect(self._file_changed)
        self.path.editingFinished.connect(self._flush_review)
        self.path.file_dropped.connect(self._select_file)
        browse = QPushButton("选择文件…")
        browse.clicked.connect(self.browse)
        path_row.addWidget(self.path, 1)
        path_row.addWidget(browse)
        layout.addLayout(path_row)
        mapping = QHBoxLayout()
        self.file_info = QLabel()
        self.file_info.setTextFormat(Qt.PlainText)
        self.file_info.setProperty("muted", True)
        self.file_info.setWordWrap(True)
        mapping.addWidget(self.file_info, 1)
        self.show_range = QPushButton("调整范围")
        self.show_range.setCheckable(True)
        self.show_range.toggled.connect(self._toggle_range)
        self.show_range.hide()
        mapping.addWidget(self.show_range)
        layout.addLayout(mapping)
        self.range_panel = QWidget()
        ranges = QFormLayout(self.range_panel)
        ranges.setContentsMargins(0, 0, 0, 0)
        self.sheet = QComboBox()
        self.sheet.setAccessibleName("Excel 工作表")
        self.sheet.currentTextChanged.connect(self._sheet_changed)
        ranges.addRow("工作表", self.sheet)
        self.cells = {}
        for prefix, label in (("username", "账号范围"), ("password", "密码范围")):
            row = QHBoxLayout()
            for suffix, hint in (("start_cell", "起始"), ("end_cell", "截止")):
                editor = QLineEdit()
                editor.setAccessibleName(f"{label}{hint}")
                editor.setPlaceholderText(hint)
                editor.textChanged.connect(self._range_changed)
                self.cells[f"{prefix}_{suffix}"] = editor
                row.addWidget(editor)
                if suffix == "start_cell":
                    row.addWidget(QLabel("至"))
            ranges.addRow(label, row)
        self.range_panel.hide()
        layout.addWidget(self.range_panel)
        return widget

    def _toggle_range(self, expanded):
        self.range_panel.setVisible(expanded)
        self.show_range.setText("收起范围" if expanded else "调整范围")
        self.stack.updateGeometry()

    def browse(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "选择 Excel", str(Path(self.path.text()).parent), "Excel (*.xlsx)"
        )
        if path:
            self._select_file(path)

    def _select_file(self, path):
        if path == self.path.text():
            self._file_changed()
        else:
            self.path.setText(path)
        self._flush_review()

    def refresh_templates(self):
        previous = self.template_id
        with db.get_db_connection() as conn:
            conn.execute("BEGIN")
            rows = [dict(r) for r in conn.execute("SELECT id,name FROM tb_task_tmpl WHERE status=1")]
            prefs = dict(conn.execute("SELECT key,value FROM tb_user_preference"))
        rows.sort(key=lambda r:r["name"])
        rows.sort(key=lambda r:prefs.get(f"recent:{r['id']}",""),reverse=True)
        rows.sort(key=lambda r:prefs.get(f"favorite:{r['id']}")!="1")
        with QSignalBlocker(self.templates):
            self.templates.clear()
            for row in rows:
                favorite = prefs.get(f"favorite:{row['id']}") == "1"
                self.templates.addItem(("★ " if favorite else "") + row["name"], row["id"])
            index = self.templates.findData(previous) if previous is not None else -1
            if not self.templates_loaded and rows:
                index = 0
            self.templates.setCurrentIndex(index)
        self.templates_loaded = True
        self.template_changed()
        if previous is not None and self.template_id is None:
            self._show_status("原任务模板已停用或移除，请重新选择。", "warning")

    def toggle_favorite(self):
        template_id = self.templates.currentData()
        if template_id is None:
            return
        with db.get_db_connection(write=True) as conn:
            key = f"favorite:{template_id}"
            row = conn.execute("SELECT value FROM tb_user_preference WHERE key=?", (key,)).fetchone()
            value = "0" if row and row[0]=="1" else "1"
            conn.execute("INSERT INTO tb_user_preference VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",(key,value))
        self.refresh_templates()

    def template_changed(self):
        current = self.templates.currentData()
        previous = self.template_id
        if previous != current:
            if previous is not None and current is not None and (self.overrides or self.node_overrides):
                answer = QMessageBox.question(
                    self, "切换任务模板",
                    "切换模板会清除本次调整的运行参数和节点参数，已导入的用户名单会保留。继续切换？",
                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
                )
                if answer != QMessageBox.Yes:
                    with QSignalBlocker(self.templates):
                        self.templates.setCurrentIndex(self.templates.findData(previous))
                    return
            self.overrides.clear()
            self.node_overrides.clear()
            with QSignalBlocker(self.scope):
                self.scope.setCurrentIndex(0)
        self.template_id = current
        favorite = self.templates.currentText().startswith("★ ")
        self.star.setText("★ 已收藏" if favorite else "☆ 收藏")
        self.star.setAccessibleName("取消收藏模板" if favorite else "收藏模板")
        self.star.setEnabled(current is not None)
        self.update_summary()
        if previous != current:
            self._draft_changed()

    def restore_defaults(self):
        if not (self.overrides or self.node_overrides):
            return
        self.overrides.clear()
        self.node_overrides.clear()
        self.update_summary()
        self._draft_changed()

    def set_common(self, key, value):
        if self.template_id is None:
            return
        self.overrides[key] = value
        self.update_summary()
        self._draft_changed()

    def update_summary(self):
        self.resolved = None
        has_template = self.template_id is not None
        for editor in (*self.common_fields.values(), *self.setting_actions):
            editor.setEnabled(has_template)
        if self.template_id is None:
            self._text_status(self.param_summary, "选择模板后查看运行设置", "")
        else:
            try:
                self.resolved = self.config.preview(self.template_id, overrides=self.overrides)
                values = self.resolved.values
                for key, editor in self.common_fields.items():
                    with QSignalBlocker(editor):
                        if key == "default_login_interval":
                            editor.setValue(values[key])
                        else:
                            editor.setChecked(values[key])
                        editor.setToolTip("来源：" + self.resolved.source_name(key))
                changes = len(self.overrides) + sum(map(len, self.node_overrides.values()))
                self._text_status(self.param_summary, f"已调整 {changes} 项" if changes else "使用模板默认设置", "")
            except Exception as exc:
                self._text_status(self.param_summary, f"无法读取运行设置：{exc}", "error")
        self._render_summary()

    def _render_summary(self):
        labels = self.summary_values
        labels["template"].setText(self.templates.currentText().removeprefix("★ ") or "待选择")
        mode = self.mode.currentData()
        if mode == 0:
            users = "无用户（半自动）"
        elif self.review is not None:
            users = f"{self.mode.currentText()} · {self.review.count} 人"
            if self.review.errors:
                users += f" · {len(self.review.errors)} 项待修正"
        else:
            users = f"{self.mode.currentText()} · 待校验"
        labels["users"].setText(users)
        labels["priority"].setText(str(self.priority.value()))
        labels["scope"].setText(self.scope.currentText())
        if self.resolved is None:
            labels["options"].setText("—")
        else:
            values = self.resolved.values
            headless = "开" if values["headless_mode"] else "关"
            incognito = "开" if values["incognito_mode"] else "关"
            close_at_end = "开" if values["is_quit_browser_when_finished"] else "关"
            labels["options"].setText(
                f"登录间隔 {values['default_login_interval']} 秒\n"
                f"无头 {headless} · 无痕 {incognito}\n"
                f"结束后关闭 · {close_at_end}"
            )

    def _settings_changed(self):
        self._render_summary()
        self._draft_changed()

    def _edit(self, resolved, keys, initial):
        dialog = QDialog(self)
        dialog.setWindowTitle("运行参数")
        dialog.resize(840,620)
        layout = QVBoxLayout(dialog)
        form = ConfigForm(resolved,BATCH,keys=keys)
        layout.addWidget(form)
        custom = QPlainTextEdit()
        custom.setMaximumHeight(105)
        custom.setPlaceholderText("自定义参数 JSON 对象")
        custom_baseline = {k:v for k,v in resolved.values.items() if not resolved.registry.get(k)}
        custom.setPlainText(json.dumps(custom_baseline,ensure_ascii=False,indent=2))
        layout.addWidget(QLabel("自定义参数覆盖"))
        layout.addWidget(custom)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("应用")
        buttons.button(QDialogButtonBox.Ok).setProperty("role", "primary")
        buttons.button(QDialogButtonBox.Cancel).setText("取消")
        result = {}
        def validate_form():
            from src.frame.dao.base_db import config_object
            try:
                extra = config_object(custom.toPlainText(),"自定义参数")
                if any(resolved.registry.get(k) for k in extra):
                    raise BusinessException("已登记参数请使用上方表单")
                changes = form.changes()
                custom_changes = {k:v for k,v in extra.items() if k not in custom_baseline or v != custom_baseline[k] or k in initial}
                result.update({k:v for k,v in initial.items() if resolved.registry.get(k)})
                result.update(changes)
                result.update(custom_changes)
            except BusinessException as exc:
                QMessageBox.warning(dialog,"参数校验失败",str(exc))
                return
            dialog.accept()
        buttons.accepted.connect(validate_form)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if dialog.exec_()!=QDialog.Accepted:
            return None
        return result

    def edit_parameters(self):
        if self.template_id is None:
            return
        try:
            resolved = self.config.preview(self.template_id,overrides=self.overrides)
            keys = [f.key for f in resolved.registry.fields(BATCH) if GLOBAL in f.scopes or NODE not in f.scopes]
            changes = self._edit(resolved,keys,self.overrides)
            if changes is not None:
                self.overrides = changes
                self.update_summary()
                self._draft_changed()
        except Exception as exc:
            QMessageBox.warning(self,"配置有误",str(exc))

    def edit_node_parameters(self):
        if self.template_id is None:
            return
        from PyQt5.QtWidgets import QInputDialog
        rows = db.node_dao.get_by_task_tmpl_id(self.template_id,raw=True)
        names = [f"{r['node_id']}  {r['name']}" for r in rows]
        if not names:
            return
        selected,ok = QInputDialog.getItem(self,"选择节点","节点",names,0,False)
        if not ok:
            return
        node_id = rows[names.index(selected)]["node_id"]
        try:
            initial = self.node_overrides.get(str(node_id),{})
            resolved = self.config.preview(self.template_id,node_id,{**self.overrides,**initial})
            node_type = rows[names.index(selected)]["type"]
            applicable = set(node_type_parameters(node_type))
            applicable.update(("is_support_hot_reload","is_support_relogin","relogin_node_id"))
            keys = [f.key for f in resolved.registry.fields(BATCH) if NODE in f.scopes and
                    (f.key in initial or f.key in json.loads(rows[names.index(selected)]["bind_node_params"] or "{}")
                     or f.key in json.loads(rows[names.index(selected)]["native_node_params"] or "{}") or f.key in applicable)]
            changes = self._edit(resolved,keys,initial)
            if changes is not None:
                if changes:
                    self.node_overrides[str(node_id)] = changes
                else:
                    self.node_overrides.pop(str(node_id), None)
                self.update_summary()
                self._draft_changed()
        except Exception as exc:
            QMessageBox.warning(self,"配置有误",str(exc))


    def _source_changed(self):
        self.source_buttons.button(self.mode.currentData()).setChecked(True)
        self.stack.setCurrentIndex(self.mode.currentIndex())
        self.stack.updateGeometry()
        self.review_panel.setVisible(self.mode.currentData() != 0)
        self._invalidate_review()

    def _file_changed(self):
        self.loaded_path = None
        self.mapping_detected = False
        self.used_default_columns = False
        with QSignalBlocker(self.sheet):
            self.sheet.clear()
        self._set_cells({})
        self.file_info.clear()
        self.show_range.setChecked(False)
        self.show_range.hide()
        self._invalidate_review()

    def _sheet_changed(self):
        self.mapping_detected = False
        self.used_default_columns = False
        self._set_cells({})
        self._invalidate_review()

    def _range_changed(self):
        self.mapping_detected = True
        self.used_default_columns = False
        self._invalidate_review()

    def _set_cells(self, values):
        for key, editor in self.cells.items():
            with QSignalBlocker(editor):
                editor.setText(values.get(key, ""))

    def _has_source(self):
        if self.mode.currentData() == 1:
            return bool(self.path.text().strip())
        return self.mode.currentData() == 2 and bool(self.text.toPlainText().strip())

    def _invalidate_review(self):
        self.review_revision += 1
        self.review = None
        self.review_timer.stop()
        self.preview.setChecked(False)
        self.preview.hide()
        self.user_preview.setRowCount(0)
        self.error_details.clear()
        if self.mode.currentData() == 1:
            self.file_info.clear()
        pending = self._has_source()
        if pending:
            self.review_timer.start()
        self._text_status(self.summary, "正在检查用户名单…" if pending else self._review_prompt(), "")
        self._render_summary()
        self._draft_changed()

    def _flush_review(self):
        if self.review_timer.isActive():
            self.review_timer.stop()
            self._review_inputs()

    def _review_prompt(self):
        if self.mode.currentData() == 1:
            return "选择 Excel 后自动检查工作表和用户名单。"
        if self.mode.currentData() == 2:
            return "粘贴后自动检查名单。"
        return ""

    def _review_inputs(self):
        if self.review_running or not self._has_source():
            return
        self.review_running = True
        revision = self.review_revision
        mode = self.mode.currentData()
        if mode == 1:
            path = self.path.text().strip()
            sheet = self.sheet.currentText() if self.loaded_path == path else ""
            cells = {key: editor.text().strip().upper() for key, editor in self.cells.items()}
            # A blank mapping after a sheet change requests auto-detection.
            column_values = cells if sheet and self.mapping_detected else None
            args = (mode, path, sheet, column_values, self.used_default_columns)
        else:
            args = (mode, self.text.toPlainText())

        def finish(ok, message, result):
            self.review_running = False
            if revision != self.review_revision:
                if not self.review_timer.isActive():
                    self._review_inputs()
                return
            if not ok:
                result = UserReview({}, 0, [], [message])
            if mode == 1 and result.info:
                self._apply_file_review(path, result)
            self._render_review(result)
            self._render_summary()
            self._update_actions()

        self.scheduler.submit_task(self._read_users, *args, finished_callback=finish)

    @staticmethod
    def _read_users(mode, source, sheet="", cells=None, used_default_columns=False):
        sheets = ()
        if mode == 2:
            info, errors = imports.parse_text(source)
            users = info
        else:
            if not sheet:
                sheets = tuple(imports.inspect_file(source))
                if not sheets:
                    raise BusinessException("没有可用的工作表，请检查文件。")
                sheet = sheets[0]
            if cells is None:
                info = imports.detect_columns(source, sheet, report_header=True)
                used_default_columns = info.pop("used_default_columns")
            else:
                info = {"workbook_addr": str(Path(source).resolve()), "sheet_name": sheet, **cells}
            try:
                users, errors = imports.review_excel(info)
            except Exception as exc:
                users, errors = [], [f"无法校验所选范围：{exc}。请核对工作表和单元格范围。"]
        sample = [user["username"][:2] + "***" if len(user["username"]) > 2 else "***" for user in users[:100]]
        return UserReview(info, len(users), sample, errors, sheets, used_default_columns)

    def _apply_file_review(self, path, review):
        if review.sheets:
            with QSignalBlocker(self.sheet):
                self.sheet.clear()
                self.sheet.addItems(review.sheets)
                self.sheet.setCurrentText(review.info["sheet_name"])
        self.loaded_path = path
        self.mapping_detected = True
        self.used_default_columns = review.used_default_columns
        self._set_cells(review.info)
        self.show_range.show()
        start = review.info["username_start_cell"]
        end = review.info["username_end_cell"]
        password_start = review.info["password_start_cell"]
        password_end = review.info["password_end_cell"]
        details = f"工作表 {review.info['sheet_name']} · 账号 {start}–{end} · 密码 {password_start}–{password_end}"
        if self.used_default_columns:
            details += "\n未识别到表头，当前使用 A、B 列，请核对。"
        self.file_info.setText(details)
        if review.errors and not review.count:
            self.show_range.setChecked(True)

    def _render_review(self, review):
        self.review = review
        problems = len(review.errors)
        if problems:
            self._text_status(self.summary, f"有效用户 {review.count} 人，{problems} 项待修正。", "error")
        else:
            self._text_status(self.summary, f"{review.count} 人已通过校验", "success")

        self.preview.setVisible(bool(review.sample or problems))
        messages = review.errors[:200]
        if problems > len(messages):
            messages = [*messages, f"仅显示前 {len(messages)} 项问题，共 {problems} 项。"]
        self.error_details.setPlainText("\n".join(messages))
        self.error_details.setVisible(bool(problems))
        self.user_preview.setRowCount(len(review.sample))
        for row, account in enumerate(review.sample):
            self.user_preview.setItem(row, 0, QTableWidgetItem(str(row + 1)))
            self.user_preview.setItem(row, 1, QTableWidgetItem(account))
        self.user_preview.setVisible(bool(review.sample))
        self.preview_note.setText(f"预览前 {len(review.sample)} 人，共 {review.count} 人。")
        self.preview_note.setVisible(review.count > len(review.sample))
        self.preview.setChecked(bool(problems))
        self._toggle_preview(bool(problems))
        if not self.submitting and self.last_batch_id is None:
            self._show_review_status()

    @staticmethod
    def _text_status(label, message, tone):
        label.setText(message)
        set_tone(label, tone)

    def _show_status(self, message, tone=""):
        self._text_status(self.submit_status, message, tone)

    def _show_review_status(self):
        if self.template_id is None:
            self._show_status("请选择任务模板。")
        elif self.resolved is None:
            self._show_status("无法读取运行设置，请确认模板配置后重试。", "error")
        elif self.mode.currentData() == 0:
            self._show_status("可以创建批次。")
        elif self.review is None:
            self._show_status("正在检查用户名单…" if self._has_source() else "请先提供用户名单。")
        elif self.review.errors:
            self._show_status("请修正名单中的问题后提交。", "error")
        elif self.used_default_columns and self.mode.currentData() == 1:
            self._show_status(f"{self.review.count} 人通过校验，提交前请核对默认列。", "warning")
        else:
            self._show_status(f"校验通过 · {self.review.count} 人", "success")

    def _draft_changed(self):
        if not self.submitting:
            self.last_batch_id = None
            self._show_review_status()
        self._update_actions()

    def _continue_creation(self):
        self._draft_changed()
        self.templates.setFocus(Qt.OtherFocusReason)

    def _update_actions(self):
        ready = self.mode.currentData() == 0 or (self.review is not None and not self.review.errors)
        has_result = self.last_batch_id is not None
        enabled = (ready and self.template_id is not None and self.resolved is not None
                   and not self.submitting and not has_result)
        self.queue.setVisible(not has_result)
        self.run.setVisible(not has_result)
        self.queue.setEnabled(enabled)
        self.run.setEnabled(enabled)
        self.open_batch.setVisible(has_result)
        self.continue_button.setVisible(has_result)

    def _confirm_save_scope(self, scope):
        if scope == BATCH or not (self.overrides or self.node_overrides):
            return True
        if scope == GLOBAL and self.node_overrides:
            raise BusinessException("节点参数可保存到模板或仅本次生效，请调整保存范围。")
        baseline = self.config.preview(self.template_id if scope == TEMPLATE else None)
        target = self.templates.currentText().removeprefix("★ ") if scope == TEMPLATE else "全局默认"
        rows = []
        for key, value in self.overrides.items():
            field = baseline.registry.get(key)
            label = field.label if field else key
            if field and scope not in field.scopes:
                raise BusinessException(f"「{label}」无法保存到当前范围，请调整保存范围。")
            if not field and scope == GLOBAL and not isinstance(value, str):
                raise BusinessException(f"「{label}」保存至全局时需要文本值，请调整保存范围。")
            rows.append((label, baseline.values.get(key), value))
        for node_id, changes in self.node_overrides.items():
            node = self.config.preview(self.template_id, int(node_id))
            for key, value in changes.items():
                field = node.registry.get(key)
                rows.append((f"节点 {node_id} · {field.label if field else key}", node.values.get(key), value))

        dialog = QDialog(self)
        dialog.setWindowTitle("确认保存默认设置")
        dialog.resize(560, 330)
        content = QVBoxLayout(dialog)
        heading = QLabel(f"将修改「{target}」的默认设置。")
        heading.setTextFormat(Qt.PlainText)
        heading.setWordWrap(True)
        content.addWidget(heading)
        table = QTableWidget(len(rows), 3)
        table.setHorizontalHeaderLabels(["参数", "修改前", "修改后"])
        table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        table.setEditTriggers(QTableWidget.NoEditTriggers)
        table.verticalHeader().hide()
        for index, (label, before, after) in enumerate(rows):
            for column, value in enumerate((label, self._display_value(before), self._display_value(after))):
                table.setItem(index, column, QTableWidgetItem(value))
        content.addWidget(table)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Save).setText("确认并创建")
        buttons.button(QDialogButtonBox.Save).setProperty("role", "primary")
        cancel = buttons.button(QDialogButtonBox.Cancel)
        cancel.setText("返回修改")
        cancel.setDefault(True)
        cancel.setFocus()
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        content.addWidget(buttons)
        return dialog.exec_() == QDialog.Accepted

    @staticmethod
    def _display_value(value):
        if value is None:
            return "未设置"
        if isinstance(value, bool):
            return "开启" if value else "关闭"
        if isinstance(value, (dict, list)):
            return json.dumps(value, ensure_ascii=False)
        return str(value)

    def submit(self, run):
        if not self.run.isEnabled():
            return
        if constants.IS_NEED_ACTIVATION and not self.activation.is_activate():
            self._show_status("请先激活软件，再创建任务。", "warning")
            return
        self.submitting = True
        self.form.setEnabled(False)
        self._update_actions()
        submitted = False
        try:
            scope = self.scope.currentData()
            if not self._confirm_save_scope(scope):
                return
            mode = self.mode.currentData()
            info = deepcopy(self.review.info) if mode else {}
            manager = task_manager() if run else None
            self._show_status("正在保存并提交批次…" if run else "正在保存批次…")
            self.scheduler.submit_task(
                self._create_and_start, manager, self.template_id, mode, info, deepcopy(self.overrides),
                deepcopy(self.node_overrides), scope, self.priority.value(), finished_callback=self._submission_finished,
            )
            submitted = True
        except Exception as exc:
            self._show_status(f"创建失败：{exc}", "error")
        finally:
            if not submitted:
                self._enable_submission()

    def _create_and_start(self, manager, template_id, mode, info, overrides, node_overrides, scope, priority):
        batch_id = self.service.create(template_id, mode, info, overrides=overrides, node_overrides=node_overrides,
                                       scope=scope, priority=priority)
        if manager is not None:
            try:
                manager.start_ids([batch_id])
            except Exception as exc:
                return batch_id, False, str(exc) or type(exc).__name__
        return batch_id, manager is not None, ""

    def _enable_submission(self):
        self.submitting = False
        self.form.setEnabled(True)
        self._update_actions()

    def _submission_finished(self, success, message, payload):
        try:
            if not success:
                self._show_status(f"批次创建失败：{message}。输入已保留，可修正后重试。", "error")
                return
            batch_id, started, error = payload
            self.last_batch_id = batch_id
            identifier = f"批次 ID {batch_id}"
            if error:
                self._show_status(f"{identifier} 已创建，启动失败。请在运行中心重试原批次。\n{error}", "warning")
            else:
                status = "已提交运行" if started else "已加入待运行"
                self._show_status(f"{identifier} · {status}", "success")
        finally:
            self._enable_submission()
        if self.isVisible():
            self.open_batch.setFocus(Qt.OtherFocusReason)

    def _open_last_batch(self):
        if self.last_batch_id is not None:
            self.batch_open_requested.emit(self.last_batch_id)
