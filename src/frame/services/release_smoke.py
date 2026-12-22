"""发布自检：临时数据库、实际程序入口和本地页面组件。"""
from contextlib import closing
import json
import os
import sqlite3
import sys
import tempfile
import time
import traceback
from pathlib import Path


FIXTURE = '''
from pathlib import Path
from src.frame.base import BaseMonitorCourseTaskNode

class LocalSmokeNode(BaseMonitorCourseTaskNode):
    async def single_poll_monitor(self):
        page=self.get_current_page()
        await page.set_content("<html><head><title>monster release</title></head><body>local</body></html>")
        assert await page.title()=="monster release"
        assert self.node_config["node_params"]["poll_interval"]==3
        Path(self.node_config["node_params"]["smoke_marker"]).write_text("old",encoding="utf8")
'''

UPDATED_FIXTURE = FIXTURE.replace('write_text("old",encoding="utf8")',
                                  'write_text("new",encoding="utf8")\n        self.terminate("热加载自检完成")')
UPGRADE_COMPONENT = Path('components/others/release_upgrade_probe.py')
UPGRADE_TEMPLATE = 'EXE 替换验收模板'
UPGRADE_FIXTURE = UPDATED_FIXTURE.replace('热加载自检完成', '已安装插件自检完成')


def _verify_upgrade_fixture(root, database_path):
    component = root / UPGRADE_COMPONENT
    if component.read_text(encoding='utf-8') != UPGRADE_FIXTURE:
        raise RuntimeError('已有安装目录的升级测试插件不匹配')
    uri = Path(database_path).resolve().as_uri() + '?mode=ro'
    with closing(sqlite3.connect(uri, uri=True)) as conn:
        template = conn.execute('SELECT 1 FROM tb_task_tmpl WHERE name=?', (UPGRADE_TEMPLATE,)).fetchone()
    if not template:
        raise RuntimeError('原配置库缺少升级测试模板')


def run(report_path):
    os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
    from PyQt5.QtWidgets import QApplication
    from src.frame.dao import base_db, migrations
    from src.frame.dao.db_manager import db
    from src.frame.common.activate_manager import ActivationManager
    from src.frame.common.qt_log_redirector import LOG
    from src.frame.services.batch_service import BatchService
    from src.frame.services.execution_service import task_manager
    from src.frame.services.workflow_service import WorkflowService
    from src.frame.dao.async_db_task_scheduler import AsyncTaskScheduler
    import src.frame.task as task_module
    from src.utils.sys_path_utils import SysPathUtils
    from src.ui.config_center.ui_config_center import ConfigCenterWidget
    from src.ui.config_center.ui_workflow_editor import WorkflowEditor

    app=QApplication.instance() or QApplication(["release-smoke"])
    result={"task_module":str(task_module.__file__),"frozen":bool(getattr(sys,"frozen",False)),
            "schema":len(migrations.MIGRATIONS),"checks":[],"ok":False}
    old_path=base_db.DB_FILE_PATH
    manager=None
    widget=None
    editor=None
    try:
        installed_probe = os.environ.get('MONSTER_SMOKE_INSTALLED_LAYOUT') == '1'
        if installed_probe:
            _verify_upgrade_fixture(Path(SysPathUtils.get_root_dir()), old_path)
            result['checks'].append('保留原配置库和外置插件')
        with tempfile.TemporaryDirectory(prefix="monster-smoke-") as temp:
            base_db.DB_FILE_PATH=str(Path(temp)/"smoke.db")
            try:
                db.init_database()
                ActivationManager(is_need_verify=False)
                p=db.project_dao.add_one({"name":"本地自检","remark":""})
                t=db.task_tmpl_dao.add_one(dict(project_id=p,domain="local",name="发布自检",
                                              business_type="learning",login_interval=0,is_quit_browser_when_finished=1))
                marker=Path(temp)/"result.txt"
                if installed_probe:
                    component = UPGRADE_COMPONENT
                else:
                    component=Path(temp)/"local_smoke_node.py"
                    component.write_text(FIXTURE,encoding="utf8")
                n=db.node_dao.add_one(dict(code="smoke",name="本地页面",type="monitor",component_path=str(component)))
                db.task_tmpl_node_mapping_dao.update_by_task_tmpl_id(t,[{"node_id":n,"node_params":{
                    "poll_interval":3,"smoke_marker":str(marker), "is_support_hot_reload":not installed_probe}}],start_node_id=n)
                service=WorkflowService()
                workflow=service.load(t)
                service.save(workflow,workflow.initial)
                widget=ConfigCenterWidget()
                widget.resize(1000,680)
                widget.show()
                editor=WorkflowEditor(t)
                editor.show()
                app.processEvents()
                if editor.state.start_node_id!=n or widget.tab_quick_create.templates.findData(t)<0:
                    raise RuntimeError("配置中心或流程图加载失败")
                editor.close()
                widget.close()
                result["checks"].append("配置中心与流程编辑器")
                browser=Path(os.environ.get("MONSTER_SMOKE_BROWSER") or
                             str(Path(SysPathUtils.get_root_dir())/"Chrome/Application/chrome.exe"))
                if not browser.is_file():
                    raise RuntimeError("自检浏览器文件不存在")
                batch_id=BatchService().create(t,2,[{"username":"local-test","password":"synthetic"}],
                    overrides={"browser_exe_position":str(browser),"headless_mode":True,"incognito_mode":True,
                               "default_login_interval":0})
                manager=task_manager()
                manager.start_ids([batch_id])
                deadline=time.monotonic()+60
                updated=False
                while time.monotonic()<deadline:
                    app.processEvents()
                    if not installed_probe and not updated and marker.is_file() and marker.read_text(encoding="utf8")=="old":
                        replacement=component.with_suffix(".tmp")
                        replacement.write_text(UPDATED_FIXTURE,encoding="utf8")
                        try:
                            replacement.replace(component)
                        except PermissionError:
                            # Windows can temporarily reject replacing an open target.
                            pass
                        else:
                            updated=True
                    if not manager._executors_snapshot():
                        break
                    time.sleep(.03)
                batch=db.task_batch_dao.get_by_id(batch_id)
                if manager._executors_snapshot():
                    raise RuntimeError("浏览器或执行器释放超时")
                if (batch["execute_status"]!=2 or batch["success_user"]!=1 or batch["fail_user"]
                        or (not installed_probe and not updated)
                        or not marker.is_file() or marker.read_text(encoding="utf8")!="new"):
                    raise RuntimeError(f"本地执行失败，状态={batch['execute_status']} 成功={batch['success_user']} 失败={batch['fail_user']}")
                plugin_check = '直接使用安装目录下的相对路径插件' if installed_probe else '监控插件运行中热加载'
                result["checks"].extend(["真实任务组件与本地浏览器",plugin_check,"快照装载和批次统计","浏览器及任务执行器释放"])
                result["ok"]=True
            finally:
                if manager and manager._executors_snapshot():
                    try:manager.free_resource([])
                    except Exception:pass
                    for executor in manager._executors_snapshot():
                        executor.wait(15000)
                end=time.monotonic()+10
                scheduler=AsyncTaskScheduler()
                while scheduler.workers and time.monotonic()<end:
                    app.processEvents()
                    time.sleep(.02)
                app.processEvents()
    except Exception:
        result["error"]=traceback.format_exc()
        LOG.exception("发布自检失败")
    finally:
        base_db.DB_FILE_PATH=old_path
        Path(report_path).write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf8")
    return 0 if result["ok"] else 1
