from typing import List, Tuple, Dict, Callable

from PyQt5.QtWidgets import QMessageBox, QPushButton

from src.frame.base.ui.base_table_widget import BaseTableWidget, EditableField, BaseAsyncImportWorker, TableHeader, \
    QueryField
from src.frame.dao.db_manager import db
from src.frame.services.global_config_service import GlobalConfigService
from src.ui.widgets.config_dialog import open_config


class DataDictPage(BaseTableWidget):

    def __init__(self):
        self.dao = db.data_dict_dao
        self.service = GlobalConfigService(db)
        super().__init__(is_need_search=True)

    def add_widget_to_toolbar(self):
        button = QPushButton("全局参数表单")
        button.clicked.connect(self.edit_settings)
        return [button]

    def edit_settings(self):
        if open_config(self, self.service):
            self.async_refresh_table()

    def get_headers(self) -> List[TableHeader]:
        return [
            TableHeader('ID', 'id'),
            TableHeader('名称', 'name'),
            TableHeader('关键字', 'key'),
            TableHeader('值', 'value'),
            TableHeader('备注', 'remark'),
            TableHeader('更新时间', 'update_time'),
            TableHeader('创建时间', 'create_time')
        ]

    def get_records(self, condition: dict, page=1, page_size=0) -> Tuple[List[dict], int]:
        records, count = self.dao.business_page(page, page_size, condition.get("key"))
        for row in records:
            field = self.service.registry.get(row["key"])
            if field:
                row["name"] = field.label
        return records, count

    def get_update_callable(self) -> Callable:
        return self.service.update_by_id

    def get_delete_data_callable(self) -> Callable:
        return self.dao.delete_by_ids

    def get_add_one_callable(self) -> Callable:
        return self.service.add_one

    def _is_empty(self, val):
        return True if val is None or not str(val).strip() else False

    def prepare_for_add(self, data):
        # 示例：验证必填字段
        if (self._is_empty(data.get('key')) or self._is_empty(data.get('name')) or self._is_empty(data.get('value'))):
            QMessageBox.warning(self, "验证错误", "必要字段不能为空！")
            return False
        return True

    def batch_insert(self, data_list: List[Dict]):
        # 批量插入数据，没开通
        pass

    def get_edit_metadata(self) -> dict:
        return {"update_time": EditableField("update_time", "label"),
                "create_time": EditableField("create_time", "label")}

    def get_add_metadata(self) -> dict:
        metadata = self.get_edit_metadata()
        metadata.get("update_time").visible = False
        metadata.get("create_time").visible = False
        return metadata

    def validate_import_data(self, data):
        # 验证导入数据的有效性
        # return bool(data.get('product_name'))
        return True

    def create_bulk_importer(self) -> BaseAsyncImportWorker:
        pass
        # return AsyncImportWorker(self)

    def delete_all(self) -> Tuple[bool, str]:
        pass

    def get_query_fields(self) -> List[QueryField]:
        return [QueryField('text', '关键字', 'key')]
