"""任务模板管理页，复用现有表格的查询、分页和基本编辑。"""
from PyQt5.QtWidgets import (
    QAbstractItemView, QDialog, QHeaderView, QInputDialog, QMenu, QMessageBox, QPushButton, QVBoxLayout,
)

from src.frame.base.ui.base_table_widget import TableHeader,QueryField,EditableField
from src.frame.services.template_service import TemplateService
from src.ui.config_center.ui_task_tmpl import UITaskTmpl
from src.ui.config_center.ui_config_task_node import UIConfigTaskNodes
from src.ui.config_center.ui_template_defaults import TemplateDefaultsDialog
from src.ui.config_center.ui_global_settings import confirm_changes
from src.ui.widgets.desktop_style import style_table_filters


class TemplateManagerPage(UITaskTmpl):
    batch_delete_label=None

    def __init__(self):
        self.service=TemplateService()
        super().__init__()
        style_table_filters(self.query_widgets.values(), self.btn_query)
        self.status_mapping[2]="已归档"
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.Interactive)
        self.table.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.table.resizeColumnsToContents()
        initial_widths = {"id": 56, "project_name": 160, "name": 260, "start_node_name": 160}
        for index, column in enumerate(self._table_headers):
            if column.field_name in initial_widths:
                header.resizeSection(index, max(header.sectionSize(index), initial_widths[column.field_name]))

    def get_headers(self):
        headers=super().get_headers()
        headers.insert(1,TableHeader("收藏","favorite",is_add_visible=False,is_edit_visible=False))
        headers.append(TableHeader("起始节点","start_node_name",is_add_visible=False,is_edit_visible=False))
        for header in headers:
            if header.field_name in ("domain","login_interval","is_quit_browser_when_finished","start_node_id","create_time","update_time"):
                header.is_column_visible=False
        return headers

    def create_toolbar_layout(self):
        layout=super().create_toolbar_layout()
        for index in range(layout.count()):
            widget=layout.itemAt(index).widget()
            if isinstance(widget,QPushButton) and widget.text()=="新增记录":
                widget.setText("新增模板")
        return layout

    def get_records(self,condition,page=1,page_size=0):
        return self.service.list(condition,page,page_size)

    def get_query_fields(self):
        return [QueryField("select","业务类型","business_type",[(v,k) for k,v in self.business_type_mapping.items()],min_width=100),
                QueryField("select","状态","status",[("启用",1),("停用",0),("已归档",2)],min_width=100),
                QueryField("select","收藏","favorite",[("仅收藏",1)],min_width=100),
                QueryField("text","搜索","name",placeholder="模板名 / 项目 / 域名")]

    def get_edit_metadata(self):
        metadata=super().get_edit_metadata()
        metadata["status"]=EditableField("status","label")
        metadata["login_interval"]=EditableField("login_interval","label")
        metadata["is_quit_browser_when_finished"]=EditableField("is_quit_browser_when_finished","label")
        return metadata

    def get_add_metadata(self):
        # 新模板的运行参数使用默认值，创建后从默认参数面板编辑。
        metadata=self.get_edit_metadata()
        for key in ("status","login_interval","is_quit_browser_when_finished","update_time","create_time","start_node_id"):
            metadata[key].visible=False
        return metadata

    def prepare_for_add(self,data):
        data.setdefault("login_interval",0)
        data.setdefault("is_quit_browser_when_finished",0)
        return super().prepare_for_add(data)

    def get_add_one_callable(self):
        return self.service.create_draft

    def get_update_callable(self):
        return self.service.update_basic

    def add_widget_to_toolbar(self):
        flow=QPushButton("配置流程")
        flow.clicked.connect(lambda:self._single(self.open_flow))
        params=QPushButton("默认参数")
        params.clicked.connect(lambda:self._single(self.open_defaults))
        extra=QPushButton("模板操作")
        menu=QMenu(extra)
        menu.addAction("复制模板",lambda:self._single(self.copy_template))
        menu.addAction("收藏 / 取消收藏",lambda:self._single(self.toggle_favorite))
        menu.addSeparator()
        for title,status in (("启用选中模板",1),("停用选中模板",0),("归档选中模板",2)):
            action = menu.addAction(title)
            action.triggered.connect(lambda _checked, status=status: self.set_selected_status(status))
        extra.setMenu(menu)
        return [flow,params,extra]

    def _single(self,operation):
        selected=self.get_selected_rows()
        if len(selected)!=1:
            QMessageBox.warning(self,"提示","请选择一个模板")
            return
        operation(selected[0])

    def copy_template(self, row):
        try:
            template_id = row["id"]
            suggested_name = self.service.suggest_copy_name(template_id)
            name, ok = QInputDialog.getText(self, "复制模板", "新模板名称", text=suggested_name)
            if not ok:
                return
            # 接受建议名称时，在复制事务中重新分配，避免弹窗打开期间发生重名。
            new_id = self.service.copy(template_id, None if name.strip() == suggested_name else name)
            self.clear_selection()
            self.async_refresh_table()
            QMessageBox.information(self,"复制成功",f"已创建独立模板 ID {new_id}，状态为停用。配置完成后可启用。")
        except Exception as exc:
            QMessageBox.warning(self,"复制失败",str(exc))

    def toggle_favorite(self,row):
        try:
            self.service.toggle_favorite(row["id"])
            self.async_refresh_table()
        except Exception as exc:
            QMessageBox.warning(self,"收藏失败",str(exc))

    def set_selected_status(self,status):
        rows=self.get_selected_rows()
        if not rows:
            QMessageBox.warning(self,"提示","请勾选模板")
            return
        if status==2 and QMessageBox.question(self,"确认归档","归档后不再出现在新任务的模板选择器中，保留历史任务和模板配置。确定继续？")!=QMessageBox.Yes:
            return
        try:
            self.service.set_status([r["id"] for r in rows],status)
            self.clear_selection()
            self.async_refresh_table()
        except Exception as exc:
            QMessageBox.warning(self,"更新失败",str(exc))

    def open_defaults(self,row):
        try:
            dialog=TemplateDefaultsDialog(self.service,row["id"],self)
            if dialog.exec_()==QDialog.Accepted:
                self.async_refresh_table()
        except Exception as exc:
            if QMessageBox.question(self,"参数读取失败",f"{exc}\n是否查看原始模板参数并尝试修复？")!=QMessageBox.Yes:
                return
            try:
                raw=self.service.raw_config(row["id"])
                replacement,ok=QInputDialog.getMultiLineText(self,"修复原始模板参数","模板 JSON 对象",raw)
                if ok and confirm_changes(self,"确认修复","原值\n"+raw+"\n\n新值\n"+replacement):
                    self.service.repair_raw(row["id"],raw,replacement)
                    self.async_refresh_table()
            except Exception as repair_error:
                QMessageBox.warning(self,"修复失败",str(repair_error))

    def open_flow(self,row):
        from src.ui.config_center.ui_workflow_editor import WorkflowEditor
        try:
            editor=WorkflowEditor(row["id"],self)
            editor.exec_()
            editor.deleteLater()
            self.async_refresh_table()
        except Exception as exc:
            if QMessageBox.question(self,"打开流程失败",f"{exc}\n是否打开兼容列表以检查原配置？")==QMessageBox.Yes:
                self.open_legacy_flow(row)

    def open_legacy_flow(self,row):
        try:
            template=self.dao.get_by_id(row["id"])
            if not template:
                raise ValueError("模板已不存在")
            dialog=QDialog(self)
            dialog.setWindowTitle("配置流程 · "+template["name"])
            dialog.resize(1200,700)
            layout=QVBoxLayout(dialog)
            layout.addWidget(UIConfigTaskNodes(template["id"],template["start_node_id"]))
            dialog.exec_()
            self.async_refresh_table()
        except Exception as exc:
            QMessageBox.warning(self,"打开失败",str(exc))

    def create_context_menu(self):
        menu=super().create_context_menu()
        self.config_task_nodes_action.setText("配置流程")
        self.legacy_flow_action=menu.addAction("列表配置（兼容）")
        self.defaults_action=menu.addAction("编辑默认参数 / 查看差异")
        self.copy_action=menu.addAction("复制模板")
        self.favorite_action=menu.addAction("收藏 / 取消收藏")
        return menu

    def handle_menu_action(self,action,row):
        record=self._get_row_data(row)
        if not record:return
        if action==self.defaults_action:
            self.open_defaults(record)
        elif action==self.copy_action:
            self.copy_template(record)
        elif action==self.favorite_action:
            self.toggle_favorite(record)
        elif action==self.config_task_nodes_action:
            self.open_flow(record)
        elif action==self.legacy_flow_action:
            self.open_legacy_flow(record)
        else:
            super().handle_menu_action(action,row)
