import logging
import threading

from src.frame.common.qt_log_redirector import LOG
from src.frame.dao.action_dao import ActionDAO
from src.frame.dao.node_dao import NodeDAO
from src.frame.common.decorator.singleton import singleton
from src.frame.dao import base_db
from src.frame.dao.base_db import BaseDB
from src.frame.dao.migrations import migrate
from src.frame.dao.data_dict_dao import DataDictDAO
from src.frame.dao.project_dao import ProjectDAO
from src.frame.dao.scheduled_task_dao import ScheduledTaskDAO
from src.frame.dao.task_batch_dao import TaskBatchDAO
from src.frame.dao.task_tmpl_dao import TaskTmplDAO
from src.frame.dao.task_node_mapping_dao import TaskTmplNodeMappingDAO
from src.frame.dao.task_tmpl_config_dao import TaskTmplConfigDAO
from typing import Dict, Any, List


@singleton
class DBManager(BaseDB):
    """业务聚合层：封装跨表核心业务，上层PyQt仅需调用此类"""
    def __init__(self, logger=logging):
        self.node_dao = NodeDAO(logger, initialize=False)
        self.project_dao = ProjectDAO(logger, initialize=False)
        self.task_tmpl_dao = TaskTmplDAO(logger, initialize=False)
        self.task_tmpl_node_mapping_dao = TaskTmplNodeMappingDAO(logger, initialize=False)
        self.task_tmpl_config_dao = TaskTmplConfigDAO(logger, initialize=False)
        self.data_dict_dao = DataDictDAO(logger, initialize=False)
        self.task_batch_dao = TaskBatchDAO(logger, initialize=False)
        self.action_dao = ActionDAO(logger, initialize=False)
        self.scheduled_task_dao = ScheduledTaskDAO(logger, initialize=False)

        super().__init__(logger, initialize=False)
        self._init_lock = threading.Lock()
        self._initialized_path = None
        self._daos = (self.node_dao, self.project_dao, self.task_tmpl_dao, self.task_tmpl_node_mapping_dao,
                      self.task_tmpl_config_dao, self.data_dict_dao, self.task_batch_dao, self.action_dao,
                      self.scheduled_task_dao)
        for dao in self._daos:
            dao.before_connect = self._ensure_initialized

    def get_init_sql(self):
        return "\n".join(dao.get_init_sql().strip().rstrip(";") + ";" for dao in self._daos)

    def _ensure_initialized(self):
        # 脚本和后台线程首次访问时才升级，导入模块不连接业务库。
        if self._initialized_path != base_db.DB_FILE_PATH:
            self.init_database(force=False)

    def init_database(self, *, force=True):
        with self._init_lock:
            if not force and self._initialized_path == base_db.DB_FILE_PATH:
                return
            self._initialized_path = None
            with self.get_db_connection(write=True) as conn:
                migrate(conn, self.get_init_sql(), self.logger)
            self._initialized_path = base_db.DB_FILE_PATH

    # 核心跨表业务：合并节点固有参数+任务动态参数
    def get_merged_node_params(self, task_tmpl_id: str, node_id: str) -> Dict[str, Any]:
        native_params = self.node_dao.get_by_id(node_id).get("node_params", {})
        task_params = self.task_tmpl_node_mapping_dao.get_task_node_params(task_tmpl_id, node_id)
        return {**native_params, **task_params}

    def get_task_configured_nodes_detail(self, task_tmpl_id: int) -> List[Dict]:
        """与执行器共用节点关系和参数校验。"""
        return self.node_dao.get_by_task_tmpl_id(task_tmpl_id)


# 全局唯一数据管理器
db = DBManager(LOG)

if __name__ == '__main__':
    # logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
    # logger = logging.getLogger("BaseDB")
    # db_manager = DBManager(logging)
    # node_id = db_manager.node_dao.add_node({"code": "t0003", "name": "百度", "component_path": "baidu", "type": "task", "description": "百度", "node_params": {"a": 1, "b": 2}})
    # if not node_id:
    #     node_id = db_manager.node_dao.get_by_code("t0003")["id"]
    # task_tmpl_id = db_manager.task_tmpl_dao.add_task({"domain": "https://www.baidu.com", "business_type": "baidu", "name": "百度", "login_interval": 1, "is_quit_browser_when_finished": 0, "start_node_id": 1})
    # db_manager.task_tmpl_config_dao.save_task_config(task_tmpl_id, {"a": 1, "b": 2})
    # db_manager.task_node_dao.bind_task_node({"task_tmpl_id": task_tmpl_id, "node_id": node_id, "pre_node_id": "", "next_node_id": "", "node_params": {"a": 1, "b": 2}})

    task = db.task_tmpl_dao.get_by_id(1)
    print(task)
