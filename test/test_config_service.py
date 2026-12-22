"""第二阶段配置服务与 Qt 公共控件。只在临时目录建库。"""
import sqlite3
from unittest.mock import patch

import pytest

with patch.object(sqlite3, "connect", side_effect=AssertionError("导入时不应连接业务库")):
    from src.frame.common.exceptions import BusinessException, ParamError
    from src.frame.config.config_definition import BATCH, DEFAULT, GLOBAL, NODE, TEMPLATE, ConfigDefinition
    from src.frame.config.config_registry import ConfigRegistry, REGISTRY
    from src.frame.config.config_resolver import ConfigResolver
    from src.frame.config.config_validator import convert, encode
    from src.frame.dao import base_db
    from src.frame.dao.db_manager import db
    from src.frame.dto.driver_config import DriverConfigFormatter
    from src.frame.services.global_config_service import GlobalConfigService
    from src.frame.task_batch_executor import TaskBatchExecutor


@pytest.fixture
def service(tmp_path, monkeypatch):
    monkeypatch.setattr(base_db, "DB_FILE_PATH", str(tmp_path / "config.db"))
    db.init_database()
    return GlobalConfigService(db)


def test_priority_sources_diff_and_isolation():
    resolver = ConfigResolver()
    layers = [{"poll_interval": "8", "custom": {"items": []}, "token": "hidden"},
              {"poll_interval": 6}, {"poll_interval": "4"}, {"poll_interval": 2}]
    for i, source in enumerate((DEFAULT, GLOBAL, TEMPLATE, NODE, BATCH)):
        result = resolver.resolve(*layers[:i])
        assert result.values["poll_interval"] == 10 - 2*i
        assert result.sources["poll_interval"] == source
        assert "token" not in result.values
    result.values["custom"]["items"].append(1)
    assert layers[0]["custom"]["items"] == []
    before = resolver.resolve({"headless_mode": "1", "custom": None})
    after = resolver.resolve(batch_config={"headless_mode": True, "new": 0, "poll_interval": 2})
    assert {c.key: c.action for c in before.diff(after)} == {
        "custom": "移除", "new": "新增", "poll_interval": "修改", "headless_mode": "来源变化"}
    with pytest.raises(BusinessException, match="节点"):
        resolver.resolve(node_config={"browser_type": "1"})


@pytest.mark.parametrize("template,batch,expected,source", [
    (0, {}, 7, GLOBAL), ("0", {}, 7, GLOBAL), (3, {}, 3, TEMPLATE),
    (3, {"default_login_interval": 0}, 0, BATCH)])
def test_login_legacy_mapping(template, batch, expected, source):
    result = ConfigResolver().resolve({"default_login_interval": "7"}, template_fields={
        "login_interval": template, "is_quit_browser_when_finished": 0}, batch_config=batch)
    assert result.sources["default_login_interval"] == source
    runtime = result.runtime()
    assert runtime["task_tmpl"]["is_quit_browser_when_finished"] == 0
    actual = TaskBatchExecutor.get_login_interval(None, {
        "task_tmpl": runtime["task_tmpl"], "batch_info": {"global_config": runtime["global_config"]}})
    assert actual == expected


def test_driver_and_node_formats():
    config = {"driver_config": {"headless_mode": True, "incognito_mode": 0},
              "headless_mode": "0", "browser_type": 1, "hook_port": 9333}
    driver = DriverConfigFormatter.format(config)
    assert (driver.browser_type, driver.headless_mode, driver.incognito_mode, driver.hook_port) == ("1", "0", "0", "9333")
    with pytest.raises(ParamError, match="hook_port"):
        DriverConfigFormatter.format({"hook_port": 65536})
    result = ConfigResolver().resolve(config, node_defaults={"interval": "2.75", "auto_commit": "0"},
                                      node_config={"interval": "1.5"}, batch_config={"headless_mode": True})
    runtime = result.runtime()
    assert runtime["node_params"] == {"interval": 1.5, "auto_commit": False}
    assert DriverConfigFormatter.format(runtime["global_config"]).headless_mode == "1"
    assert runtime["global_config"]["driver_config"]["headless_mode"] == 1


@pytest.mark.parametrize("key,bad", [
    ("headless_mode", "yes"), ("browser_type", "edge"), ("hook_port", -1),
    ("default_login_interval", True), ("default_login_interval", "1.5"), ("poll_interval", 0),
    ("interval", "NaN"), ("interval", "1.0001"), ("relogin_config", '{"a":1,"a":2}'),
    ("relogin_config", '{"count":NaN}'), ("relogin_config", "[]"),
    ("relogin_config", {"max_task_relogin_times": -1}), ("relogin_config", {"relogin_trigger_errors": "x"}),
])
def test_validation(key, bad):
    with pytest.raises(BusinessException, match=key):
        convert(REGISTRY.get(key), bad)


def test_registry_and_multiselect():
    multi = ConfigDefinition("tags", "标签", "业务", "multi", [], choices=(("a", "甲"), ("b", "乙")))
    registry = ConfigRegistry([multi])
    assert registry.categories(GLOBAL) == ("业务",)
    assert convert(multi, encode(multi, ["b"])) == ["b"]
    with pytest.raises(BusinessException):
        convert(multi, ["c"])
    with pytest.raises(ValueError):
        registry.register(multi)
    with pytest.raises(ValueError):
        registry.register(ConfigDefinition("token", "令牌", "业务", "text", ""))


def test_business_page_and_atomic_patch(service):
    system_id = service.dao.add_one({"key": "token", "name": "状态", "value": "secret"})
    custom_id = service.add_one({"key": "custom", "name": "定制", "value": "  001  "})
    for key in ["activate_status", "user_info_file_dir", "latest_data_file_dir_name"]:
        service.dao.add_one({"key": key, "name": key, "value": "state"})
    assert service.business_values() == {"custom": "  001  "}
    assert service.dao.business_page(1, 10)[1] == 1
    assert service.dao.business_page(1, 10, "token") == ([], 0)
    with pytest.raises(BusinessException):
        service.dao.delete_by_ids([system_id, custom_id])
    with pytest.raises(BusinessException):
        service.update_by_id(custom_id, {"key": " TOKEN "})
    with pytest.raises(BusinessException):
        service.add_one({"key": "headless_mode", "name": "x", "value": "2"})
    original = service.business_values()
    service.save_changes({"headless_mode": False}, original)
    with pytest.raises(BusinessException, match="其他窗口"):
        service.save_changes({"poll_interval": 9, "headless_mode": True}, original)
    assert service.business_values() == {"custom": "  001  ", "headless_mode": "0"}
    assert service.dao.get_by_id(system_id)["value"] == "secret"


@pytest.fixture
def template(service):
    t = db.task_tmpl_dao.add_one(dict(project_id=1, domain="mock", name="示例",
                                      business_type="learning", login_interval=6))
    node = db.node_dao.add_one(dict(code="n", name="监控", component_path="mock", type="monitor",
                                    node_params={"poll_interval": 4, "custom_key": "unchanged"}))
    db.task_tmpl_node_mapping_dao.update_by_task_tmpl_id(t, [
        {"node_id": node, "node_params": {"poll_interval": 3}}], start_node_id=node)
    db.task_tmpl_config_dao.save_task_tmpl_config(t, {"poll_interval": 5})
    service.save_changes({"poll_interval": 7}, {})
    return t, node


def test_preview_cannot_change_persistent_values(service, template):
    t, n = template
    result = service.preview(t, n, {"poll_interval": 1})
    assert result.source_name("poll_interval") == "本次批次"
    assert result.values["poll_interval"] == 1
    assert service.preview(t, n).values["poll_interval"] == 3
    assert service.preview(t, n).values["custom_key"] == "unchanged"
    assert service.preview(t).values["poll_interval"] == 5
    assert service.preview().values["poll_interval"] == 7


@pytest.fixture(scope="session")
def app():
    from PyQt5.QtWidgets import QApplication
    instance = QApplication.instance() or QApplication(["config-test", "-platform", "offscreen"])
    if not isinstance(instance, QApplication):
        pytest.skip("请在未创建 QCoreApplication 的独立进程执行 Qt 测试")
    return instance


def test_eight_field_types_and_validation(app):
    from src.ui.widgets.config_form import ConfigForm
    from PyQt5.QtCore import Qt
    from PyQt5.QtWidgets import QFileDialog, QPushButton
    multi = ConfigDefinition("tags", "标签", "业务", "multi", [], choices=(("a", "甲"), ("b", "乙")))
    registry = ConfigRegistry((*REGISTRY.fields(), multi))
    form = ConfigForm(ConfigResolver(registry).resolve(), BATCH)
    editors = {k: f.editor for k, f in form.fields.items()}
    assert form.changes() == {}
    editors["login_url"].setText("https://example.org")
    editors["interval"].setValue(1.125)
    editors["poll_interval"].setValue(12)
    editors["browser_type"].setCurrentIndex(1)
    editors["headless_mode"].click()
    editors["tags"].item(1).setCheckState(Qt.Checked)
    with patch.object(QFileDialog, "getOpenFileName", return_value=("D:/browser.exe", "")):
        form.fields["browser_exe_position"].findChild(QPushButton).click()
    editors["relogin_config"].setPlainText("{")
    with pytest.raises(BusinessException):
        form.changes()
    editors["relogin_config"].setPlainText('{"max_task_relogin_times": 2}')
    assert form.changes() == {"login_url": "https://example.org", "interval": 1.125, "poll_interval": 12,
                              "browser_type": "1", "headless_mode": False, "tags": ["b"],
                              "browser_exe_position": "D:/browser.exe", "relogin_config": {"max_task_relogin_times": 2}}
    form.undo["poll_interval"].click()
    assert "poll_interval" not in form.changes()
    form.close()


def test_dialog_confirm_cancel_and_preview(app, service, template):
    from PyQt5.QtWidgets import QMessageBox
    from src.ui.widgets.config_dialog import ConfigDialog
    dialog = ConfigDialog(service)
    dialog.form.fields["headless_mode"].editor.click()
    with patch.object(QMessageBox, "exec_", return_value=QMessageBox.Cancel):
        dialog.save()
    assert service.business_values() == {"poll_interval": "7"}
    with patch.object(QMessageBox, "exec_", return_value=QMessageBox.Save):
        dialog.save()
    assert service.business_values() == {"poll_interval": "7", "headless_mode": "0"}
    t, n = template
    preview = ConfigDialog(service, template_id=t, node_id=n)
    assert preview.form.sources["poll_interval"].text() == "节点"
    assert preview.form.sources["default_login_interval"].text() == "模板"
    assert preview.form.sources["headless_mode"].text() == "全局"
    preview.form.fields["poll_interval"].editor.setValue(15)
    assert not hasattr(preview, "save_button")
    preview.close()
    assert service.preview(t, n).values["poll_interval"] == 3
