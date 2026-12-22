"""
框架代码
"""
from typing import TYPE_CHECKING

from src._lazy_exports import resolve_export as _resolve_export

from .compenent_dependency_manager import ComponentDependencyManager
from .component_manager import component_manager

if TYPE_CHECKING:
    from . import hot_reload_manager, task, task_batch_executor, task_manager, task_scheduler

_EXPORTS = {
    'NodeFileChangeHandler': '.hot_reload_manager',
    'NodeHotReloadManager': '.hot_reload_manager',
    'Task': '.task',
    'TaskBatchExecutor': '.task_batch_executor',
    'TaskManager': '.task_manager',
    'TaskScheduler': '.task_scheduler',
}
__all__ = ('ComponentDependencyManager', 'component_manager', *_EXPORTS)


def __getattr__(name):
    return _resolve_export(name, globals(), _EXPORTS)
