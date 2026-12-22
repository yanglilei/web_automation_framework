"""通过模板加载临时平台插件，验证单个用户的重登和终止路径。"""
import asyncio
import logging
import os
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest

from src.frame.task import Task


LOGIN = '''
from src.frame.base import BaseLoginTaskNode

class Login(BaseLoginTaskNode):
    async def do_login(self):
        assert len(self.get_windows()) == 1
        assert self.get_current_page().url == self.login_url
        assert self.get_prev_output() == {}
        assert not self._task.context
        self.context.events.append("login")
        if self.context.events.count("login") == self.context.fail_login:
            return False, "认证失败"
        return True, ""
'''

ENTER = '''
from src.frame.base import BaseEnterCourseTaskNode
from src.frame.common.exceptions import SessionExpiredException

class Enter(BaseEnterCourseTaskNode):
    async def prepare_before_first_enter_course(self):
        self.context.events.append("enter")
        assert not hasattr(self, "previous_course_page")
        return True, ""

    async def handle_after_course_finished(self):
        raise AssertionError("重登后仍在使用切课标志")

    async def enter_course(self):
        self.previous_course_page = await self.context.new_page()
        self._task.context["old_page"] = self.previous_course_page
        if self.context.actions[0] == "enter_expired":
            self.context.actions.pop(0)
            raise SessionExpiredException("进入时过期")
        if self.context.actions[0] == "legacy":
            self.context.actions.pop(0)
            return False, "旧插件会话失效"
        if self.context.actions[0] == "done":
            return False, "已完成"
        self.set_output_data("course_page", self.previous_course_page)
        return True, "待完成课程"
'''

MONITOR = '''
from src.frame.base import BaseMonitorCourseTaskNode
from src.frame.common.exceptions import LoginElsewhereException, SessionExpiredException

class Monitor(BaseMonitorCourseTaskNode):
    async def single_poll_monitor(self):
        self.context.events.append("monitor")
        assert not self.get_prev_output()["course_page"].is_closed()
        self.set_output_data("is_need_switch_course", True)
        action = self.context.actions.pop(0)
        if action == "all_closed":
            for page in self.get_windows():
                await page.close()
        if action == "elsewhere":
            raise LoginElsewhereException("旧插件会话失效：账号已在别处登录")
        raise SessionExpiredException("监听时过期")
'''


def make_config(directory, limit, enabled, target):
    configs = []
    for node_id, (name, source, successor) in enumerate([
        ("login", LOGIN, 2), ("enter_course", ENTER, 3), ("monitor", MONITOR, 2)
    ], start=1):
        path = directory / (name + ".py")
        path.write_text(source, encoding="utf8")
        params = {"login_url": "data:text/html,LocalLogin"} if node_id == 1 else {
            "is_support_relogin": enabled, "relogin_node_id": target
        }
        configs.append(dict(node_id=node_id, name=name, type=name, next_node_id=successor,
                            component_path=str(path), node_params=params))
    rules = {"relogin_trigger_errors": ["旧插件会话失效"]}
    if limit is not None:
        rules["max_task_relogin_times"] = limit
    return dict(batch_info={"global_config": {}}, task_tmpl={"id": 1, "start_node_id": 1},
                task_nodes=configs, task_tmpl_config={"relogin_config": rules})


class LocalContext:
    def __init__(self):
        self.pages = []

    async def new_page(self):
        page = Mock()
        page.is_closed.side_effect = lambda: page not in self.pages
        page.close = AsyncMock(side_effect=lambda: self.pages.remove(page))
        page.goto = AsyncMock(side_effect=lambda url, **_: setattr(page, "url", url))
        page.bring_to_front = AsyncMock()
        self.pages.append(page)
        return page


async def run_task(context, directory, actions, limit=3, enabled=True, target=1, fail_login=0):
    context.actions = list(actions)
    context.events = []
    context.fail_login = fail_login
    config = make_config(directory, limit, enabled, target)
    task = Task(context, ("example-user", "example-password"), config, logging.getLogger(__name__))
    return await task.run()


@pytest.mark.parametrize("actions,limit,success,events", [
    (["enter_expired", "monitor_expired", "done"], 2, True,
     "login enter login enter monitor login enter"),
    (["enter_expired", "monitor_expired", "enter_expired"], 2, False,
     "login enter login enter monitor login enter"),
    (["enter_expired"] * 4, None, False, "login enter login enter login enter login enter"),
    (["monitor_expired"], 0, False, "login enter monitor"),
    (["elsewhere"], 3, False, "login enter monitor"),
    (["legacy", "done"], 1, True, "login enter login enter"),
    (["all_closed", "done"], 1, True, "login enter monitor login enter"),
])
def test_relogin_paths(tmp_path, actions, limit, success, events, caplog):
    context = LocalContext()
    assert asyncio.run(run_task(context, tmp_path, actions, limit)) is success
    assert context.events == events.split()
    if actions[-1] == "elsewhere":
        assert "账号已在别处登录" in caplog.text
    elif not success:
        assert "重登次数已用尽" in caplog.text


@pytest.mark.parametrize("options,reason", [
    ({"enabled": False}, "未启用异常重登"),
    ({"target": 999}, "重登目标无效"),
    ({"target": 3}, "应为登录节点"),
    ({"fail_login": 1}, "认证失败"),
])
def test_terminal_failure(tmp_path, options, reason, caplog):
    context = LocalContext()
    assert not asyncio.run(run_task(context, tmp_path, ["enter_expired"], **options))
    assert context.events.count("login") == 1
    assert reason in caplog.text


def test_recovery_login_failure_stays_with_user(tmp_path, caplog):
    async def check():
        first, second = LocalContext(), LocalContext()
        for directory in ("first", "second"):
            (tmp_path / directory).mkdir()
        results = await asyncio.gather(
            run_task(first, tmp_path / "first", ["enter_expired"], fail_login=2),
            run_task(second, tmp_path / "second", ["enter_expired", "done"], limit=1),
        )
        assert results == [False, True]
        assert first.events == ["login", "enter", "login"]
        assert second.events == ["login", "enter", "login", "enter"]
    asyncio.run(check())
    assert "认证失败" in caplog.text


def test_relogin_in_browser(tmp_path):
    from playwright.async_api import async_playwright

    chrome = Path(os.environ.get("MONSTER_SMOKE_BROWSER") or
                  Path(__file__).resolve().parents[1] / "Chrome/Application/chrome.exe")
    if not chrome.is_file():
        pytest.skip("未安装项目浏览器")

    async def check():
        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch(executable_path=str(chrome), headless=True)
            try:
                context = await browser.new_context()
                await context.new_page()
                await context.new_page()
                assert await run_task(context, tmp_path, ["enter_expired", "all_closed", "done"])
                assert context.events == "login enter login enter monitor login enter".split()
            finally:
                await browser.close()

    asyncio.run(check())


def test_platform_logout_prompt_stops_before_continue():
    from components.monitor_course.study_enaea_monitor_course import StudyEnaeaMonitorCourse
    from src.frame.common.exceptions import LoginElsewhereException

    button = Mock(click=AsyncMock())
    message = Mock(text_content=AsyncMock(return_value="您的帐号已退出或已在其它地点登录"))
    node = StudyEnaeaMonitorCourse.__new__(StudyEnaeaMonitorCourse)
    node.get_elem_by_xpath = AsyncMock(side_effect=[button, message])
    with pytest.raises(LoginElsewhereException, match="其它地点登录"):
        asyncio.run(node.handle_alert())
    button.click.assert_not_awaited()
