"""分类全局设置工作台，使用统一定义与原数据字典。"""
import json

from PyQt5.QtCore import QSignalBlocker, Qt
from PyQt5.QtGui import QKeySequence
from PyQt5.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
    QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget, QMessageBox,
    QPlainTextEdit, QPushButton, QScrollArea, QShortcut, QSizePolicy, QVBoxLayout, QWidget,
)

from src.frame.common.exceptions import BusinessException
from src.frame.config.config_definition import GLOBAL, ConfigDefinition
from src.frame.config.config_registry import REGISTRY,is_system_key
from src.frame.config.config_resolver import driver_fields
from src.frame.config.config_validator import convert
from src.frame.services.settings_service import SettingsService
from src.ui.widgets.config_field import ConfigField
from src.ui.widgets.config_dialog import _display
from src.ui.widgets.desktop_style import (
    ACCENT, ACCENT_FOCUS, ACCENT_HOVER, BORDER, CANVAS, ERROR, MUTED, SELECTED, SURFACE, TEXT,
    THEME_OPTIONS, desktop_theme, use_theme,
)


CATEGORIES=("常用设置","浏览器设置","登录设置","任务运行","业务参数","文件目录","高级参数")
BUSINESS_TYPES=("学习","考试","登录","查询成绩","选课","上传作业","下载证书","采集信息")

STACKED_LAYOUT_WIDTH = 740
SETTINGS_STYLE = f"""
    QWidget#globalSettings, QDialog#settingsDialog {{ background: {CANVAS}; }}
    QFrame#settingsPanel, QListWidget#settingsNav {{
        background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 6px;
    }}
    QFrame#settingsHeader {{ border-bottom: 1px solid {BORDER}; }}
    QFrame#settingsFooter {{ border-top: 1px solid {BORDER}; }}
    QWidget#settingsBody {{ background: {SURFACE}; }}
    QFrame#settingRow {{ background: {SURFACE}; border-bottom: 1px solid {BORDER}; }}
    QLabel, QCheckBox {{ color: {TEXT}; font-size: 14px; }}
    QLabel#settingsHeading {{ font-size: 18px; font-weight: bold; }}
    QLabel#settingsSection {{ font-size: 15px; font-weight: bold; }}
    QLabel#settingsName {{ font-weight: bold; }}
    QLabel#settingsMeta {{ color: {MUTED}; font-size: 12px; }}
    QLabel#settingsWarning {{ color: {ERROR}; font-size: 12px; }}
    QLabel#settingsSource {{ font-size: 12px; padding: 2px 6px; border-radius: 4px; }}
    QLabel#settingsSource[modified="true"] {{ color: {ACCENT}; background: {SELECTED}; }}
    QLabel#settingsSource[invalid="true"] {{ color: {ERROR}; background: #fff0ef; }}
    QLabel#settingsSource[modified="false"][invalid="false"] {{
        color: {MUTED}; background: {CANVAS};
    }}
    QLineEdit, QComboBox, QPlainTextEdit, QSpinBox, QDoubleSpinBox {{
        color: {TEXT}; background: {SURFACE}; border: 1px solid #aebdce;
        border-radius: 4px; padding: 4px 7px; font-size: 14px;
        selection-background-color: {ACCENT}; selection-color: {SURFACE};
    }}
    QComboBox QAbstractItemView {{ selection-background-color: {SELECTED}; selection-color: {TEXT}; }}
    QLineEdit:focus, QComboBox:focus, QPlainTextEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus {{
        border-color: {ACCENT};
    }}
    QPushButton {{
        color: {TEXT}; background: {SURFACE}; border: 1px solid #aebdce;
        border-radius: 4px; padding: 4px 10px; font-size: 14px;
    }}
    QPushButton:hover {{ background: #eef4fc; border-color: #aebdce; }}
    QPushButton:focus {{ border-color: {ACCENT}; }}
    QPushButton:pressed {{ background: {SELECTED}; }}
    QPushButton:disabled {{ color: #627286; background: #edf1f6; border-color: {BORDER}; }}
    QPushButton#primary:enabled {{ color: {SURFACE}; background: {ACCENT}; border-color: {ACCENT}; }}
    QPushButton#primary:hover {{ background: {ACCENT_HOVER}; border-color: {ACCENT_HOVER}; }}
    QPushButton#primary:focus, QPushButton#primary:pressed {{
        background: {ACCENT_FOCUS}; border-color: {ACCENT_FOCUS};
    }}
    QPushButton#settingsRowAction, QPushButton#settingsFavorite {{
        border-color: transparent; background: transparent; padding: 3px 5px; font-size: 13px;
    }}
    QPushButton#settingsFavorite {{ font-size: 16px; color: {MUTED}; }}
    QPushButton#settingsFavorite[starred="true"] {{ color: {ACCENT}; }}
    QPushButton#settingsRowAction:hover, QPushButton#settingsFavorite:hover {{ background: #eef4fc; }}
    QPushButton#settingsRowAction:focus, QPushButton#settingsFavorite:focus {{ border-color: {ACCENT}; }}
    QPushButton#settingsRowAction:disabled, QPushButton#settingsFavorite:disabled {{ color: #627286; }}
    QListWidget#settingsNav {{ padding: 5px; outline: 0; font-size: 14px; }}
    QListWidget#settingsNav::item {{ padding: 8px 12px; border: 1px solid transparent; border-radius: 4px; }}
    QListWidget#settingsNav::item:hover {{ background: #eef4fc; }}
    QListWidget#settingsNav::item:selected {{
        background: {SELECTED}; color: {ACCENT}; border-left: 3px solid {ACCENT}; padding-left: 10px;
    }}
    QListWidget#settingsNav:focus::item:selected {{ border-color: {ACCENT}; }}
    QScrollArea#settingsScroll {{ border: 0; background: {SURFACE}; }}
"""


def setting_label(text, role, *, wrap=False):
    label = QLabel(text)
    label.setObjectName(role)
    label.setTextFormat(Qt.PlainText)
    label.setWordWrap(wrap)
    return label


def setting_row_layout(row):
    row.setObjectName("settingRow")
    layout = QGridLayout(row)
    layout.setContentsMargins(10, 7, 12, 7)
    layout.setHorizontalSpacing(10)
    layout.setVerticalSpacing(3)
    layout.setColumnStretch(1, 2)
    layout.setColumnStretch(2, 3)
    return layout


def setting_details(name, key, description):
    widget = QWidget()
    layout = QVBoxLayout(widget)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(1)
    label = setting_label(name, "settingsName", wrap=True)
    layout.addWidget(label)
    layout.addWidget(setting_label(key, "settingsMeta", wrap=True))
    if description:
        layout.addWidget(setting_label(description, "settingsMeta", wrap=True))
    return widget, label


def row_button(text):
    button = QPushButton(text)
    button.setObjectName("settingsRowAction")
    button.setCursor(Qt.PointingHandCursor)
    return button


def update_favorite(button, enabled):
    button.setProperty("starred", enabled)
    button.setText("★" if enabled else "☆")
    button.setToolTip("取消收藏" if enabled else "收藏到常用设置")
    button.style().unpolish(button)
    button.style().polish(button)


def update_source(label, text, *, modified=False, invalid=False):
    label.setText(text)
    if label.property("modified") != modified or label.property("invalid") != invalid:
        label.setProperty("modified", modified)
        label.setProperty("invalid", invalid)
        label.style().unpolish(label)
        label.style().polish(label)


def confirm_changes(parent,title,text):
    dialog=QDialog(parent)
    dialog.setWindowTitle(title)
    dialog.resize(720,450)
    layout=QVBoxLayout(dialog)
    view=QPlainTextEdit()
    view.setReadOnly(True)
    view.setPlainText(text)
    layout.addWidget(view)
    buttons=QDialogButtonBox(QDialogButtonBox.Save|QDialogButtonBox.Cancel)
    buttons.button(QDialogButtonBox.Save).setText("确认保存")
    buttons.button(QDialogButtonBox.Cancel).setText("取消")
    if parent.objectName() == "globalSettings":
        dialog.setObjectName("settingsDialog")
        buttons.button(QDialogButtonBox.Save).setObjectName("primary")
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    return dialog.exec_()==QDialog.Accepted


class SettingRow(QFrame):
    def __init__(self, page, definition, raw, explicit):
        super().__init__()
        self.page,self.definition=page,definition
        self.invalid=None
        try:
            value=convert(definition,raw)
        except BusinessException as exc:
            value=convert(definition,definition.default)
            self.invalid=str(exc)
        self.original=value
        self.explicit=explicit
        self.force=False
        layout = setting_row_layout(self)
        self.favorite_button = page.favorite_button(definition.key, definition.label)
        layout.addWidget(self.favorite_button, 0, 0, Qt.AlignTop)
        self.details, label = setting_details(definition.label, definition.key, definition.description)
        self.controls = QWidget()
        controls = QHBoxLayout(self.controls)
        controls.setContentsMargins(0, 0, 0, 0)
        controls.setSpacing(5)
        self.field = ConfigField(definition, value, switch_accent=ACCENT)
        label.setBuddy(self.field.editor)
        controls.addWidget(self.field, 1, Qt.AlignVCenter)
        self.source = setting_label("", "settingsSource")
        self.source.setAlignment(Qt.AlignCenter)
        self.source.setFixedWidth(74)
        controls.addWidget(self.source, 0, Qt.AlignVCenter)
        restore = row_button("恢复默认")
        restore.clicked.connect(self.restore_default)
        controls.addWidget(restore)
        self.undo_button = row_button("撤销")
        self.undo_button.clicked.connect(self.undo)
        controls.addWidget(self.undo_button)
        if self.invalid:
            self.warning = setting_label(
                f"历史值无效：{raw!r}。请编辑或恢复默认后保存。", "settingsWarning", wrap=True
            )
            layout.addWidget(self.warning, 2, 1, 1, 2)
        self.set_stacked(page.width() < STACKED_LAYOUT_WIDTH)
        self.field.changed.connect(self.modified)
        self.refresh()

    def set_stacked(self, stacked):
        layout = self.layout()
        layout.removeWidget(self.details)
        layout.removeWidget(self.controls)
        if stacked:
            layout.addWidget(self.details, 0, 1, 1, 2)
            layout.addWidget(self.controls, 1, 1, 1, 2)
        else:
            layout.addWidget(self.details, 0, 1)
            layout.addWidget(self.controls, 0, 2, Qt.AlignVCenter)

    def modified(self):
        if self.invalid:
            self.force=True
        self.refresh()
        self.page.draft_changed()

    def restore_default(self):
        self.field.set_value(self.definition.default)
        self.force=True
        self.refresh()
        self.page.draft_changed()

    def undo(self):
        self.field.set_value(self.original)
        self.force=False
        self.refresh()
        self.page.draft_changed()

    def dirty(self):
        try:
            return self.force or self.field.value()!=self.original
        except BusinessException:
            return True

    def refresh(self):
        dirty=self.dirty()
        invalid = bool(self.invalid and not dirty)
        source = "已修改" if dirty else "历史值无效" if invalid else "全局" if self.explicit else "系统默认"
        update_source(self.source, source, modified=dirty, invalid=invalid)
        self.undo_button.setEnabled(dirty)
        if self.invalid:
            self.warning.setVisible(not dirty)


class GlobalSettingsPage(QWidget):
    def __init__(self, service=None):
        super().__init__()
        self.service=service or SettingsService()
        self.rows={}
        self.groups={}
        self.favorites=set()
        self.known={}
        self.custom={}
        self.custom_draft={}
        self.loading=False
        self.setObjectName("globalSettings")
        use_theme(self, SETTINGS_STYLE)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)
        top = QHBoxLayout()
        top.setSpacing(8)
        heading = setting_label("全局设置", "settingsHeading")
        top.addWidget(heading, 1)
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索所有参数")
        self.search.setAccessibleName("搜索所有参数")
        self.search.setToolTip("按名称、关键字或说明搜索（Ctrl+F）")
        self.search.setMinimumWidth(156)
        self.search.setMaximumWidth(300)
        self.search.setClearButtonEnabled(True)
        top.addWidget(self.search, 1)
        theme_label = QLabel("界面主题")
        self.theme_selector = QComboBox()
        self.theme_selector.setAccessibleName("界面主题")
        for name, label in THEME_OPTIONS.items():
            self.theme_selector.addItem(label, name)
        theme_label.setBuddy(self.theme_selector)
        top.addWidget(theme_label)
        top.addWidget(self.theme_selector)
        self._sync_theme_selector()
        desktop_theme().changed.connect(self._sync_theme_selector)
        self.theme_selector.currentIndexChanged.connect(
            lambda: desktop_theme().set_theme(self.theme_selector.currentData()))
        reload_button = QPushButton("重新加载")
        reload_button.clicked.connect(self.reload)
        top.addWidget(reload_button)
        add = QPushButton("新增自定义参数")
        add.clicked.connect(lambda: self.edit_custom())
        top.addWidget(add)
        layout.addLayout(top)

        content = QHBoxLayout()
        content.setSpacing(8)
        self.nav = QListWidget()
        self.nav.setObjectName("settingsNav")
        self.nav.setAccessibleName("设置分类")
        self.nav.setFixedWidth(132)
        self.nav.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.nav.addItems(CATEGORIES)
        self.nav.setCurrentRow(0)
        content.addWidget(self.nav)
        panel = QFrame()
        panel.setObjectName("settingsPanel")
        panel_layout = QVBoxLayout(panel)
        panel_layout.setContentsMargins(1, 1, 1, 1)
        panel_layout.setSpacing(0)

        header = QFrame()
        header.setObjectName("settingsHeader")
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(12, 7, 12, 7)
        self.title = setting_label("", "settingsSection")
        self.result_count = setting_label("", "settingsMeta")
        header_layout.addWidget(self.title)
        header_layout.addWidget(self.result_count)
        header_layout.addStretch()
        panel_layout.addWidget(header)

        self.scroll = QScrollArea()
        self.scroll.setObjectName("settingsScroll")
        self.scroll.setWidgetResizable(True)
        self.body = QWidget()
        self.body.setObjectName("settingsBody")
        self.body_layout = QVBoxLayout(self.body)
        self.body_layout.setContentsMargins(0, 0, 0, 0)
        self.body_layout.setSpacing(0)
        self.empty = setting_label("", "settingsMeta")
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setContentsMargins(12, 24, 12, 24)
        self.empty.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.body_layout.addWidget(self.empty)
        self.body_layout.addStretch()
        self.scroll.setWidget(self.body)
        panel_layout.addWidget(self.scroll, 1)

        footer = QFrame()
        footer.setObjectName("settingsFooter")
        footer_layout = QHBoxLayout(footer)
        footer_layout.setContentsMargins(12, 7, 12, 7)
        self.status = setting_label("", "settingsMeta", wrap=True)
        footer_layout.addWidget(self.status, 1)
        self.discard_button = QPushButton("放弃修改")
        self.discard_button.clicked.connect(self.discard_changes)
        footer_layout.addWidget(self.discard_button)
        self.save_button = QPushButton("预览并保存")
        self.save_button.setObjectName("primary")
        self.save_button.clicked.connect(self.save)
        footer_layout.addWidget(self.save_button)
        panel_layout.addWidget(footer)
        content.addWidget(panel, 1)
        layout.addLayout(content, 1)

        self.nav.currentRowChanged.connect(self.category_changed)
        # 点击当前分类时不会发出 currentRowChanged。
        self.nav.itemClicked.connect(self.search.clear)
        self.search.textChanged.connect(self.filter_from_top)
        search_shortcut = QShortcut(QKeySequence.Find, self)
        search_shortcut.setContext(Qt.WidgetWithChildrenShortcut)
        search_shortcut.activated.connect(self.focus_search)
        clear_shortcut = QShortcut(QKeySequence(Qt.Key_Escape), self.search)
        clear_shortcut.setContext(Qt.WidgetShortcut)
        clear_shortcut.activated.connect(self.search.clear)
        self.load()

    def _sync_theme_selector(self):
        with QSignalBlocker(self.theme_selector):
            self.theme_selector.setCurrentIndex(self.theme_selector.findData(desktop_theme().name))

    def favorite_button(self, key, name):
        button = row_button("☆")
        button.setObjectName("settingsFavorite")
        button.setAccessibleName(f"收藏参数：{name}")
        button.clicked.connect(lambda: self.toggle_favorite(key))
        update_favorite(button, key in self.favorites)
        return button

    def focus_search(self):
        self.search.setFocus(Qt.ShortcutFocusReason)
        self.search.selectAll()

    def filter_from_top(self):
        self.filter_rows()
        self.scroll.verticalScrollBar().setValue(0)

    def category_changed(self):
        if self.search.text():
            self.search.clear()
        else:
            self.filter_from_top()

    def _detach_rows(self, rows):
        for widget in rows.values():
            self.body_layout.removeWidget(widget)
            widget.hide()
            widget.deleteLater()

    def load(self):
        self.loading=True
        try:
            rows,groups,favorites=self.service.load()
            self._detach_rows(self.known)
            self._detach_rows(self.custom)
            self.rows,self.groups,self.favorites=rows,groups,favorites
            self.known,self.custom,self.custom_draft={},{},{}
            raw={k:r["value"] for k,r in rows.items()}
            try:
                drivers=driver_fields(raw)
            except BusinessException:
                drivers={}
            for field in REGISTRY.fields(GLOBAL):
                explicit=field.key in raw or field.key in drivers
                value=raw.get(field.key,drivers.get(field.key,field.default))
                editor=SettingRow(self,field,value,explicit)
                self.known[field.key]=editor
                self.body_layout.insertWidget(self.body_layout.count()-1,editor)
            self.rebuild_custom()
        finally:
            self.loading=False
        self.filter_rows()
        self.draft_changed()

    def reload(self):
        if self.dirty_count() and QMessageBox.question(self,"放弃修改","重新加载会丢弃尚未保存的修改，确定继续？")!=QMessageBox.Yes:
            return
        self.reload_settings()

    def discard_changes(self):
        if QMessageBox.question(self, "放弃修改", "确定放弃尚未保存的修改？",
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes:
            self.reload_settings()

    def reload_settings(self):
        try:
            self.load()
        except Exception as exc:
            QMessageBox.warning(self,"加载失败",str(exc))

    def showEvent(self,event):
        super().showEvent(event)
        if not self.dirty_count():
            self.reload_settings()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        stacked = event.size().width() < STACKED_LAYOUT_WIDTH
        if event.oldSize().width() < 0 or stacked != (event.oldSize().width() < STACKED_LAYOUT_WIDTH):
            for row in self.known.values():
                row.set_stacked(stacked)

    def custom_values(self):
        data={key:{"name":row["name"] or key,"value":row["value"] if row["value"] is not None else "",
                   "remark":row["remark"] or "","group":self.groups.get(key,"高级参数")}
              for key,row in self.rows.items() if not REGISTRY.get(key) or GLOBAL not in REGISTRY.get(key).scopes}
        for key,value in self.custom_draft.items():
            if value is None:
                data.pop(key,None)
            else:
                data[key]=value
        return data

    def rebuild_custom(self):
        self._detach_rows(self.custom)
        self.custom={}
        for key,value in sorted(self.custom_values().items(),key=lambda pair:(pair[1]["group"],pair[0])):
            row = QFrame()
            layout = setting_row_layout(row)
            favorite = self.favorite_button(key, value["name"])
            favorite.setEnabled(key in self.rows)
            if not favorite.isEnabled():
                favorite.setToolTip("保存后可收藏")
            layout.addWidget(favorite, 0, 0, Qt.AlignTop)
            note = " · ".join(part for part in (value["group"], value["remark"]) if part)
            details, _ = setting_details(value["name"], key, note)
            layout.addWidget(details, 0, 1)

            controls = QHBoxLayout()
            controls.setSpacing(5)
            preview = " ".join(value["value"].splitlines())
            caption = preview[:150] + ("…" if len(preview) > 150 else "")
            controls.addWidget(setting_label(caption or "空值", "settingsMeta", wrap=True), 1)
            modified = key in self.custom_draft
            source = setting_label("", "settingsSource")
            update_source(source, "已修改" if modified else "全局", modified=modified)
            controls.addWidget(source, 0, Qt.AlignVCenter)
            edit = row_button("编辑")
            edit.clicked.connect(lambda _, k=key: self.edit_custom(k))
            if REGISTRY.get(key):
                edit.setEnabled(False)
                edit.setToolTip("此历史参数仅适用于模板或节点，可从全局移除")
            controls.addWidget(edit)
            remove = row_button("移除")
            remove.clicked.connect(lambda _, k=key: self.remove_custom(k))
            controls.addWidget(remove)
            layout.addLayout(controls, 0, 2, Qt.AlignVCenter)
            self.custom[key]=row
            self.body_layout.insertWidget(self.body_layout.count()-1,row)
        self.filter_rows()

    def filter_rows(self):
        category=self.nav.currentItem().text() if self.nav.currentItem() else CATEGORIES[0]
        query=self.search.text().strip().casefold()
        visible=0
        for key,row in self.known.items():
            f=row.definition
            match=query in " ".join((key,f.label,f.description,f.category)).casefold()
            category_match=(category==f.category or (category=="常用设置" and (f.common or key in self.favorites))
                            or (category=="文件目录" and f.kind=="file"))
            show=match if query else category_match
            row.setVisible(show)
            visible+=int(show)
        values=self.custom_values()
        for key,row in self.custom.items():
            value=values[key]
            match=query in " ".join((key,value["name"],value["remark"],value["group"])).casefold()
            group=value["group"]
            category_match=(category=="高级参数" or (category=="常用设置" and key in self.favorites)
                            or (category=="业务参数" and group.startswith("业务参数"))
                            or (category=="文件目录" and group=="文件目录"))
            show=match if query else category_match
            row.setVisible(show)
            visible+=int(show)
        self.title.setText("搜索结果" if query else category)
        self.result_count.setText(f"{visible} 项")
        self.empty.setText("没有找到匹配的参数" if query else "此分类暂无参数")
        self.empty.setVisible(visible == 0)

    def toggle_favorite(self,key):
        enabled=key not in self.favorites
        try:
            self.service.favorite(key,enabled)
            if enabled:self.favorites.add(key)
            else:self.favorites.discard(key)
            button = (self.known[key].favorite_button if key in self.known
                      else self.custom[key].findChild(QPushButton, "settingsFavorite"))
            update_favorite(button, enabled)
            self.filter_rows()
        except Exception as exc:
            QMessageBox.warning(self,"收藏失败",str(exc))

    def edit_custom(self,key=None):
        current=self.custom_values().get(key,{"name":"","value":"","remark":"","group":"高级参数"})
        dialog=QDialog(self)
        dialog.setObjectName("settingsDialog")
        dialog.resize(520, 320)
        dialog.setWindowTitle("编辑自定义参数" if key else "新增自定义参数")
        form=QFormLayout(dialog)
        form.setContentsMargins(14, 12, 14, 12)
        form.setSpacing(7)
        form.setFieldGrowthPolicy(QFormLayout.ExpandingFieldsGrow)
        code=QLineEdit(key or "")
        code.setReadOnly(key is not None)
        name=QLineEdit(current["name"])
        remark=QLineEdit(current["remark"])
        group=QComboBox()
        group.setEditable(True)
        group.addItems(["高级参数","文件目录"]+[f"业务参数 / {p['name']}" for p in self.service.db.project_dao.get_all()]
                       +[f"业务参数 / {b}" for b in BUSINESS_TYPES])
        group.setCurrentText(current["group"])
        value=QPlainTextEdit(current["value"])
        value.setMinimumHeight(100)
        json_mode=QCheckBox("按 JSON 对象或数组校验")
        try:json_mode.setChecked(isinstance(json.loads(current["value"]),(dict,list)))
        except (ValueError,TypeError):pass
        browse=QPushButton("选择目录…")
        browse.clicked.connect(lambda: self.choose_directory(dialog,value,group))
        form.addRow("关键字",code)
        form.addRow("中文名称",name)
        form.addRow("分类",group)
        form.addRow("值",value)
        form.addRow(json_mode,browse)
        form.addRow("说明",remark)
        buttons=QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel)
        apply_button = buttons.button(QDialogButtonBox.Ok)
        apply_button.setText("确定")
        apply_button.setObjectName("primary")
        buttons.button(QDialogButtonBox.Cancel).setText("取消")
        form.addRow(buttons)
        result={}
        def validate():
            try:
                new_key=code.text().strip()
                if not new_key or not name.text().strip() or is_system_key(new_key) or REGISTRY.get(new_key):
                    raise BusinessException("请填写有效的自定义关键字和名称")
                if key is None and new_key in self.custom_values():
                    raise BusinessException("关键字已存在")
                raw=value.toPlainText()
                if json_mode.isChecked():
                    convert(ConfigDefinition(new_key,name.text(),"高级参数","json",{}),raw)
                category=group.currentText().strip()
                if category not in ("高级参数","文件目录") and not category.startswith("业务参数"):
                    category="业务参数 / "+category
                result.update(key=new_key,name=name.text().strip(),value=raw,remark=remark.text(),group=category)
            except BusinessException as exc:
                QMessageBox.warning(dialog,"格式错误",str(exc))
                return
            dialog.accept()
        buttons.accepted.connect(validate)
        buttons.rejected.connect(dialog.reject)
        if dialog.exec_()==QDialog.Accepted:
            new_key=result.pop("key")
            self.custom_draft[new_key]=result
            self.rebuild_custom()
            self.draft_changed()
            row = self.custom[new_key]
            if row.isHidden():
                self.nav.setCurrentRow(CATEGORIES.index("高级参数"))
                self.search.clear()
            self.scroll.ensureWidgetVisible(row, 0, 4)

    @staticmethod
    def choose_directory(dialog,value,group):
        folder=QFileDialog.getExistingDirectory(dialog,"选择目录",value.toPlainText())
        if folder:
            value.setPlainText(folder)
            group.setCurrentText("文件目录")

    def remove_custom(self,key):
        if QMessageBox.question(self,"确认移除",f"保存时将移除参数 {key}，确定？")!=QMessageBox.Yes:
            return
        if key in self.rows:self.custom_draft[key]=None
        else:self.custom_draft.pop(key,None)
        self.rebuild_custom()
        self.draft_changed()

    def dirty_count(self):
        return sum(row.dirty() for row in self.known.values())+len(self.custom_draft)

    def draft_changed(self):
        if self.loading:return
        count=self.dirty_count()
        self.status.setText(f"{count} 项尚未保存" if count else "修改仅影响以后创建的批次")
        self.save_button.setEnabled(count > 0)
        self.discard_button.setEnabled(count > 0)

    def save(self):
        try:
            known={key:row.field.value() for key,row in self.known.items() if row.dirty()}
            details=[]
            for key,value in known.items():
                row=self.known[key]
                old=self.rows[key]["value"] if key in self.rows else _display(row.definition,row.original)
                details.append(f"{row.definition.label}（{key}）\n  {old} → {_display(row.definition,value)}")
            for key,value in self.custom_draft.items():
                old=self.rows.get(key)
                details.append(f"{key}\n  {old['value'] if old else '未设置'} → {value['value'] if value else '移除'}"
                               +(f"\n  分类：{value['group']}" if value else ""))
            if not details:return
            if not confirm_changes(self,"全局参数变更预览","\n\n".join(details)):return
            self.service.save_editor(self.rows,self.groups,known,self.custom_draft)
            self.load()
            self.status.setText("设置已保存 · 修改仅影响以后创建的批次")
        except Exception as exc:
            QMessageBox.warning(self,"保存失败",str(exc))
