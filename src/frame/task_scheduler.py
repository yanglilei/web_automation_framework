import threading
from typing import Dict, Optional, Tuple

from src.frame.base.base_task_node import BaseNode
from src.frame.common.constants import ControlCommand
from src.frame.task import Task


class TaskScheduler:
    """任务调度器核心类"""
    _lock = threading.Lock()

    def __init__(self, logger):
        self.tasks: Dict[str, Task] = {}  # 全局任务注册表：{task_uuid: task}
        self.node_index: Dict[Tuple[str, int], BaseNode] = {}  # 节点索引表：{(task_uuid, node_id): node}
        self.logger = logger  # 日志实例

    def submit_task(self, task: Task) -> bool:
        """提交任务到调度器，同时构建节点索引"""
        with self._lock:
            if task.task_uuid in self.tasks:
                self.logger.info(f"[调度器] 任务已存在：{task.task_uuid}")
                return False
            self.tasks[task.task_uuid] = task
        self.logger.info(f"[调度器] 任务提交成功：{task.task_uuid}")
        return True

    async def start_task(self, task_uuid: str) -> bool:
        """启动任务（异步执行，不阻塞主线程）"""
        if task_uuid not in self.tasks:
            self.logger.info(f"[调度器] 启动失败，任务不存在：{task_uuid}")
            return False
        return await self.tasks[task_uuid].run()

    def remove_task(self, task: Task):
        if not task:
            return
        with self._lock:
            removed = self.tasks.pop(task.task_uuid, None)
        if removed is not None:
            self.logger.info(f"[调度器] 移除任务成功：{task.task_uuid}")

    def get_target_node(self, task_uuid: str, node_id: Optional[int] = None) -> Optional[BaseNode]:
        """寻址目标节点（核心方法）：支持任务级/节点级寻址"""
        with self._lock:
            if task_uuid not in self.tasks:
                self.logger.info(f"[调度器] 任务不存在：{task_uuid}")
                return None
            # 节点级精准寻址
            if node_id and (task_uuid, node_id) in self.node_index:
                return self.node_index[(task_uuid, node_id)]
            # 任务级寻址：返回当前执行节点
            task = self.tasks[task_uuid]
            if task.current_node_id:
                return task.get_node(task.current_node_id)
        return None

    def _dispatch(self, command, batch_no, task_uuid, reason):
        with self._lock:
            tasks = list(self.tasks.values())
        for task in tasks:
            if task_uuid and task.task_uuid != task_uuid:
                continue
            if not task_uuid and batch_no and task.batch_no != batch_no:
                continue
            task.request_control(command, reason)

    def terminate_task(self, batch_no: str = "", task_uuid: str = "", reason="手动强制停止"):
        self._dispatch(ControlCommand.TERMINATE, batch_no, task_uuid, reason)

    def pause_task(self, batch_no: str = "", task_uuid: str = "", reason=""):
        self._dispatch(ControlCommand.PAUSE, batch_no, task_uuid, reason)

    def resume_task(self, batch_no: str = "", task_uuid: str = "", reason=""):
        self._dispatch(ControlCommand.RESUME, batch_no, task_uuid, reason)
