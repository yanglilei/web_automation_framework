from typing import List

from src.frame.base.ui.base_ui import TabWidgetInfo, BaseTabWidget
from src.ui.running_center.ui_execute_task import UIExecuteTask
from src.ui.widgets.desktop_style import TABS, use_theme


class RunningCenterWidget(BaseTabWidget):
    def __init__(self):
        self.tab_execute_task = UIExecuteTask()
        # self.tab_log = LogPage()
        super().__init__()
        use_theme(self.tab_widget, TABS)
        self.tab_widget.setTabBarAutoHide(True)

    def add_tab_widgets(self) -> List[TabWidgetInfo]:
        return [TabWidgetInfo("执行任务", self.tab_execute_task),
                # TabWidgetInfo("运行日志", self.tab_log)
                ]

    def has_running_task(self) -> bool:
        return self.tab_execute_task.has_running_task()
