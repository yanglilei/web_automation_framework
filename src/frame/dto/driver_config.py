from dataclasses import dataclass
from typing import Optional, Any, Dict

from src.frame.common.exceptions import BusinessException, ParamError
from src.frame.config.config_registry import DRIVER_KEYS, REGISTRY
from src.frame.config.config_resolver import driver_fields
from src.frame.config.config_validator import encode


@dataclass
class DriverConfig:
    # 浏览器可执行文件的位置，谷歌浏览器必须填写，edge浏览器可以不填写
    browser_exe_position: str = ""
    # hook端口
    hook_port: Optional[str] = None
    # 1-无界面；0-有界面
    headless_mode: str = "1"
    # 是否使用无痕模式。1-使用无痕模式；0-使用普通模式
    incognito_mode: str = "1"
    # 是否使用selenium-wire。1-使用selenium-wire；0-不使用selenium-wire
    is_selenium_wire: str = "0"
    # 浏览器类型。0：chrome；1：firefox
    browser_type: str = "0"
    # 驱动位置
    driver_path: str = ""


class DriverConfigFormatter:
    @classmethod
    def format(cls, driver_config: Dict[str, Any]) -> DriverConfig:
        """
        格式化驱动参数
        :param driver_config: 接收参数 browser_type/browser_exe_position/hook_port/headless_mode/incognito_mode/is_selenium_wire/driver_path
        :raise: ParamError
        :return:
        """
        try:
            supplied = driver_fields(driver_config or {})
            params = {}
            for key in DRIVER_KEYS:
                field = REGISTRY.get(key)
                raw = supplied.get(key, field.default)
                params[key] = encode(field, raw)
            params["driver_path"] = params["driver_path"].strip()
            params["hook_port"] = params["hook_port"] or None
            return DriverConfig(**params)
        except BusinessException as exc:
            raise ParamError(exc.error_desc) from exc
