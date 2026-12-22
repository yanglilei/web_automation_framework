"""节点库参数表单的回显、切换和保存回归。"""
from unittest.mock import Mock, patch

import pytest
from PyQt5.QtWidgets import QApplication, QDialog, QMessageBox

from src.frame.common.exceptions import BusinessException
from src.frame.dao import base_db
from src.frame.dao.db_manager import db
from src.ui.widgets.node_params_editor import NodeParamsEditor


@pytest.fixture(scope="module")
def app():
    instance = QApplication.instance() or QApplication(["node-params-test", "-platform", "offscreen"])
    if not isinstance(instance, QApplication):
        pytest.skip("需要独立的 Qt 图形测试进程")
    return instance


def test_optional_fields_and_round_trip(app):
    original = {"login_url": "", "zero": 0, "enabled": False, "empty": "", "none": None,
                "course_info": {"items": [1, False, None]}, "interval": "1.25"}
    editor = NodeParamsEditor("login", original)
    assert editor.value() == original
    editor.fixed["login_url"].editor.editor.editor.setText("https://example.com")
    assert editor.value()["login_url"] == "https://example.com"
    editor.fixed["login_url"].editor.editor.editor.clear()
    assert "login_url" not in editor.value()
    assert editor.set_node_type("exam")
    assert set(editor.fixed) == {"interval", "auto_commit", "is_test_mode"}
    assert editor.value()["interval"] == "1.25"
    editor.fixed["auto_commit"].enabled.setChecked(True)
    assert editor.value()["auto_commit"] is False
    expected = editor.value()
    editor.toggle_mode()
    assert editor.stack.currentIndex() == 1
    editor.toggle_mode()
    assert editor.value() == expected


def test_custom_types_and_invalid_json(app):
    editor = NodeParamsEditor("score", "")
    assert editor.value() == {}
    editor._add_row("timeout", "")
    row, name, field = editor.custom[0]
    field.types.setCurrentIndex(field.types.findData("integer"))
    field.editor.setText("30")
    assert editor.value() == {"timeout": 30}
    editor._add_row("timeout", False)
    with pytest.raises(BusinessException):
        editor.value()
    editor._delete_row(editor.custom[-1])
    editor.toggle_mode()
    editor.raw.setPlainText('{"x": 1, "x": 2}')
    editor.toggle_mode()
    assert editor.stack.currentIndex() == 1
    assert "\"x\": 2" in editor.raw.toPlainText()
    with pytest.raises(BusinessException):
        editor.value()
    editor.raw.setPlainText('{"timeout": 12, "nested": [true, null, {}]}')
    editor.toggle_mode()
    assert editor.value() == {"timeout": 12, "nested": [True, None, {}]}
    broken = NodeParamsEditor("login", "{")
    assert broken.stack.currentIndex() == 1
    broken.raw.setPlainText("{}")
    broken.toggle_mode()
    assert broken.value() == {}


def test_node_page_add_and_edit_use_visual_parameters(app, tmp_path, monkeypatch):
    from src.frame.base.ui.base_table_widget import BaseTableWidget
    from src.ui.config_center.ui_node import NodePage

    monkeypatch.setattr(base_db, "DB_FILE_PATH", str(tmp_path / "node-params.db"))
    db.init_database()
    with patch.object(BaseTableWidget, "first_load_data"), patch.object(QDialog, "exec_"), \
            patch.object(QMessageBox, "warning") as warning:
        page = NodePage()
        page.do_add_one = Mock()
        page.render_add_dialog(page.get_add_metadata())
        fields = page.add_fields
        for key, value in {"name": "测试登录", "code": "test", "component_path": "mock"}.items():
            fields[key].widget.setText(value)
        editor = fields["node_params"].widget
        assert "login_url" in editor.fixed
        editor._add_row("nested", {"items": [False, 0]})
        page.save_add_record()
        warning.assert_not_called()
        data = page.do_add_one.call_args.args[0]
        node_id = db.node_dao.add_one(data)
        assert db.node_dao.get_by_id(node_id)["node_params"] == {"nested": {"items": [False, 0]}}

        page.do_update = Mock()
        page.render_edit_dialog(0, db.node_dao.get_by_id(node_id), page.get_edit_metadata())
        fields = page.edit_fields
        editor = fields["node_params"].widget
        fields["type"].widget.setCurrentIndex(fields["type"].widget.findData("monitor"))
        assert set(editor.fixed) == {"poll_interval", "max_poll_times"}
        editor.fixed["poll_interval"].editor.editor.editor.setValue(15)
        page.save_edited_data(node_id)
        warning.assert_not_called()
        record_id, changes = page.do_update.call_args.args
        db.node_dao.update_by_id(record_id, changes)
        assert db.node_dao.get_by_id(node_id)["node_params"] == {
            "nested": {"items": [False, 0]}, "poll_interval": 15}
        page.close()
