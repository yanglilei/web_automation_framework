import asyncio
import logging
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from src.frame.base.base_task_node import BasePYNode
from src.frame.common.constants import ControlCommand, NodeState
from src.frame.component_manager import component_manager
from src.frame.hot_reload_manager import NodeHotReloadManager
from src.frame.task import Task

LOGGER = logging.getLogger(__name__)


class Context:
    def __init__(self):
        self.pages = []
        self.events = []
        self.poll_started = threading.Event()
        self.release_poll = threading.Event()
        self.update_received = threading.Event()


def config(path, nodes=None):
    return {"batch_info": {"global_config": {}, "user_mode": 0},
            "task_tmpl": {"id": 1, "start_node_id": 1},
            "task_nodes": nodes or [node(1, path, None, "monitor")],
            "task_tmpl_config": {}}


def node(node_id, path, successor, kind="collect", enabled=True):
    return {"node_id": node_id, "name": str(node_id), "type": kind, "next_node_id": successor,
            "component_path": str(path), "node_params": {"is_support_hot_reload": enabled, "poll_interval": 60}}


OLD = '''
import asyncio
from src.frame.base import BaseMonitorCourseTaskNode

class Monitor(BaseMonitorCourseTaskNode):
    def wake_for_hot_reload(self):
        self.context.update_received.set()
        super().wake_for_hot_reload()

    async def single_poll_monitor(self):
        self.context.events.append("old-start")
        self.context.poll_started.set()
        await asyncio.to_thread(self.context.release_poll.wait, 10)
        self.context.events.append("old-end")

    async def clean_up(self):
        await asyncio.sleep(0)
        self.context.events.append("old-clean")
        await super().clean_up()

    def send_node_output(self):
        self.context.events.append("old-output")
'''

NEW = '''
from src.frame.base import BaseMonitorCourseTaskNode

class Monitor(BaseMonitorCourseTaskNode):
    def set_up(self):
        super().set_up()
        self.new_field = "new"

    async def single_poll_monitor(self):
        assert self.new_field == "new"
        assert self.command_registry[next(key for key in self.command_registry if key.name == "TERMINATE")].__self__ is self
        assert not self.terminate_event.is_set()
        self.context.events.append("new-poll")
        self.terminate("course complete")

    def send_node_output(self):
        self.context.events.append("new-output")
'''


@pytest.fixture(autouse=True)
def release_observer():
    yield
    NodeHotReloadManager().stop()


def write(path, source):
    path.write_text(source, encoding="utf-8")


def test_component_cache_is_validated_and_uses_source_bytes(tmp_path):
    path = tmp_path / "plugin.py"
    source = "from src.frame.base.base_task_node import BasePYNode\nclass Plugin(BasePYNode):\n    async def execute(self, context): return 1\n"
    write(path, source)
    mtime = 1700000000.1
    os.utime(path, (mtime, mtime))
    first = component_manager.load_version(str(path), BasePYNode, str(tmp_path))
    assert component_manager.load_version(str(path), BasePYNode, str(tmp_path)) is first
    write(path, source.replace("return 1", "return 2"))
    os.utime(path, (mtime + .1, mtime + .1))
    second = component_manager.refresh_version(str(path), BasePYNode)
    assert second.digest != first.digest
    assert asyncio.run(second.node_class.execute(None, None)) == 2
    assert asyncio.run(first.node_class.execute(None, None)) == 1
    write(path, source + "\nclass Other(BasePYNode):\n    async def execute(self, context): return 3\n")
    for _ in range(2):
        with pytest.raises(ValueError):
            component_manager.refresh_version(str(path), BasePYNode)
        assert component_manager.load_version(str(path), BasePYNode, str(tmp_path)) is second
    write(path, "this is invalid python !")
    with pytest.raises(SyntaxError):
        component_manager.refresh_version(str(path), BasePYNode)
    write(path, source.replace("return 1", "return 4"))
    assert asyncio.run(component_manager.refresh_version(str(path), BasePYNode).node_class.execute(None, None)) == 4


def test_live_update_multibatch_atomic_replace_finishes_current_poll(tmp_path):
    path = tmp_path / "monitor.py"
    write(path, OLD)
    first, second = Context(), Context()

    def run(ctx, name):
        task = Task(ctx, (name, "pwd"), config(path), LOGGER)
        return asyncio.run(asyncio.wait_for(task.run(), 12))

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(run, first, "first"), pool.submit(run, second, "second")]
            assert first.poll_started.wait(5) and second.poll_started.wait(5)
            write(path, "invalid syntax !")
            # A later atomic rename must still be observed after a rejected candidate.
            replacement = tmp_path / "replacement.tmp"
            write(replacement, NEW)
            deadline = time.monotonic() + 2
            while True:
                try:
                    os.replace(replacement, path)
                    break
                except PermissionError:
                    if time.monotonic() >= deadline:
                        raise
                    time.sleep(.02)
            assert first.update_received.wait(5) and second.update_received.wait(5)
            assert first.events == second.events == ["old-start"]
            first.release_poll.set()
            second.release_poll.set()
            assert all(f.result(8) for f in futures)
    finally:
        first.release_poll.set()
        second.release_poll.set()
    expected = ["old-start", "old-end", "old-clean", "new-poll", "new-output"]
    assert first.events == second.events == expected
    manager = NodeHotReloadManager()
    assert not manager._subscribers and not manager._watches
    # A task submitted after both prior event loops closed must receive notifications too.
    write(path, OLD)
    third = Context()
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(run, third, "third")
        try:
            assert third.poll_started.wait(5)
            write(path, NEW)
            assert third.update_received.wait(5)
        finally:
            third.release_poll.set()
        assert future.result(8)
    assert third.events == expected


def test_inactive_nodes_sharing_path_switch_once_and_keep_output(tmp_path):
    first_path, shared = tmp_path / "first.py", tmp_path / "shared.py"
    write(first_path, '''
import asyncio
from src.frame.base.base_task_node import BasePYNode
class First(BasePYNode):
    async def execute(self, context):
        self.context.events.append("first")
        self.context.poll_started.set()
        await asyncio.to_thread(self.context.release_poll.wait, 5)
        self.pack_result(value="original")
        return True
''')
    shared_source = '''
from src.frame.base.base_task_node import BasePYNode
class Shared(BasePYNode):
    async def execute(self, context):
        assert self.get_prev_output()["value"] == "original"
        self.context.events.append((self.node_id, "OLD"))
        self.pack_result(value="original")
        return True
'''
    write(shared, shared_source)
    ctx = Context()
    async def run():
        task = Task(ctx, ("u", "pwd"), config(first_path, [node(1, first_path, 2), node(2, shared, 3), node(3, shared, None)]), LOGGER)
        running = asyncio.create_task(task.run())
        assert await asyncio.to_thread(ctx.poll_started.wait, 5)
        write(shared, shared_source.replace("OLD", "NEW"))
        version = component_manager.refresh_version(str(shared), BasePYNode)
        task.hot_reload(str(shared), version)
        ctx.release_poll.set()
        assert await running
    asyncio.run(run())
    assert ctx.events == ["first", (2, "NEW"), (3, "NEW")]


def test_pause_resume_and_stop_during_pending_update(tmp_path):
    path = tmp_path / "monitor.py"
    write(path, OLD)
    async def run(stop):
        ctx = Context()
        task = Task(ctx, ("u", "p"), config(path), LOGGER)
        running = asyncio.create_task(task.run())
        assert await asyncio.to_thread(ctx.poll_started.wait, 5)
        task.request_control(ControlCommand.PAUSE, "pause")
        await asyncio.sleep(.05)
        assert task.get_node(1).state == NodeState.PAUSED
        write(path, NEW)
        task.hot_reload(str(path), component_manager.refresh_version(str(path), BasePYNode))
        ctx.release_poll.set()
        await asyncio.sleep(.1)
        assert ctx.events == ["old-start", "old-end"]
        task.request_control(ControlCommand.TERMINATE if stop else ControlCommand.RESUME, "control")
        assert await asyncio.wait_for(running, 5)
        if stop:
            assert "new-poll" not in ctx.events
        else:
            assert ctx.events == ["old-start", "old-end", "old-clean", "new-poll", "new-output"]
    asyncio.run(run(False))
    write(path, OLD)
    asyncio.run(run(True))


def test_constructor_failure_leaves_old_monitor_running(tmp_path):
    path = tmp_path / "monitor.py"
    write(path, OLD)
    bad = NEW.replace('self.new_field = "new"', 'raise RuntimeError("invalid constructor")')
    async def run():
        ctx = Context()
        task = Task(ctx, ("u", "p"), config(path), LOGGER)
        running = asyncio.create_task(task.run())
        assert await asyncio.to_thread(ctx.poll_started.wait, 5)
        old = task.get_node(1)
        write(path, bad)
        task.hot_reload(str(path), component_manager.refresh_version(str(path), BasePYNode))
        ctx.release_poll.set()
        await asyncio.sleep(.15)
        assert task.get_node(1) is old
        assert "old-clean" not in ctx.events
        write(path, NEW)
        task.hot_reload(str(path), component_manager.refresh_version(str(path), BasePYNode))
        assert await asyncio.wait_for(running, 5)
        assert ctx.events.count("old-clean") == 1
        assert ctx.events[-2:] == ["new-poll", "new-output"]
    asyncio.run(run())


def test_dependency_conflict_and_frozen_install_are_reported(tmp_path, monkeypatch):
    import sys
    from types import SimpleNamespace
    from unittest.mock import Mock
    from src.frame import compenent_dependency_manager as dependencies

    manager = dependencies.ComponentDependencyManager()
    monkeypatch.setattr(dependencies, "distribution", lambda _: SimpleNamespace(version="1.0"))
    install = Mock()
    monkeypatch.setattr(manager, "install_dependency", install)
    write(tmp_path / "requirements.txt", "example==2.0\n")
    assert not manager.handle_component_dependencies(str(tmp_path / "plugin.py"), str(tmp_path))
    install.assert_not_called()
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    with pytest.raises(RuntimeError, match="发布版缺少依赖"):
        dependencies.ComponentDependencyManager.install_dependency("example==2.0", str(tmp_path))
