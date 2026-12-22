"""在独立目录构建小怪兽发布候选版，源码和既有发布包保持原样。"""
import argparse
import ast
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT=Path(__file__).resolve().parent
MODULES=("src.frame.task","src.utils.jwt_utils","src.utils.hardware_finger_utils",
         "src.utils.rsa_key_utils","src.frame.common.key_client")
TESTS=("test_config_service.py","test_workflow_editor.py","test_template_settings.py",
       "test_batch_snapshot.py","test_config_safety.py","test_batch_release.py","test_release_compatibility.py",
       "test_course_relogin.py","test_hot_reload.py")
RESOURCE_FILES=("public_key.pem","common.onnx","common_det.onnx","common_old.onnx")
HIDDEN=("comtypes.stream","dateutil","faker","greenlet","jinja2","jwt","markupsafe","openpyxl","pandas",
        "playwright","pyautogui","psutil","PIL","pydantic_core","PyQt5","pyperclip",
        "pywin32_system32","pytz","sqlite3","tenacity","dataclass_wizard")
CONDA_DLLS=("libexpat.dll","ffi.dll","sqlite3.dll","libjpeg.dll","libwebpmux.dll",
            "libwebp.dll","libwebpdemux.dll","avif.dll","tk86t.dll","tcl86t.dll")


def build_environment(python,stage,work):
    prefix=Path(python).parent
    folders=[prefix,prefix/"Library/bin",prefix/"Library/mingw-w64/bin",
             prefix/"Library/usr/bin",prefix/"Scripts",prefix/"DLLs"]
    env=dict(os.environ)
    env.update(PYTHONPATH=str(stage),QT_QPA_PLATFORM="offscreen",PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
               PYTHONIOENCODING="utf-8",PYINSTALLER_CONFIG_DIR=str(work/"pyinstaller-cache"),
               MONSTER_SMOKE_BROWSER=str(ROOT/"Chrome/Application/chrome.exe"))
    env["PATH"]=os.pathsep.join([str(p) for p in folders if p.is_dir()]+[env.get("PATH","")])
    return env


def module_path(root,module,suffix=".py"):
    return root.joinpath(*module.split(".")).with_suffix(suffix)


def imports_in(path):
    modules=set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8-sig"),filename=str(path))):
        if isinstance(node,ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node,ast.ImportFrom) and not node.level and node.module:
            modules.add(node.module)
    return modules


def copy_tree(src,dst):
    shutil.copytree(src,dst,ignore=shutil.ignore_patterns("__pycache__","*.pyc","*.pyo"))


def run(command,cwd,log,env,timeout=1200):
    print("运行",log.name,flush=True)
    with log.open("w",encoding="utf8") as output:
        proc=subprocess.Popen([str(i) for i in command],cwd=cwd,env=env,stdout=output,stderr=subprocess.STDOUT)
        try:
            code=proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            import psutil
            try:
                parent=psutil.Process(proc.pid)
                for child in parent.children(recursive=True):
                    try:child.kill()
                    except psutil.NoSuchProcess:pass
                parent.kill()
            except psutil.NoSuchProcess:pass
            proc.wait()
            raise RuntimeError(f"{log.name} 超时")
    if code:
        tail=log.read_text(encoding="utf8",errors="replace").splitlines()[-25:]
        raise RuntimeError(f"{log.name} 退出码 {code}\n"+"\n".join(tail))
    print("通过",log.name,flush=True)


def package_stage(stage,work,out,python,version,app_name,env,hidden,run_browser,result):
    name=f"{app_name}V{version}"
    command=[python,"-m","PyInstaller","--onefile","--noconfirm","--windowed","--name",name,
              "--icon",stage/"xgs.ico","--paths",stage,"--distpath",out,"--workpath",work/"pyinstaller-work",
              "--specpath",work/"spec","--noupx"]
    for module in sorted(hidden):command.extend(["--hidden-import",module])
    # Conda Python 的核心 DLL 及 Pillow 编解码器通常位于 Library/bin。
    libdir=Path(python).parent/"Library/bin"
    for filename in CONDA_DLLS:
        dll=libdir/filename
        if dll.is_file():command.extend(["--add-binary",f"{dll}{os.pathsep}."])
    command.append(stage/"src/ui/ui_main_window.py")
    run(command,stage,work/"05-pyinstaller.log",env,1800)
    exe=out/(name+".exe")
    if not exe.is_file():raise RuntimeError("打包未生成 exe")
    result["steps"].append("onefile")
    shutil.copy2(ROOT/"xgs.ico",out/"xgs.ico")
    copy_tree(stage/"conf",out/"conf")
    for name in ("Chrome","components","components_deps"):
        copy_tree(ROOT/name,out/name)
    (out/"data").mkdir()
    result["steps"].append("resources")
    if run_browser:
        smoke=work/"frozen-smoke.json"
        # 运行阶段使用原始系统 PATH，验证 exe 不依赖开发环境 DLL。
        frozen_env={**os.environ,"QT_QPA_PLATFORM":"offscreen","MONSTER_SMOKE_BROWSER":"","PYTHONPATH":""}
        if os.name=="nt":
            windows=Path(os.environ.get("SystemRoot",r"C:\Windows"))
            frozen_env["PATH"]=os.pathsep.join(str(p) for p in (windows/"System32",windows,windows/"System32/Wbem"))
        run([exe,"--release-smoke",smoke],work,work/"06-frozen-smoke.log",frozen_env,180)
        check=json.loads(smoke.read_text(encoding="utf8"))
        if not check["ok"] or not check["frozen"] or not check["task_module"].endswith(".pyd"):
            raise RuntimeError("EXE 自检未通过")
        result["steps"].append("frozen_smoke")
        shutil.copy2(smoke,out/"release-smoke.json")
    docs=out/"docs"
    docs.mkdir()
    for filename in ("release-verification.md","config-migration-v1.md","config-service.md",
                     "batch-snapshot-quick-create.md","settings-template-management.md","workflow-editor.md"):
        shutil.copy2(ROOT/"docs"/filename,docs/filename)
    result["exe"]=str(exe)
    with exe.open("rb") as fh:result["sha256"]=hashlib.file_digest(fh,"sha256").hexdigest()
    result["ok"]=run_browser
    if not run_browser:result["note"]="未运行浏览器，不作为已验证发布候选版"
    print("候选目录",out,flush=True)


def build(version="2.1.0",activate=False,python=None,app_name="小怪兽",run_browser=True):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*",version):
        raise ValueError("版本号只能使用字母、数字、点和连字符")
    python=Path(python or sys.executable).resolve()
    stamp=datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    work=ROOT/"tmp"/"release-builds"/stamp
    stage=work/"webAutomationFramework"
    out=ROOT/"dist"/f"{app_name}V{version}-candidate-{stamp}"
    work.mkdir(parents=True)
    stage.mkdir()
    out.mkdir(parents=True)
    result={"version":version,"activation":activate,"work":str(work),"candidate":str(out),
            "steps":[],"ok":False}
    result_file=work/"build-result.json"
    env=build_environment(python,stage,work)
    try:
        shutil.copytree(ROOT/"src",stage/"src",ignore=shutil.ignore_patterns("__pycache__","*.pyc","*.pyd","*.so","*.c"))
        copy_tree(ROOT/"components",stage/"components")
        copy_tree(ROOT/"cython_script",stage/"cython_script")
        (stage/"test").mkdir()
        for name in TESTS:
            shutil.copy2(ROOT/"test"/name,stage/"test"/name)
        shutil.copy2(ROOT/"xgs.ico",stage/"xgs.ico")
        (stage/"conf").mkdir()
        for name in RESOURCE_FILES:
            shutil.copy2(ROOT/"conf"/name,stage/"conf"/name)
        copy_tree(ROOT/"conf"/"playwright_stealth_js",stage/"conf"/"playwright_stealth_js")
        constants=stage/"src/frame/common/constants.py"
        raw=constants.read_text(encoding="utf8")
        for key,value in (("APP_NAME",app_name),("VERSION",version),("IS_NEED_ACTIVATION",activate)):
            raw,count=re.subn(r"(?m)^"+key+r"\s*=.*$",lambda _:key+" = "+repr(value),raw,count=1)
            if count!=1:raise ValueError(f"常量 {key} 未找到")
        constants.write_text(raw,encoding="utf8")
        test_cmd=[python,"-m","pytest","-q","-s","--tb=short"]+[f"test/{n}" for n in TESTS]
        run(test_cmd,stage,work/"01-source-tests.log",env)
        result["steps"].append("source_tests")
        hidden=set(HIDDEN)|set(MODULES)
        for module in MODULES:
            hidden.update(imports_in(module_path(stage,module)))
        for source in (ROOT/"components").rglob("*.py"):
            try:hidden.update(imports_in(source))
            except (SyntaxError,UnicodeError):pass
        run([python,"-m","cython_script.frame","build_ext","--inplace"],stage,work/"02-cython.log",env)
        for module in MODULES:
            if not module_path(stage,module,".pyd").is_file():
                raise RuntimeError(f"缺少新编译模块 {module}")
        result["steps"].append("fresh_cython")
        archived=work/"compiled-source"
        archived.mkdir()
        for module in MODULES:
            module_path(stage,module).rename(archived/(module+".py"))
        run(test_cmd,stage,work/"03-compiled-tests.log",env)
        result["steps"].append("compiled_tests")
        if run_browser:
            smoke=work/"compiled-smoke.json"
            run([python,"-m","src.ui.ui_main_window","--release-smoke",smoke],stage,work/"04-compiled-smoke.log",env,150)
            check=json.loads(smoke.read_text(encoding="utf8"))
            if not check["ok"] or not check["task_module"].endswith(".pyd"):
                raise RuntimeError("编译后自检未通过")
            result["steps"].append("compiled_smoke")
        package_stage(stage,work,out,python,version,app_name,env,hidden,run_browser,result)
    except Exception as exc:
        result["error"]=str(exc)
        raise
    finally:
        result_file.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf8")
        if out.exists():
            (out/"build-result.json").write_text(result_file.read_text(encoding="utf8"),encoding="utf8")
    return result


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--version",default="2.1.0")
    parser.add_argument("--python",default=sys.executable)
    parser.add_argument("--activate",action="store_true")
    parser.add_argument("--skip-browser",action="store_true")
    args=parser.parse_args()
    build(args.version,args.activate,args.python,run_browser=not args.skip_browser)
