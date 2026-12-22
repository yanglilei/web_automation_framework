from typing import List

from PyQt5.QtWidgets import QVBoxLayout, QWidget

from src.frame.base.ui.base_ui import TabWidgetInfo, BaseTabWidget
from src.ui.config_center.ui_quick_create import QuickCreatePage
from src.ui.widgets.desktop_style import TABS, use_theme


class ConfigCenterWidget(BaseTabWidget):
    def __init__(self):
        self.tab_quick_create = QuickCreatePage()
        self.tab_create_task = None
        self.tab_node_page = None
        self.tab_project_page = None
        self.tab_data_dict_page = None
        super().__init__()
        use_theme(self.tab_widget, TABS)
        self.tab_widget.currentChanged.connect(self.refresh_active_page)

    def refresh_active_page(self, index):
        if index < 0:
            return
        if index == 0:
            self.tab_quick_create.refresh_templates()
            return

        slot = self.tab_widget.widget(index)
        if slot.layout() is None:
            page = self._create_page(index)
            layout = QVBoxLayout(slot)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.addWidget(page)
        elif index == 1:
            self.tab_create_task.async_refresh_table()

    def _create_page(self, index):
        if index == 1:
            from src.ui.config_center.ui_template_manager import TemplateManagerPage

            self.tab_create_task = TemplateManagerPage()
            return self.tab_create_task
        if index == 2:
            from src.ui.config_center.ui_node import NodePage

            self.tab_node_page = NodePage()
            return self.tab_node_page
        if index == 3:
            from src.ui.config_center.ui_project import ProjectPage

            self.tab_project_page = ProjectPage()
            return self.tab_project_page

        from src.ui.config_center.ui_global_settings import GlobalSettingsPage

        self.tab_data_dict_page = GlobalSettingsPage()
        return self.tab_data_dict_page

    def add_tab_widgets(self) -> List[TabWidgetInfo]:
        return [TabWidgetInfo("快速创建", self.tab_quick_create),
                TabWidgetInfo("任务模板", QWidget()),
                TabWidgetInfo("节点列表", QWidget()),
                TabWidgetInfo("项目列表", QWidget()),
                TabWidgetInfo("全局设置", QWidget()),
                ]
