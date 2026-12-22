import json
import logging
import sqlite3
from abc import abstractmethod
from contextlib import contextmanager
from pathlib import Path
from typing import Dict, Any

from src.frame.common.exceptions import BusinessException
from src.utils.sys_path_utils import SysPathUtils


from PyQt5.QtCore import QThread, pyqtSignal

class DBThread(QThread):
    result_signal = pyqtSignal(dict)
    error_signal = pyqtSignal(str)

    def __init__(self, func, *args):
        super().__init__()
        self.func = func
        self.args = args

    def run(self):
        try:
            res = self.func(*self.args)
            self.result_signal.emit(res)
        except Exception as e:
            self.error_signal.emit(str(e))


data_dir = Path(SysPathUtils.get_data_file_dir())

DB_FILE_PATH = str(data_dir.joinpath("frame_config.db"))
# logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
# logger = logging.getLogger("BaseDB")
SQLITE_CONNECT_ARGS = {"check_same_thread": False}


class BaseDB:
    def __init__(self, logger=logging, *, initialize=True):
        """实例化时自动初始化数据库（建表+建索引+建触发器）"""
        self.logger = logger
        self.before_connect = None
        if initialize:
            self.init_database()

    def init_database(self) -> None:
        """初始化数据库：执行建表、索引、触发器SQL，首次运行自动执行"""
        with self.get_db_connection() as conn:
            cursor = conn.cursor()
            # 读取并执行修正后的完整建表SQL
            init_sql = self.get_init_sql()
            cursor.executescript(init_sql)
        self.logger.info("数据库初始化完成：表、索引、触发器已创建/更新")

    @abstractmethod
    def get_init_sql(self):
        pass

    @contextmanager
    def get_db_connection(self, *, write=False):
        conn = None
        try:
            if self.before_connect is not None:
                self.before_connect()
            Path(DB_FILE_PATH).parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(DB_FILE_PATH, **SQLITE_CONNECT_ARGS)
            # 新版批次写入协议。旧程序的连接没有此函数，不能误执行快照批次。
            conn.create_function("monster_snapshot_writer", 0, lambda: 1)
            conn.execute("PRAGMA foreign_keys = ON")
            conn.row_factory = sqlite3.Row
            if write:
                conn.execute("BEGIN IMMEDIATE")
            yield conn
            conn.commit()
        except Exception as e:
            if conn: conn.rollback()
            if isinstance(e, sqlite3.Error):
                self.logger.error(f"数据库错误：{e}")
            raise
        finally:
            if conn: conn.close()

    @staticmethod
    def json_serialize(data: Any) -> str:
        return json.dumps(data, ensure_ascii=False, indent=0)

    @staticmethod
    def json_deserialize(data_str: str, field="配置") -> Any:
        if data_str is None or data_str == "":
            return {}
        try:
            return json.loads(data_str)
        except (ValueError, TypeError) as exc:
            raise BusinessException(f"{field} 不是有效的 JSON，请检查原始记录") from exc

    def dict_from_row(self, row: sqlite3.Row) -> Dict[str, Any]:
        return dict(row) if row else {}


def _unique_fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("重复字段")
        result[key] = value
    return result


def config_object(value, field):
    """空白兼容旧版未填写的可选参数，其余必须是完整的 JSON 对象。"""
    if value is None or (isinstance(value, str) and not value.strip()):
        return {}
    try:
        if isinstance(value, str):
            value = json.loads(value, object_pairs_hook=_unique_fields)
        if not isinstance(value, dict):
            raise ValueError("需要 JSON 对象")
        json.dumps(value, allow_nan=False)
        return value
    except (TypeError, ValueError) as exc:
        raise BusinessException(f"{field} 必须为有效的 JSON 对象，不能有重复字段或无效数值") from exc
