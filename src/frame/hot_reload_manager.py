import atexit
import logging
import os
import queue
import threading
from collections import defaultdict

from watchdog.events import FileSystemEventHandler
from watchdog.observers import Observer

from src.frame.common.decorator.singleton import singleton
from src.frame.component_manager import component_manager, normalize_component_path
from src.frame.base.base_task_node import BasePYNode

logger = logging.getLogger("HotReloadManager")


class NodeFileChangeHandler(FileSystemEventHandler):
    """A directory watch forwards only file changes that can affect a registered path."""

    def __init__(self, on_change):
        self.on_change = on_change

    def on_any_event(self, event):
        if event.is_directory or event.event_type not in ("modified", "created", "moved", "deleted"):
            return
        self.on_change(event.src_path)
        if event.event_type == "moved":
            self.on_change(event.dest_path)


@singleton
class NodeHotReloadManager:
    """One observer, one watch per directory and multiple subscriptions per file."""

    DEBOUNCE_SECONDS = 0.25
    MAX_READ_RETRIES = 3

    def __init__(self):
        self._lock = threading.RLock()
        self.observer = None
        self._subscribers = defaultdict(dict)
        self._paths_by_subscription = {}
        self._watches = {}
        self._pending = {}
        self._last_notified = {}
        self._events = None
        self._event_thread = None
        self._handler = None
        atexit.register(self.stop)

    def watch_node_file(self, node_identifier, node_file_path, reload_callback):
        path = normalize_component_path(node_file_path)
        directory = os.path.dirname(path)
        with self._lock:
            if node_identifier in self._paths_by_subscription:
                self.unwatch_node_file(node_identifier)
            if self.observer is None:
                events = queue.SimpleQueue()
                self._events = events
                self._handler = NodeFileChangeHandler(events.put)
                self._event_thread = threading.Thread(target=self._consume_events, args=(events,), daemon=True)
                self._event_thread.start()
                self.observer = Observer()
                self.observer.start()
            if directory not in self._watches:
                self._watches[directory] = self.observer.schedule(self._handler, directory, recursive=False)
            self._subscribers[path][node_identifier] = reload_callback
            self._paths_by_subscription[node_identifier] = path
            # Recheck after subscribing: a write could have occurred since initial loading.
            if path not in self._pending:
                self._schedule(path)
        return node_identifier

    def _consume_events(self, events):
        # Watchdog holds its own lock when dispatching events. Queueing avoids taking
        # our subscription lock from that thread while another thread unschedules a watch.
        while True:
            filename = events.get()
            if filename is None:
                return
            try:
                path = normalize_component_path(filename)
                with self._lock:
                    if self._events is events and path in self._subscribers:
                        self._schedule(path)
            except Exception:
                logger.exception("组件文件事件处理失败：%s", filename)

    def _schedule(self, path, retries=0):
        old = self._pending.pop(path, None)
        if old is not None:
            old[0].cancel()
        marker = object()
        timer = threading.Timer(self.DEBOUNCE_SECONDS, self._refresh, (path, marker, retries))
        timer.daemon = True
        self._pending[path] = (timer, marker)
        timer.start()

    def _refresh(self, path, marker, retries):
        with self._lock:
            pending = self._pending.get(path)
            if pending is None or pending[1] is not marker:
                return
            self._pending.pop(path)
            if path not in self._subscribers:
                return
        try:
            version = component_manager.refresh_version(path, BasePYNode)
        except OSError:
            with self._lock:
                if path in self._subscribers and path not in self._pending and retries < self.MAX_READ_RETRIES:
                    self._schedule(path, retries + 1)
                    return
            logger.exception("组件暂时无法读取，保留原版本：%s", path)
            return
        except Exception:
            logger.exception("组件热加载校验失败，保留原版本：%s", path)
            return

        with self._lock:
            if path not in self._subscribers:
                return
            notified = self._last_notified.setdefault(path, {})
            callbacks = []
            for identifier, callback in self._subscribers[path].items():
                if notified.get(identifier, 0) < version.generation:
                    notified[identifier] = version.generation
                    callbacks.append(callback)
        for callback in callbacks:
            try:
                callback(path, version)
            except Exception:
                logger.exception("组件热加载通知失败：%s", path)

    def unwatch_node_file(self, node_identifier):
        with self._lock:
            path = self._paths_by_subscription.pop(node_identifier, None)
            if path is None:
                return
            self._subscribers[path].pop(node_identifier, None)
            self._last_notified.get(path, {}).pop(node_identifier, None)
            if self._subscribers[path]:
                return
            del self._subscribers[path]
            self._last_notified.pop(path, None)
            pending = self._pending.pop(path, None)
            if pending is not None:
                pending[0].cancel()
            directory = os.path.dirname(path)
            if not any(os.path.dirname(other) == directory for other in self._subscribers):
                self.observer.unschedule(self._watches.pop(directory))

    def stop(self):
        """Release directory watches and allow a subsequent subscription to restart the observer."""
        with self._lock:
            for timer, _ in self._pending.values():
                timer.cancel()
            self._pending.clear()
            self._subscribers.clear()
            self._paths_by_subscription.clear()
            self._watches.clear()
            self._last_notified.clear()
            observer, self.observer = self.observer, None
            events, self._events = self._events, None
            event_thread, self._event_thread = self._event_thread, None
            self._handler = None
        if observer is not None:
            observer.stop()
            observer.join()
        if events is not None:
            events.put(None)
            event_thread.join()
