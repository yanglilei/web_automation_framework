from copy import deepcopy

from .config_definition import ALL_SCOPES, BATCH, KINDS, NODE, TEMPLATE, ConfigDefinition
from .config_validator import convert


# 应用内部状态通过 SysConfig 单独访问，未知业务键仍属于业务配置。
SYSTEM_KEYS = frozenset({"token", "activate_status", "user_info_file_dir", "latest_data_file_dir_name"})
DRIVER_KEYS = ("browser_type", "browser_exe_position", "headless_mode", "incognito_mode",
               "is_selenium_wire", "driver_path", "hook_port")


def is_system_key(key):
    return key.strip().lower() in SYSTEM_KEYS


def _validate_relogin(value):
    if not isinstance(value, dict):
        raise ValueError("需要 JSON 对象")
    count = value.get("max_task_relogin_times", 3)
    errors = value.get("relogin_trigger_errors", [])
    if type(count) is not int or count < 0:
        raise ValueError("最大重登次数必须为非负整数")
    if not isinstance(errors, list) or not all(isinstance(item, str) and item.strip() for item in errors):
        raise ValueError("重登关键词必须为非空文本组成的列表")


class ConfigRegistry:
    def __init__(self, definitions=()):
        self._fields = {}
        for field in definitions:
            self.register(field)

    def register(self, field: ConfigDefinition):
        if not field.key.strip() or field.key != field.key.strip() or is_system_key(field.key) or field.key in self._fields:
            raise ValueError(f"空白、重复或保留的参数名 {field.key}")
        if field.kind not in KINDS or not field.scopes or not set(field.scopes) <= set(ALL_SCOPES):
            raise ValueError(f"参数 {field.key} 类型或范围无效")
        if field.kind in ("choice", "multi") and (
                not field.choices or len({str(k) for k, _ in field.choices}) != len(field.choices)):
            raise ValueError(f"参数 {field.key} 缺少选项或选项重复")
        convert(field, field.default)
        self._fields[field.key] = deepcopy(field)

    def get(self, key):
        return self._fields.get(key)

    def fields(self, scope=None, category=None, *, common_only=False):
        return tuple(f for f in self._fields.values()
                     if (not scope or scope in f.scopes) and (not category or f.category == category)
                     and (not common_only or f.common))

    def categories(self, scope=None):
        return tuple(dict.fromkeys(f.category for f in self.fields(scope)))


F = ConfigDefinition
NODE_SCOPES = (NODE, BATCH)
TEMPLATE_SCOPES = (TEMPLATE, BATCH)
NODE_TYPE_PARAMETERS = {
    "login": ("login_url",),
    "exam": ("interval", "auto_commit", "is_test_mode"),
    "monitor": ("poll_interval", "max_poll_times"),
}


def node_type_parameters(node_type):
    """返回节点类型专属参数；公共参数由各配置入口按作用范围追加。"""
    return NODE_TYPE_PARAMETERS.get(node_type, ())


REGISTRY = ConfigRegistry((
    F("default_login_interval", "登录间隔", "登录设置", "integer", 8, unit="秒", common=True,
      description="相邻用户启动登录的时间间隔。旧模板中的 0 表示继承全局设置。"),
    F("browser_type", "浏览器类型", "浏览器设置", "choice", "0",
      choices=(("0", "Chromium"), ("1", "Firefox")), common=True),
    F("browser_exe_position", "浏览器程序路径", "浏览器设置", "file", "",
      description="选择浏览器可执行文件。留空沿用程序的浏览器查找规则。"),
    F("headless_mode", "无头模式", "浏览器设置", "switch", True, common=True,
      description="开启后在后台运行，不显示浏览器窗口。"),
    F("incognito_mode", "无痕模式", "浏览器设置", "switch", True, common=True),
    F("is_selenium_wire", "使用 Selenium Wire", "浏览器设置", "switch", False,
      description="旧版驱动兼容参数。"),
    F("driver_path", "驱动程序路径", "浏览器设置", "file", ""),
    F("hook_port", "调试端口", "浏览器设置", "integer", None, optional=True, minimum=1, maximum=65535),
    F("is_quit_browser_when_finished", "结束后关闭浏览器", "任务运行", "switch", False,
      TEMPLATE_SCOPES, common=True),
    F("poll_interval", "轮询间隔", "任务运行", "integer", 10, ALL_SCOPES, unit="秒", minimum=1,
      description="监控节点检查学习进度的时间间隔。"),
    F("max_poll_times", "最大轮询次数", "任务运行", "integer", -1, ALL_SCOPES, minimum=-1,
      description="填写 -1 表示不限制次数。"),
    F("relogin_config", "重登规则", "登录设置", "json", {}, TEMPLATE_SCOPES,
      validator=_validate_relogin,
      description="可设置 max_task_relogin_times 和 relogin_trigger_errors。"),
    F("login_url", "登录地址", "节点参数", "text", "", NODE_SCOPES),
    F("interval", "答题间隔", "节点参数", "decimal", 0.0, NODE_SCOPES, unit="秒"),
    F("is_test_mode", "测试模式", "节点参数", "switch", False, NODE_SCOPES),
    F("auto_commit", "自动提交", "节点参数", "switch", False, NODE_SCOPES),
    F("is_support_hot_reload", "热加载", "节点参数", "switch", False, NODE_SCOPES),
    F("is_support_relogin", "异常重登", "节点参数", "switch", False, NODE_SCOPES),
    F("relogin_node_id", "重登目标节点", "节点参数", "integer", None, NODE_SCOPES,
      minimum=1, optional=True),
))
