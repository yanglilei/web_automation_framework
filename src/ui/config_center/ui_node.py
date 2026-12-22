import json
from typing import List, Tuple, Dict, Callable

from PyQt5.QtCore import QSignalBlocker, pyqtSignal
from PyQt5.QtWidgets import QMessageBox, QWidget, QPushButton

from src.frame.base.ui.base_table_widget import BaseTableWidget, EditableField, BaseAsyncImportWorker, TableHeader, \
    QueryField
from src.frame.common.exceptions import BusinessException
from src.frame.dao.base_db import config_object
from src.frame.dao.db_manager import db
from src.ui.widgets.desktop_style import style_table_filters
from src.ui.widgets.node_params_editor import NodeParamsEditor


class AsyncImportWorker(BaseAsyncImportWorker):
    def __init__(self, dao):
        super().__init__()
        self.dao = dao

    def bulk_insert(self, data_list):
        """执行批量插入"""
        try:
            # 通过table_widget访问DAO
            self.dao.batch_add(data_list)
        except Exception as e:
            error_msg = f"批量插入失败: {str(e)}"
            self.error.emit(error_msg, 0)
            raise  # 向上抛出以停止导入流程

    def validate_row(self, data):
        """基础数据验证（可扩展）"""
        return True


class NodePage(BaseTableWidget):
    def __init__(self):
        self.node_dao = db.node_dao
        self.node_type_mapping = {"login": "登录", "enter_course": "进入课程", "monitor": "监视学习",
                                  "score": "查询成绩",
                                  "choose_course": "选课", "exam": "考试", "upload": "上传作业", "download": "下载证书",
                                  "collect": "采集信息"}
        self.status_mapping = {0: "停用", 1: "启用"}
        super().__init__(is_support_import=False, is_need_search=True,
                         is_support_add=True, is_support_clear_all=False)
        style_table_filters(self.query_widgets.values(), self.btn_query)

    def get_headers(self) -> List[TableHeader]:
        return [
            TableHeader('ID', 'id'),
            TableHeader('节点名称', 'name'),
            TableHeader('编号', 'code'),
            TableHeader('组件路径', 'component_path'),
            TableHeader('类型', 'type'),
            TableHeader('节点参数', 'node_params'),
            TableHeader('描述', 'description'),
            TableHeader('状态', 'status'),
            TableHeader('更新时间', 'update_time'),
            TableHeader('创建时间', 'create_time')
        ]

    def get_records(self, condition: dict, page=1, page_size=0) -> Tuple[List[dict], int]:
        if page_size > 0:
            return self.node_dao.get_page_data(page, page_size, condition.get("type"), condition.get("name"),
                                               condition.get("code"))
        else:
            records = self.node_dao.get_all()
            return records, len(records)

    def get_add_one_callable(self) -> Callable:
        return self.node_dao.add_one

    def get_update_callable(self) -> Callable:
        return self.node_dao.update_by_id

    def get_delete_data_callable(self) -> Callable:
        return self.node_dao.delete_by_ids

    def _is_empty(self, val):
        return True if val is None or not str(val).strip() else False

    def _validate_node_params(self, node_params) -> bool:
        try:
            config_object(node_params, "节点参数")
            return True
        except BusinessException:
            return False

    def prepare_for_add(self, data):
        # 示例：验证必填字段
        if (self._is_empty(data.get('name')) or self._is_empty(data.get('component_path'))
                or self._is_empty(data.get('code')) or self._is_empty(
                    data.get('type'))):
            QMessageBox.warning(self, "验证错误", "必要字段不能为空！")
            return False

        if not self._validate_node_params(data.get("node_params")):
            QMessageBox.warning(self, "验证错误", "节点参数格式错误！必须为JSON格式！")
            return False
        return True

    def prepare_for_update(self, record_id, update_data) -> bool:
        return self.prepare_for_add(update_data)

    def batch_insert(self, data_list: List[Dict]):
        # 批量插入数据，没开通
        pass
        # self.node_dao.batch_add(data_list)

    def get_edit_metadata(self) -> dict:
        return {"type":
                    EditableField("type", "select", [(value, key) for key, value in self.node_type_mapping.items()]),
                "status": EditableField("status", "hide"),
                "node_params": EditableField("node_params", "node_params"),
                "update_time": EditableField("update_time", "label"),
                "create_time": EditableField("create_time", "label"), }

    def get_add_metadata(self) -> dict:
        metadata = self.get_edit_metadata()
        metadata.get("update_time").visible = False
        metadata.get("create_time").visible = False
        return metadata

    def _create_add_widget_with_metadata(self, field_name, value, metadata):
        if field_name == "node_params":
            return self._params_field(metadata, value, self.add_fields["type"].widget)
        return super()._create_add_widget_with_metadata(field_name, value, metadata)

    def _create_edit_widget_with_metadata(self, field_name, value, metadata):
        if field_name == "node_params":
            return self._params_field(metadata, value, self.edit_fields["type"].widget)
        return super()._create_edit_widget_with_metadata(field_name, value, metadata)

    def render_edit_dialog(self, row, row_data, metadata):
        if isinstance(row_data.get("node_params"), dict):
            row_data = dict(row_data, node_params=json.dumps(row_data["node_params"], ensure_ascii=False))
        super().render_edit_dialog(row, row_data, metadata)

    @staticmethod
    def _params_field(metadata, value, type_combo):
        field = metadata["node_params"]
        editor = NodeParamsEditor(type_combo.currentData(), value)
        field.widget = editor
        field.value_getter = editor.value

        def type_changed():
            if not editor.set_node_type(type_combo.currentData()):
                with QSignalBlocker(type_combo):
                    type_combo.setCurrentIndex(type_combo.findData(editor.node_type))

        type_combo.currentIndexChanged.connect(type_changed)
        return field

    def validate_import_data(self, data):
        # 验证导入数据的有效性
        # return bool(data.get('product_name'))
        return True

    def create_bulk_importer(self) -> BaseAsyncImportWorker:
        return AsyncImportWorker(self)

    def delete_all(self):
        pass

    def get_field_mapping(self) -> Dict:
        return {
            "type": self.node_type_mapping,
            "status": self.status_mapping
        }

    def get_query_fields(self) -> List[QueryField]:
        return [
            QueryField('select', '类型', 'type', [(value, key) for key, value in self.node_type_mapping.items()], None),
            QueryField('text', '节点名称', 'name'),
            QueryField('text', '编号', 'code')
            ]


class UINodeInTaskConfigPage(NodePage):
    batch_delete_label = None
    # 完成了选择节点的信号
    chosen_node_signal = pyqtSignal()
    # 选择的节点发生了变化，发送信号，外部接收信号，刷新任务配置页面
    node_selection_changed_signal = pyqtSignal(list)

    def __init__(self, task_tmpl_id: int):
        self.task_node_mapping_dao = db.task_tmpl_node_mapping_dao
        self.task_dao = db.task_tmpl_dao
        self.task_tmpl_id = task_tmpl_id
        super().__init__()

    def get_headers(self) -> List[TableHeader]:
        return [
            TableHeader('ID', 'id'),
            TableHeader('节点名称', 'name'),
            TableHeader('编号', 'code'),
            TableHeader('组件路径', 'component_path'),
            TableHeader('类型', 'type'),
            TableHeader('节点参数', 'node_params'),
            TableHeader('描述', 'description'),
            TableHeader('状态', 'status'),
        ]

    def update_selection(self, state: int, row: int):
        super().update_selection(state, row)
        self.node_selection_changed_signal.emit(self.get_selected_rows())

    def add_widget_to_toolbar(self) -> List[QWidget]:
        btn_save = QPushButton("添加所选节点")
        btn_save.setToolTip("只添加选中的节点。移除请在左侧已配置节点中操作。")
        btn_save.clicked.connect(self.save_task_config)
        return [btn_save]

    def save_task_config(self):
        nodes = [{"node_id": row["id"]} for row in self.get_selected_rows()]
        if not nodes:
            QMessageBox.warning(self, "提示", "请先勾选需要添加的节点")
            return
        try:
            self.task_node_mapping_dao.update_by_task_tmpl_id(self.task_tmpl_id, nodes)
        except BusinessException as exc:
            QMessageBox.warning(self, "配置节点失败", exc.error_desc)
            return
        except Exception as exc:
            QMessageBox.warning(self, "配置节点失败", str(exc))
            return
        self.clear_selection()
        self.chosen_node_signal.emit()
        QMessageBox.information(self, "提示", "已添加所选节点，原有配置已保留")

    def get_query_fields(self) -> List[QueryField]:
        return [QueryField('text', '名称', 'name'), QueryField('select', '类型', 'type', [(value, key) for key, value in self.node_type_mapping.items()])]
