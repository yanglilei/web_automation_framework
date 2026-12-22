import os
import importlib
import subprocess
import sys
import threading
from typing import List, Optional
import logging
# 替换 pkg_resources，使用标准库 importlib.metadata
from importlib.metadata import PackageNotFoundError, distribution

class ComponentDependencyManager:
    """组件第三方依赖管理器"""
    _lock = threading.RLock()
    @staticmethod
    def _get_component_requirements_path(component_path: str) -> Optional[str]:
        """获取组件对应的requirements.txt路径"""
        component_dir = os.path.dirname(component_path)
        requirements_path = os.path.join(component_dir, "requirements.txt")
        return requirements_path if os.path.exists(requirements_path) else None

    @staticmethod
    def _parse_requirements(requirements_path: str) -> List[str]:
        """解析requirements.txt，返回依赖列表"""
        dependencies = []
        with open(requirements_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#"):
                    dependencies.append(line)
        return dependencies

    @staticmethod
    def check_dependency(dep_name: str) -> bool:
        """检查单个依赖是否已安装（替换 pkg_resources 实现）"""
        try:
            # 提取纯包名（去掉版本号信息）
            package_name, target_version = dep_name.split("==")
            # 1. 获取分发包对象（不存在则抛出PackageNotFoundError）
            dist = distribution(package_name.strip())
            # 2. 获取已安装的版本号
            installed_version = dist.version
            # 3. 比对版本（精确比对，如需模糊比对可使用packaging库）
            target_version = target_version.strip()
            if installed_version == target_version:
                logging.info(f"✅ 已安装 {package_name} {target_version}（当前版本：{installed_version}）")
                return True
            else:
                logging.error(
                    f"❌ 已安装 {package_name}，但版本不匹配（当前版本：{installed_version}，目标版本：{target_version}）")
                return False
        except PackageNotFoundError:
            # 替代 pkg_resources.DistributionNotFound 异常
            return False

    @staticmethod
    def install_dependency(dep_name: str, install_dir: Optional[str] = None):
        """安装单个依赖（支持自定义安装目录）"""
        if getattr(sys, "frozen", False):
            raise RuntimeError(f"发布版缺少依赖 {dep_name}，请安装包含该依赖的组件依赖包后重启客户端")
        # 构造安装命令
        cmd = [sys.executable, "-m", "pip", "install", dep_name]
        # 自定义安装目录（避免污染全局环境）
        if install_dir:
            os.makedirs(install_dir, exist_ok=True)
            cmd.extend(["--target", install_dir])
            # 将安装目录加入系统路径
            if install_dir not in sys.path:
                sys.path.append(install_dir)

        # 执行安装
        try:
            subprocess.run(cmd, capture_output=True, text=True, errors="replace", check=True)
            return True
        except subprocess.CalledProcessError as e:
            raise RuntimeError(f"依赖{dep_name}安装失败：{e.stderr or e.stdout or str(e)}") from e

    def handle_component_dependencies(self, component_path: str, custom_install_dir: str) -> bool:
        """
        处理组件依赖：检测并自动安装缺失依赖
        :param component_path: 组件文件路径
        :param custom_install_dir: 组件依赖统一安装目录
        :return: 依赖处理是否成功
        """
        with self._lock:
            if custom_install_dir not in sys.path:
                sys.path.append(custom_install_dir)
            requirements_path = self._get_component_requirements_path(component_path)
            if not requirements_path:
                return True

            for dep in self._parse_requirements(requirements_path):
                try:
                    if self.check_dependency(dep):
                        continue
                    package = dep.split("==", 1)[0].strip()
                    try:
                        installed = distribution(package)
                    except PackageNotFoundError:
                        installed = None
                    if installed is not None:
                        # The active import environment may already hold this version. Installing
                        # another copy in the shared target cannot safely replace its modules.
                        raise RuntimeError(f"依赖 {package} 当前为 {installed.version}，需要 {dep}；"
                                           "请在客户端停止运行时准备相容依赖后重启")
                    self.install_dependency(dep, custom_install_dir)
                    importlib.invalidate_caches()
                    if not self.check_dependency(dep):
                        raise RuntimeError(f"依赖 {dep} 安装后未能正确识别")
                except Exception as exc:
                    logging.error(f"依赖{dep}处理失败：{exc}")
                    return False
            return True
