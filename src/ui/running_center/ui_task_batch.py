from typing import List, Tuple, Dict, Callable, Optional

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QColor
from PyQt5.QtWidgets import (QDialog, QDialogButtonBox, QFrame, QHBoxLayout, QInputDialog,
                             QLabel, QMessageBox, QPlainTextEdit, QPushButton, QVBoxLayout)
import json
import difflib
from src.frame.services.batch_service import BatchService
from src.frame.services.snapshot_service import sync_conflicts
from src.frame.services.execution_service import task_manager
from src.frame.common import constants

from src.frame.base.ui.base_table_widget import BaseTableWidget, EditableField, TableHeader, QueryField
from src.frame.dao.db_manager import db
from src.ui.running_center.ui_batch_config import BatchConfigDialog
from src.ui.widgets.desktop_style import ACCENT, CONTROLS, MUTED, SELECTED, WARNING, desktop_theme, set_tone, use_theme


class UITaskBatch(BaseTableWidget):
    """
    任务批次表
    """

    def __init__(self, run_mode: Optional[int] = None):
        self.run_mode = run_mode
        self.task_batch_dao = db.task_batch_dao
        self.project_dao = db.project_dao
        self.task_tmpl_dao = db.task_tmpl_dao
        # self.execute_status_mapping = {0: "<span style='color: green;font-weight:bold'>待运行</span>", 1: "<span style='color: #3B82F6;font-weight:bold'>运行中</span>", 2: "<span style='color: black;font-weight:bold'>已结束</span>", 3: "<span style='color: #F97316;font-weight:bold'>已取消</span>"}
        self.execute_status_mapping = {0: "待运行", 1: "已提交/运行中", 2: "已结束", 3: "已取消"}
        self.business_type_mapping = {"learning": "学习", "exam": "考试", "login": "登录", "score": "查询成绩",
                                      "choose_course": "选课", "upload": "上传作业", "download": "下载证书",
                                      "collect": "采集信息"}
        self.user_mode_mapping = {0: "无用户", 1: "表格", 2: "文本"}
        self.run_mode_mapping = {1: "全自动", 2: "半自动"}
        self.project_options = []
        self.project_mapping = {}
        self.force_stop_action = None
        self.btn_force_terminate: Optional[QPushButton] = None  # 强制终止按钮
        self._located_batch_id = None
        self._located_batch_no = ""
        self._focus_located_batch = False
        super().__init__(is_need_search=True, is_support_clear_all=False, is_support_export=False, is_support_add=False)

    def init_ui(self):
        super().init_ui()
        use_theme(self, CONTROLS)
        desktop_theme().changed.connect(self._recolor_rows)
        self.main_layout.setContentsMargins(6, 4, 6, 4)
        self.main_layout.setSpacing(8)
        self.table.setAccessibleName("任务批次列表")
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(32)
        self.btn_query.setProperty("role", "primary")
        for key, name in (("project_name", "项目名称"), ("batch_no", "批次号")):
            field = self.query_widgets[key]
            field.setAccessibleName(name)
            field.setClearButtonEnabled(True)
            field.returnPressed.connect(self.btn_query.click)
        self.query_widgets["execute_status"].setAccessibleName("批次状态")

        header = QLabel("任务批次")
        header.setProperty("pageTitle", True)
        self.main_layout.insertWidget(0, header)
        self.feedback = QFrame()
        self.feedback.setProperty("card", True)
        feedback_layout = QHBoxLayout(self.feedback)
        feedback_layout.setContentsMargins(10, 6, 10, 6)
        self.feedback_label = QLabel()
        self.feedback_label.setTextFormat(Qt.PlainText)
        self.feedback_label.setWordWrap(True)
        feedback_layout.addWidget(self.feedback_label, 1)
        self.leave_location = QPushButton("返回批次列表")
        self.leave_location.clicked.connect(self._leave_batch_location)
        feedback_layout.addWidget(self.leave_location)
        self.main_layout.insertWidget(2, self.feedback)
        self.feedback.hide()

    def create_toolbar_layout(self):
        return super().create_toolbar_layout(separate_actions=True)

    def get_headers(self) -> List[TableHeader]:
        return [
            TableHeader('ID', 'id'),
            TableHeader('批次号', 'batch_no'),
            TableHeader('状态', 'execute_status'),
            TableHeader('项目名称', 'project_name'),
            TableHeader('任务模板名', 'task_tmpl_name'),
            TableHeader('业务类型', 'business_type'),
            TableHeader('配置版本', 'config_status', is_edit_visible=False, is_add_visible=False),
            TableHeader('运行模式', 'run_mode'),
            TableHeader('用户模式', 'user_mode'),
            TableHeader('加入批次时间', 'queue_time'),
            TableHeader('用户列表', 'user_info'),
            TableHeader('全局参数', 'global_config'),
            TableHeader('优先级', 'priority'),
            TableHeader('总用户数', 'total_user'),
            TableHeader('成功用户数', 'success_user'),
            TableHeader('失败用户数', 'fail_user'),
            TableHeader('备注信息', 'remark'),
            # ('更新时间', 'update_time'),
            # ('创建时间', 'create_time')
        ]

    def build_query_condition(self) -> dict:
        if self._located_batch_id is not None:
            return {"batch_id": self._located_batch_id, "run_mode": self.run_mode}
        ret = super().build_query_condition()
        ret["run_mode"] = self.run_mode
        return ret

    def first_load_data(self):
        self.async_task_scheduler.submit_task(self.project_dao.get_all,
                                              finished_callback=self.on_first_load_data_finished)

    def on_first_load_data_finished(self, status, msg, records):
        if status:
            self.update_project_info(records)
        super().first_load_data()

    def update_project_info(self, records: List[Dict]):
        self.project_options = [(record.get("name"), record.get("id")) for record in records]
        self.project_mapping = {record.get("id"): record.get("name") for record in records}

    def get_records(self, condition: dict, page=1, page_size=0) -> Tuple[List[dict], int]:
        if condition.get("batch_id") is not None:
            records = self.task_batch_dao.get_list_by_page(
                page_size=1, run_mode=condition.get("run_mode"), batch_id=condition["batch_id"])
            count = len(records)
        elif page_size > 0:
            records, count = self.task_batch_dao.get_page_data(page, page_size,
                                                               condition.get("batch_no"),
                                                               condition.get("project_name"),
                                                               run_mode=condition.get("run_mode"),
                                                               execute_status=condition.get("execute_status"))
        else:
            records = self.task_batch_dao.get_all()
            return records, len(records)
        for record in records:
            if record.get("global_config") is None:
                record["global_config"] = ""
        return records, count

    def _is_empty(self, val):
        return True if val is None or not str(val).strip() else False

    # def add_widget_to_toolbar(self) -> List[QWidget]:
    #     """
    #     添加自定义控件到工具栏
    #     子类可自行扩展
    #     :return : List[QWidget] 控件列表
    #     """
    #     self.btn_force_terminate = QPushButton("强制终止")
    #     self.btn_force_terminate.clicked.connect(self.on_force_terminate_clicked)
    #     return [self.btn_force_terminate]

    # def on_force_terminate_clicked(self):
    #     rows = self.get_selected_rows()
    #     if not rows:
    #         QMessageBox.warning(self, "提示", "请选择要强制终止的批次")
    #         return
    #
    #     # TODO 处理强制终止的逻辑
    #     for row in rows:
    #         batch_id = row.get("id")
    #         # 发送信号给TaskManager
    #         # self.task_batch_dao.update_by_id(batch_id, {"execute_status": 4})

    def prepare_for_add(self, data):
        # 示例：验证必填字段
        # if (self._is_empty(data.get('name')) or self._is_empty(data.get('domain'))
        #         or self._is_empty(data.get('login_interval'))):
        #     QMessageBox.warning(self, "验证错误", "必要字段不能为空！")
        #     return False
        return True

    def get_add_one_callable(self) -> Callable:
        return self.task_batch_dao.add_one

    def add_widget_to_toolbar(self):
        copy = QPushButton("复制为新任务")
        copy.clicked.connect(lambda: self.configure_selected(duplicate=True))
        edit = QPushButton("修改任务配置")
        edit.clicked.connect(lambda: self.configure_selected(duplicate=False))
        sync = QPushButton("预览并同步配置")
        sync.clicked.connect(self.sync_config)
        return [copy, edit, sync]

    def create_context_menu(self):
        menu = super().create_context_menu()
        self.edit_action.setText("修改任务配置")
        self.copy_action = menu.addAction("复制为新任务")
        return menu

    def handle_menu_action(self, action, row):
        if action == self.copy_action:
            record = self._get_row_data(row)
            if record:
                self.configure_batch(record["id"], duplicate=True)
        else:
            super().handle_menu_action(action, row)

    def edit_record(self, row):
        record = self._get_row_data(row)
        if record:
            self.configure_batch(record["id"], duplicate=False)

    def configure_selected(self, *, duplicate):
        rows = self.get_selected_rows()
        if len(rows) != 1:
            QMessageBox.warning(self, "提示", "请勾选一个任务批次")
            return
        self.configure_batch(rows[0]["id"], duplicate=duplicate)

    def configure_batch(self, batch_id, *, duplicate):
        try:
            if duplicate and constants.IS_NEED_ACTIVATION:
                from src.frame.common.activate_manager import ActivationManager
                if not ActivationManager().is_activate():
                    QMessageBox.warning(self, "提示", "请先激活软件")
                    return
            service = BatchService()
            draft = service.load_draft(batch_id, duplicate=duplicate)
            dialog = BatchConfigDialog(service, draft, duplicate=duplicate, parent=self)
            try:
                if dialog.exec_() == QDialog.Accepted:
                    self.clear_selection()
                    saved = self.task_batch_dao.get_by_id(dialog.batch_id)
                    message = "任务配置已保存。"
                    if duplicate and saved and self.run_mode in (None, saved["run_mode"]):
                        self.show_batch(saved["id"], saved["batch_no"])
                    else:
                        self.async_refresh_table()
                    if saved:
                        tab = self.run_mode_mapping.get(saved["run_mode"], "")
                        if duplicate:
                            message = f"新任务 {saved['batch_no']} 已加入「{tab}」待运行列表。"
                        elif self.run_mode not in (None, saved["run_mode"]):
                            message = f"任务配置已保存，任务已移至「{tab}」列表。"
                    QMessageBox.information(self, "保存成功", message)
            finally:
                dialog.deleteLater()
        except Exception as exc:
            QMessageBox.warning(self, "无法打开任务配置", str(exc))

    def sync_config(self):
        rows = self.get_selected_rows()
        if not rows:
            QMessageBox.warning(self, "提示", "请选择待运行批次")
            return
        service = BatchService()
        ids = [row["id"] for row in rows]
        manager = task_manager()
        options = ["保留批次独立修改（推荐）", "采用最新配置并清除独立修改"]
        choice, accepted = QInputDialog.getItem(self, "同步方式", "请选择独立修改的处理方式", options, 0, False)
        if not accepted:
            return
        keep = choice == options[0]
        try:
            with manager._registry_lock:
                manager.assert_available([row["batch_no"] for row in rows])
                proposals = service.preview_sync(ids, keep_overrides=keep)
            dialog = QDialog(self)
            dialog.setWindowTitle("批次配置同步确认")
            dialog.resize(850, 600)
            layout = QVBoxLayout(dialog)
            view = QPlainTextEdit()
            view.setReadOnly(True)
            lines = []
            for batch_id, old, new in proposals:
                lines.append(f"批次 ID {batch_id}")
                if old is None:
                    lines.append("旧版配置：保留已有的全局参数，使用当前模板及节点补齐未保存的历史配置。")
                elif keep and (old["overrides"] or old["node_overrides"]):
                    lines.append("已保留独立覆盖；如最新默认值与独立覆盖冲突，以批次独立修改为准。")
                    conflicts = sync_conflicts(old,new)
                    if conflicts:
                        lines.append("默认值已变化，保留批次覆盖：" + "、".join(conflicts))
                before = json.dumps(old or {}, ensure_ascii=False, indent=2, sort_keys=True).splitlines()
                after = json.dumps(new, ensure_ascii=False, indent=2, sort_keys=True).splitlines()
                lines.extend(difflib.unified_diff(before, after, fromfile="原快照", tofile="同步后", lineterm=""))
            view.setPlainText("\n".join(lines))
            layout.addWidget(view)
            buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
            buttons.accepted.connect(dialog.accept)
            buttons.rejected.connect(dialog.reject)
            layout.addWidget(buttons)
            if dialog.exec_() != QDialog.Accepted:
                return
            with manager._registry_lock:
                manager.assert_available([row["batch_no"] for row in rows])
                service.sync(proposals, keep_overrides=keep)
            self.async_refresh_table()
        except Exception as exc:
            QMessageBox.warning(self, "同步失败", str(exc))

    def get_update_callable(self) -> Callable:
        return self.update_pending_batch

    def update_pending_batch(self, batch_id, values):
        manager = task_manager()
        with manager._registry_lock:
            batch = self.task_batch_dao.get_by_id(batch_id)
            if not batch or batch["execute_status"] != 0:
                raise ValueError("仅待运行批次可编辑")
            manager.assert_available([batch["batch_no"]])
            return self.task_batch_dao.update_by_id(batch_id, {k:v for k,v in values.items()
                                                               if k in ("priority", "remark")})

    def get_delete_data_callable(self) -> Callable:
        return self.delete_available_batches

    def delete_available_batches(self, ids):
        manager = task_manager()
        with manager._registry_lock:
            rows = self.task_batch_dao.get_by_ids(ids)
            manager.assert_available([r["batch_no"] for r in rows])
            if any(r["execute_status"] == 1 for r in rows):
                raise ValueError("运行中的批次不可删除")
            return self.task_batch_dao.delete_by_ids(ids)

    def get_edit_metadata(self) -> dict:
        projects = self.project_dao.get_all()
        task_tmpls = self.task_tmpl_dao.get_all()
        project_options = [(project.get("name"), project.get("id")) for project in projects]
        task_tmpl_options = [(task_tmpl.get("name"), task_tmpl.get("id")) for task_tmpl in task_tmpls]

        metadata = {
            # "project_name": EditableField("project_name", "select", project_options, "project_id",
            #                             self.create_related_value_getter(project_options)),
            "project_name": EditableField("project_name", "select", project_options, "project_id"),
            "task_tmpl_name": EditableField("task_tmpl_name", "select", task_tmpl_options,
                                            "task_tmpl_id"),
            "business_type": EditableField("business_type", "select",
                                           [(value, key) for key, value in
                                            self.business_type_mapping.items()]),
            "user_mode": EditableField("user_mode", "select",
                                       [(value, key) for key, value in
                                        self.user_mode_mapping.items()]),
            "run_mode": EditableField("run_mode", "select",
                                      [(value, key) for key, value in self.run_mode_mapping.items()]),
            "execute_status": EditableField("execute_status", "select",
                                            [(value, key) for key, value in
                                             self.execute_status_mapping.items()]),
            "user_info": EditableField("user_info", "textedit"),
            "global_config": EditableField("global_config", "textedit"),
            "queue_time": EditableField("queue_time", "label"),
            "batch_no": EditableField("batch_no", "label"),
            "total_user": EditableField("total_user", "label"),
            "success_user": EditableField("success_user", "label"),
            "fail_user": EditableField("fail_user", "label"),
        }

        for key in ("project_name", "task_tmpl_name", "business_type", "user_mode", "run_mode",
                    "execute_status", "user_info", "global_config"):
            metadata[key] = EditableField(key, "label")
        return metadata

    def get_add_metadata(self) -> dict:
        projects = self.project_dao.get_all()
        task_tmpls = self.task_tmpl_dao.get_all()
        project_options = [(project.get("name"), project.get("id")) for project in projects]
        task_tmpl_options = [(task_tmpl.get("name"), task_tmpl.get("id")) for task_tmpl in task_tmpls]

        metadata = {
            # "project_name": EditableField("project_name", "select", project_options, "project_id",
            #                             self.create_related_value_getter(project_options)),
            "project_name": EditableField("project_name", "select", project_options, "project_id"),
            "task_tmpl_name": EditableField("task_tmpl_name", "select", task_tmpl_options,
                                            "task_tmpl_id"),
            "business_type": EditableField("business_type", "select",
                                           [(value, key) for key, value in
                                            self.business_type_mapping.items()]),
            "user_mode": EditableField("user_mode", "select",
                                       [(value, key) for key, value in
                                        self.user_mode_mapping.items()]),
            "run_mode": EditableField("run_mode", "select",
                                      [(value, key) for key, value in self.run_mode_mapping.items()]),
            "execute_status": EditableField("execute_status", "select",
                                            [(value, key) for key, value in
                                             self.execute_status_mapping.items()], visible=False),
            "user_info": EditableField("user_info", "textedit"),
            "global_config": EditableField("global_config", "textedit"),
            "queue_time": EditableField("queue_time", visible=False),
            "batch_no": EditableField("batch_no", visible=False),
            "total_user": EditableField("total_user", visible=False),
            "success_user": EditableField("success_user", visible=False),
            "fail_user": EditableField("fail_user", visible=False),
        }

        return metadata

    def validate_import_data(self, data):
        # 验证导入数据的有效性
        # return bool(data.get('product_name'))
        return True

    def delete_all(self):
        pass

    def get_field_mapping(self) -> Dict:
        colors = {0: MUTED, 1: desktop_theme().color(ACCENT), 2: MUTED, 3: WARNING}
        execute_status_mapping = {
            status: f"<span style='color: {colors[status]}; font-weight: 600'>{label}</span>"
            for status, label in self.execute_status_mapping.items()
        }

        return {
            "execute_status": execute_status_mapping,
            "run_mode": self.run_mode_mapping,
            "user_mode": self.user_mode_mapping,
            "project_id": self.project_mapping,
            "business_type": self.business_type_mapping
        }
        # return {
        #         "start_mode": self.start_mode_mapping,
        #         "status": self.status_mapping,
        #         "project_id": self.project_mapping,
        #         "is_quit_browser_when_finished": self.is_quit_browser_when_finished_mapping,
        #         }

    def get_query_fields(self) -> List[QueryField]:
        return [QueryField('text', '项目名称', 'project_name'), QueryField('text', '批次号', 'batch_no'),
                QueryField('select', '状态', 'execute_status',
                            options=[(label, status) for status, label in self.execute_status_mapping.items()])]

    def _show_feedback(self, message, tone=""):
        self.feedback_label.setText(message)
        set_tone(self.feedback_label, tone)
        self.leave_location.setVisible(self._located_batch_id is not None)
        self.feedback.setVisible(bool(message))

    def _reset_batch_rows(self):
        self.clear_selection()
        self.page_num = 1
        self.table.clearSelection()
        super().render_table(True, "", ([], 0))

    def _set_search_enabled(self, enabled):
        for control in (*self.query_widgets.values(), self.btn_query,
                        self.le_page_num, self.cmb_page_size):
            control.setEnabled(enabled)
        if enabled:
            self.validate_page_num()
        else:
            self.btn_go.setEnabled(False)

    def show_batch(self, batch_id, batch_no):
        self._located_batch_id = batch_id
        self._located_batch_no = batch_no
        self._focus_located_batch = True
        self._reset_batch_rows()
        self._set_search_enabled(False)
        self._show_feedback(f"正在定位批次 {batch_no}…")
        self.leave_location.setFocus(Qt.OtherFocusReason)
        self.async_refresh_table()

    def _leave_batch_location(self):
        self._located_batch_id = None
        self._located_batch_no = ""
        self._focus_located_batch = False
        self._reset_batch_rows()
        self._set_search_enabled(True)
        self._show_feedback("正在加载批次…")
        self.query_widgets["batch_no"].setFocus(Qt.OtherFocusReason)
        self.async_refresh_table()

    def render_table(self, status, msg, table_data):
        if not status:
            self._reset_batch_rows()
            self._focus_located_batch = False
            self._show_feedback(f"无法加载批次：{msg}", "error")
            return
        super().render_table(status, msg, table_data)
        if self._located_batch_id is None:
            self._show_feedback("没有符合当前条件的批次。" if not table_data[1] else "")
            return
        if not self.current_page_records:
            self._focus_located_batch = False
            self._show_feedback(f"找不到批次 {self._located_batch_no}，它可能已删除或移到其他列表。", "warning")
            return
        self._show_feedback(f"已定位批次 {self._located_batch_no}")
        self._highlight_located_row()
        if self._focus_located_batch and self.isVisible():
            self.table.setCurrentCell(0, 2)
            self.table.setFocus(Qt.OtherFocusReason)
        self._focus_located_batch = False

    def _highlight_located_row(self):
        color = QColor(desktop_theme().color(SELECTED))
        for column in range(1, self.table.columnCount()):
            item = self.table.item(0, column)
            if item is not None:
                item.setBackground(color)

    def _recolor_rows(self):
        status_column = next(i for i, header in enumerate(self._table_headers) if header.field_name == "execute_status")
        running = self.get_field_mapping()["execute_status"][1]
        for row, record in enumerate(self.current_page_records):
            if record.get("execute_status") == 1:
                label = self.table.cellWidget(row, status_column)
                if label is not None:
                    label.setText(running)
        if self._located_batch_id is not None and self.current_page_records:
            self._highlight_located_row()

    def init_project_options(self):
        records = self.project_dao.get_all()
        return [(record.get("name"), record.get("id")) for record in records]

# # 重写菜单创建方法，添加自定义选项
# def create_context_menu(self):
#     # 创建菜单
#     menu = self.set_menu_style(QMenu(self))
#     # 添加分隔符，区分原有选项和自定义选项
#     # menu.addSeparator()
#     # 添加自定义菜单选项
#     self.force_stop_action = menu.addAction("强制停止")
#     # self.config_task_nodes_action = menu.addAction("启用")
#     return menu
#
# # 重写动作处理方法，处理自定义选项的逻辑
# def handle_menu_action(self, action, row):
#     # 处理子类自定义的菜单动作
#     if action == self.force_stop_action:
#         self.task_manager.force_stop_batch(row.get("id"))
