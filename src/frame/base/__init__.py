from typing import TYPE_CHECKING

from src._lazy_exports import resolve_export as _resolve_export

if TYPE_CHECKING:
    from . import base_login_node, base_enter_course_node, base_monitor_course_node, base_exam_node

import httpx
import tenacity

_EXPORTS = {
    'BaseLoginTaskNode': '.base_login_node',
    'BaseEnterCourseTaskNode': '.base_enter_course_node',
    'BaseMonitorCourseTaskNode': '.base_monitor_course_node',
    'BaseMCQExamTaskNode': '.base_exam_node',
}
__all__ = ('httpx', 'tenacity', *_EXPORTS)


def __getattr__(name):
    return _resolve_export(name, globals(), _EXPORTS)
