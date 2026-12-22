from src.frame.common.decorator.singleton import singleton
from src.frame.common.qt_log_redirector import LOG
from src.frame.task_manager import TaskManager


@singleton
class SharedTaskManager(TaskManager):
    pass


def task_manager():
    return SharedTaskManager(LOG)
