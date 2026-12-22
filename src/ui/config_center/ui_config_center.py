from typing import List

from src.frame.base.ui.base_ui import TabWidgetInfo, BaseTabWidget
from src.ui.config_center.ui_node import NodePage
from src.ui.config_center.ui_project import ProjectPage
from src.ui.config_center.ui_quick_create import QuickCreatePage
from src.ui.config_center.ui_global_settings import GlobalSettingsPage
from src.ui.config_center.ui_template_manager import TemplateManagerPage
from src.ui.widgets.desktop_style import TABS, use_theme


class ConfigCenterWidget(BaseTabWidget):
    def __init__(self):
        self.tab_quick_create = QuickCreatePage()
        self.tab_create_task = TemplateManagerPage()
        self.tab_node_page = NodePage()
        self.tab_project_page = ProjectPage()
        self.tab_data_dict_page = GlobalSettingsPage()
        super().__init__()
        use_theme(self.tab_widget, TABS)
        self.tab_widget.currentChanged.connect(self.refresh_active_page)

    def refresh_active_page(self,index):
        page = self.tab_widget.widget(index)
        if page is self.tab_quick_create:
            page.refresh_templates()
        elif page is self.tab_create_task:
            page.async_refresh_table()

    def add_tab_widgets(self) -> List[TabWidgetInfo]:
        return [TabWidgetInfo("快速创建", self.tab_quick_create),
                TabWidgetInfo("任务模板", self.tab_create_task),
                TabWidgetInfo("节点列表", self.tab_node_page),
                TabWidgetInfo("项目列表", self.tab_project_page),
                TabWidgetInfo("全局设置", self.tab_data_dict_page),
                ]
