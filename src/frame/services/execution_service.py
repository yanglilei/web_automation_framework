from src.frame.common.decorator.singleton import singleton
from src.frame.common.qt_log_redirector import LOG

_manager = None


@singleton
def task_manager():
    from src.frame.task_manager import TaskManager

    global _manager
    _manager = TaskManager(LOG)
    return _manager


def has_running_task() -> bool:
    return _manager is not None and _manager.is_running
