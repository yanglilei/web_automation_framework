from typing import TYPE_CHECKING

from src._lazy_exports import resolve_export as _resolve_export

from .common import sys_runtime, release, release2, get_child_processes, get_processes_by_name

if TYPE_CHECKING:
    from . import playwright_stealth, validator_handler

_EXPORTS = {
    'Stealth': '.playwright_stealth',
    'AsyncWrappingContextManager': '.playwright_stealth',
    'SyncWrappingContextManager': '.playwright_stealth',
    'CaseInsensitiveDict': '.playwright_stealth',
    'CXImageValidatorHandler': '.validator_handler',
}
__all__ = ('sys_runtime', 'release', 'release2', 'get_child_processes', 'get_processes_by_name', *_EXPORTS)


def __getattr__(name):
    return _resolve_export(name, globals(), _EXPORTS)
