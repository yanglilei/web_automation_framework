from typing import List, Tuple, Dict, Callable

from PyQt5.QtGui import QColor
from PyQt5.QtWidgets import QWidget, QPushButton, QMessageBox

from src.frame.base.ui.base_table_widget import BaseTableWidget, EditableField, BaseAsyncImportWorker, TableHeader
from src.frame.common.exceptions import BusinessException
from src.frame.dao.base_db import config_object
from src.frame.dao.db_manager import db
from src.frame.services.global_config_service import GlobalConfigService
from src.ui.widgets.config_dialog import open_config


class UITaskNodeMapping(BaseTableWidget):
    batch_delete_label = "从模板移除"
    batch_delete_prompt = ("确定从当前模板移除选中的 {count} 个节点吗？节点库中的定义会保留。"
                           "\n若移除起始节点，将清空起点及指向该起点的连线，并停用指向它的重登规则。"
                           "运行前请重新配置起点。")

    def __init__(self, task_tmpl_id: int, start_node_id: int):
        self.node_dao = db.node_dao
        self.task_tmpl_id = task_tmpl_id  # 任务模板ID
        self.start_node_id = start_node_id  # 起始节点ID
        self.task_node_mapping_dao = db.task_tmpl_node_mapping_dao  # 任务节点映射dao
        self.task_dao = db.task_tmpl_dao  # 任务dao
        self.start_node_background_color = QColor(255, 220, 220)
        super().__init__(is_support_import=False, is_need_search=False,
                         is_support_add=False, is_support_clear_all=False)

    def get_headers(self) -> List[TableHeader]:
        return [
            TableHeader('记录ID', 'id'),
            TableHeader('节点ID', 'node_id'),
            TableHeader('下一个节点ID', 'next_node_id'),
            TableHeader('上一个节点ID', 'pre_node_id'),
            TableHeader('节点名称', 'name'),
            TableHeader('任务参数', 'bind_node_params'),
            TableHeader('节点参数', 'native_node_params')
        ]

    def get_edit_metadata(self) -> dict:
        return {"node_id": EditableField("node_id", "label"),
                "name": EditableField("name", "label"),
                "bind_node_params": EditableField("bind_node_params", "textedit"),
                "native_node_params": EditableField("native_node_params", "textedit", readonly=True)
                }

    def render_table(self, status, msg, table_data):
        super().render_table(status, msg, table_data)
        if not status:
            return
        for row, record in enumerate(self.current_page_records):
            if record["node_id"] == self.start_node_id:
                self.set_row_background(row, self.start_node_background_color)
            if record.get("param_error"):
                item = self.table.item(row, 1)
                item.setToolTip(record["param_error"])
                item.setForeground(QColor("#b42318"))

    def get_records(self, condition: dict, page=1, page_size=0) -> Tuple[List[dict], int]:
        self.start_node_id = db.task_tmpl_dao.get_by_id(self.task_tmpl_id)["start_node_id"]
        nodes = self.node_dao.get_by_task_tmpl_id(self.task_tmpl_id, raw=True)
        for node in nodes:
            for key in ("pre_node_id", "next_node_id"):
                if node[key] is None:
                    node[key] = ""
            for key, label in (("bind_node_params", "任务参数"), ("native_node_params", "节点参数")):
                try:
                    config_object(node[key], label)
                except BusinessException as exc:
                    node["param_error"] = exc.error_desc
        return nodes, len(nodes)

    def get_add_one_callable(self) -> Callable:
        pass

    def prepare_for_update(self, record_id, update_data) -> bool:
        try:
            config_object(update_data.get("bind_node_params"), "任务参数")
        except BusinessException as exc:
            QMessageBox.warning(self, "验证错误", exc.error_desc)
            return False
        return True

    def get_update_callable(self) -> Callable:
        return self.task_node_mapping_dao.update_by_id

    def get_delete_data_callable(self) -> Callable:
        return self.task_node_mapping_dao.delete_by_ids

    def _is_empty(self, val):
        return True if val is None or not str(val).strip() else False

    def add_widget_to_toolbar(self) -> List[QWidget]:
        btn_save = QPushButton("设置起始节点")
        btn_save.clicked.connect(self.set_start_node)
        preview = QPushButton("预览参数")
        preview.clicked.connect(self.preview_config)
        return [btn_save, preview]

    def preview_config(self):
        selected = self.get_selected_rows()
        if len(selected) != 1:
            QMessageBox.warning(self, "预览参数", "请勾选一个已配置的节点")
            return
        open_config(self, GlobalConfigService(), template_id=self.task_tmpl_id, node_id=selected[0]["node_id"])

    def set_start_node(self):
        selected = self.get_selected_rows()
        if len(selected) != 1:
            QMessageBox.warning(self, "提示", "请仅选择一个起始节点！")
            return
        node_id = selected[0]["node_id"]
        try:
            self.task_dao.update_start_node_id(self.task_tmpl_id, node_id)
        except Exception as exc:
            QMessageBox.warning(self, "提示", f"设置起始节点失败：{exc}")
            return
        self.start_node_id = node_id
        self.async_refresh_table()
        QMessageBox.information(self, "提示", "设置起始节点成功！")

    def prepare_for_add(self, data):
        # 示例：验证必填字段
        # if (self._is_empty(data.get('name')) or self._is_empty(data.get('component_path'))
        #         or self._is_empty(data.get('code')) or self._is_empty(
        #             data.get('type'))):
        #     QMessageBox.warning(self, "验证错误", "必要字段不能为空！")
        #     return False
        return True

    def batch_insert(self, data_list: List[Dict]):
        # 批量插入数据，没开通
        pass

    def get_edit_field_attributes(self, field_name: str):
        return [
            EditableField("node_id", "label"),
            EditableField("name", "label"),
            EditableField("native_node_params", "textedit", readonly=True),
            EditableField("bind_node_params", "textedit"),
            EditableField("update_time", "label"),
            EditableField("create_time", "label"), ]

    def validate_import_data(self, data):
        # 验证导入数据的有效性
        # return bool(data.get('product_name'))
        return True

    def create_bulk_importer(self) -> BaseAsyncImportWorker:
        pass

    def delete_all(self):
        pass
