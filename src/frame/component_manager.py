import hashlib
import importlib.util
import inspect
import logging
import os
import sys
import threading
import weakref
from dataclasses import dataclass
from pathlib import Path

from src.frame.common.decorator.singleton import singleton
from src.frame.compenent_dependency_manager import ComponentDependencyManager

logger = logging.getLogger(__name__)


def normalize_component_path(path: str) -> str:
    return os.path.normcase(str(Path(path).resolve()))


@dataclass(frozen=True)
class ComponentVersion:
    path: str
    digest: str
    node_class: type
    generation: int


def _release_module(name, module):
    if sys.modules.get(name) is module:
        sys.modules.pop(name, None)


@singleton
class GeneralComponentManager:
    """Publish a Python component only after its complete source and class are valid."""

    def __init__(self):
        self._lock = threading.RLock()
        self.component_map = {}
        self.dependency_manager = ComponentDependencyManager()
        self._generation = 0

    @staticmethod
    def _open_source(path):
        if os.name != "nt":
            return open(path, "rb")

        # Python's default Windows file handle can prevent an editor from atomically
        # replacing the source while the watcher is reading it.
        import msvcrt
        import pywintypes
        import win32con
        import win32file

        try:
            handle = win32file.CreateFile(
                path, win32con.GENERIC_READ,
                win32con.FILE_SHARE_READ | win32con.FILE_SHARE_WRITE | win32con.FILE_SHARE_DELETE,
                None, win32con.OPEN_EXISTING, win32con.FILE_ATTRIBUTE_NORMAL, None)
        except pywintypes.error as exc:
            raise OSError(f"无法读取组件文件：{path}") from exc
        try:
            fd = msvcrt.open_osfhandle(int(handle), os.O_RDONLY | os.O_BINARY)
        except Exception:
            handle.Close()
            raise
        handle.Detach()  # The descriptor owns the handle now.
        return os.fdopen(fd, "rb")

    @classmethod
    def _read_source(cls, path):
        path_before = os.stat(path)
        with cls._open_source(path) as source_file:
            before = os.fstat(source_file.fileno())
            source = source_file.read()
            after = os.fstat(source_file.fileno())
        current = os.stat(path)
        def identity(info):
            return info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns
        # Windows fstat and stat can report different file IDs or timestamp precision.
        if (identity(before) != identity(after) or identity(path_before) != identity(current)
                or len(source) != current.st_size):
            raise OSError(f"组件文件正在修改：{path}")
        return source

    def _load_version(self, path, base_cls, dependency_install_dir=None):
        source = self._read_source(path)
        digest = hashlib.sha256(source).hexdigest()
        key = (path, base_cls)
        current = self.component_map.get(key)
        if current is not None and current.digest == digest:
            return current

        # Third party dependency installation belongs to initial loading, never to a live update.
        if current is None and dependency_install_dir is not None:
            if not self.dependency_manager.handle_component_dependencies(path, dependency_install_dir):
                raise RuntimeError(f"组件{path}依赖处理失败，无法加载")

        self._generation += 1
        generation = self._generation
        path_hash = hashlib.sha256(path.encode("utf-8")).hexdigest()
        module_name = f"dynamic_component_{path_hash}_{generation}"
        spec = importlib.util.spec_from_file_location(module_name, path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[module_name] = module
        try:
            # Compile the exact bytes used for the digest, independent of timestamp-based .pyc files.
            exec(compile(source, path, "exec"), module.__dict__)
            matched = self._get_final_subclasses(module, base_cls)
            if len(matched) != 1:
                raise ValueError(f"Python组件{path}需要唯一的{base_cls.__name__}实现类，实际："
                                 f"{[cls.__name__ for cls in matched]}")
            if inspect.isabstract(matched[0]):
                raise TypeError(f"Python组件{path}的实现类 {matched[0].__name__} 仍包含抽象方法")
            version = ComponentVersion(path, digest, matched[0], generation)
        except BaseException:
            _release_module(module_name, module)
            raise

        # The task holds its active and pending versions. Retired modules remain available
        # while a task is still using the old class.
        weakref.finalize(version, _release_module, module_name, module)
        self.component_map[key] = version
        return version

    def load_version(self, component_path, base_cls, dependency_install_dir):
        path = normalize_component_path(component_path)
        if Path(path).suffix.lower() != ".py":
            raise ValueError(f"不支持的组件类型：{path}")
        with self._lock:
            try:
                return self._load_version(path, base_cls, dependency_install_dir)
            except Exception:
                current = self.component_map.get((path, base_cls))
                if current is None:
                    raise
                logger.exception("组件 %s 更新失败，继续使用版本 %s", path, current.digest[:12])
                return current

    def refresh_version(self, component_path, base_cls):
        """Validate a live update. Failures leave the previous published version untouched."""
        path = normalize_component_path(component_path)
        with self._lock:
            if (path, base_cls) not in self.component_map:
                raise RuntimeError(f"组件尚未加载：{path}")
            return self._load_version(path, base_cls)

    def _get_final_subclasses(self, module, base_cls):
        # Keep the existing rule that imported subclasses participate in disambiguation,
        # but aliases of the same class are a single candidate.
        candidates = set()
        for cls in vars(module).values():
            if isinstance(cls, type) and cls is not base_cls and issubclass(cls, base_cls):
                candidates.add(cls)
        return [cls for cls in candidates if not any(
            other is not cls and issubclass(other, cls) for other in candidates)]

    def load_component(self, component_path, base_cls, dependency_install_dir):
        return self.load_version(component_path, base_cls, dependency_install_dir).node_class


component_manager = GeneralComponentManager()
