# AGENTS.md

## 1. 项目定位

- 本项目（`webAutomationFramework`，应用名“小怪兽”）是以任务模板和可插拔节点驱动的 Web 自动化桌面应用。当前组件主要面向在线学习、继续教育等业务平台，提供登录、选课、课程监控、考试、成绩及用户信息查询、上传等功能。
- 主程序负责模板与流程管理、节点配置、用户导入、批次调度、浏览器管理、日志和软件激活。用户支持无账号、Excel 和文本三种模式，批次支持全自动和半自动模式。
- 核心技术栈为 Python、PyQt5、Playwright 异步 API、asyncio、SQLite。现有构建产物使用 CPython 3.12，IDE 与项目文档指定 `web_automation_framework` Python 环境。

## 2. 目录结构

以下列出当前目录及其职责。浏览器、第三方依赖、缓存和构建产物内部不再逐层展开。

```text
webAutomationFramework/
├── src/                         # 应用源码
│   ├── frame/                   # 自动化框架
│   │   ├── base/                # 通用、登录、课程、考试节点及网页操作基类
│   │   │   └── ui/              # 通用 Qt 页面、表格基类
│   │   ├── common/              # 浏览器、协程、日志、用户、激活及资源管理
│   │   │   ├── decorator/       # 单例装饰器
│   │   │   ├── playwright_stealth/ # Playwright 页面脚本支持
│   │   │   ├── question_bank/   # 题库接口及实现
│   │   │   └── site_package/、task/、threads/、ui/ # 辅助子包
│   │   ├── config/              # 配置定义、注册、校验及解析
│   │   ├── dao/                 # SQLite 访问、迁移、异步数据库任务
│   │   ├── dto/                 # 驱动配置 DTO（含 decorator 子包）
│   │   ├── services/            # 配置、模板、流程、批次、快照、导入、执行服务
│   │   ├── task.py              # 单个用户的节点流程执行
│   │   ├── task_manager.py、task_batch_executor.py、task_scheduler.py
│   │   ├── component_manager.py、compenent_dependency_manager.py
│   │   ├── hot_reload_manager.py
│   │   └── scheduler_manager.py # 定时调度相关实现
│   ├── ui/                     # PyQt5 界面
│   │   ├── ui_main_window.py   # 当前应用入口、导航、日志及激活
│   │   ├── config_center/       # 快速创建、模板、节点、项目、全局设置、流程编辑
│   │   ├── running_center/      # 批次运行、配置编辑、运行状态等
│   │   ├── widgets/             # 配置表单、弹窗、字段组件和统一主题
│   │   └── activate_manager/    # 激活相关预留包
│   └── utils/                   # OCR、图像、文件、加密、网络、系统路径等工具
├── components/                  # 平台业务插件
│   ├── login/、enter_course/、monitor_course/
│   ├── do_exam/、score/、user_info/、others/
├── components_deps/             # 组件第三方依赖安装目录
├── conf/                        # ChromeDriver、ONNX 模型、公钥、题库、JS、历史配置
│   └── playwright_stealth_js/   # 浏览器页面脚本及 evasions 子目录
├── Chrome/                      # 本地浏览器资源（Application/）
├── data/                        # 工作数据库、迁移备份、激活数据
├── user_data/                   # 浏览器持久化用户目录
├── docs/                        # 配置、插件、流程、迁移、发布等文档
├── test/                        # 回归测试、实验脚本及测试资源
├── cython_script/               # Cython 编译入口
├── builder.py                   # 包装构建入口，含 XGSBuilder
├── release_build.py             # 独立发布候选版构建与验证
├── requirements.txt、README.md、xgs.ico、.gitignore
├── *.spec                       # PyInstaller 历史构建配置
├── build/、dist/、cython_build/  # 构建和发布产物
├── logs/、error/、tmp/          # 日志、错误和临时文件
└── .git/、.idea/、__pycache__/、.pytest_cache/ # 版本控制、IDE、缓存
```

## 3. 核心模块与调用关系

主执行链为 `ui_main_window.py` → 配置中心/运行中心 → `services` → `TaskManager` → `TaskBatchExecutor` → `TaskScheduler` → `Task` → 平台节点。下表中的 `frame/` 均指 `src/frame/`。

| 模块 | 职责与关系 |
| --- | --- |
| `src/ui/` | Qt 事件、表单、流程画布及批次界面。通过服务层和 DAO 读取/提交数据，以共享任务管理器启动、控制任务。 |
| `frame/config/` | `ConfigDefinition`、`ConfigRegistry`、`config_validator.py` 的校验函数和 `ConfigResolver` 提供统一类型、范围、默认值、覆盖规则和旧格式兼容。 |
| `frame/services/` | `global_config_service`、`settings_service`、`template_service`、`workflow_service` 管理配置和流程；`batch_service`、`snapshot_service` 负责创建、复制、编辑、同步批次及配置快照；`user_import_service` 校验用户文件；`execution_service.task_manager()` 提供共享管理器。 |
| `frame/dao/` | `db_manager.db` 是统一数据库入口，DAO 负责持久化，`BaseDB` 封装连接和事务，`migrations.py` 管理版本升级。 |
| `TaskManager`、`TaskBatchExecutor` | 前者统一提交批次、校验占用、控制状态；后者在 QThread 的 asyncio 循环中运行批次、按登录间隔调度用户、更新统计并管理资源释放。 |
| `TaskScheduler`、`Task` | 管理运行中的任务及控制命令；`Task` 按起点和后继运行节点，维护用户任务上下文、结果、重登与热更新。 |
| `component_manager.py`、`hot_reload_manager.py` | 按组件路径动态加载 Python 插件、校验类及依赖；使用 watchdog 监测更新、校验版本并通知关联任务。`Task` 另支持 `.js` 节点。 |
| `common/playwright_driver_manager.py`、`base/playwright_web_operator.py` | 创建和管理用户浏览器上下文、页面操作、关闭及回收。`common/batch_release.py` 协调批次资源释放；`common/user_manager.py` 负责 Excel 用户信息读取和执行结果回写；`common/qt_log_redirector.py` 管理运行日志与 Qt 日志信号。 |

主界面当前接入快速创建、模板、节点、项目、全局设置和批次执行。仓库另有旧版窗口、Selenium 适配及 APScheduler 定时调度代码，定时任务入口目前未加入主界面的活动导航；修改前先确认实际调用链。根 `requirements.txt` 未列出 APScheduler、Selenium 或 seleniumwire。

## 4. 数据、接口与依赖

- 业务库使用标准库 `sqlite3`，实际路径为 `data/frame_config.db`（`dao/base_db.py` 的 `DB_FILE_PATH`）。当前目录还存在 `src/frame/dao/frame_config.db`、`conf/frame_config.db`，排查问题时应核对实际运行路径。
- 核心表为 `tb_project`、`tb_node`、`tb_task_tmpl`、`tb_task_tmpl_node_mapping`、`tb_task_tmpl_config`、`tb_data_dict`、`tb_task_batch`、`tb_action`。另有定时任务表 `tb_scheduled_task` 和独立的定时日志 DAO 定义 `tb_scheduled_log`，以及迁移创建的 `tb_batch_config_snapshot`、`tb_user_preference`、`tb_workflow_layout`、`tb_schema_version`。当前迁移版本为 4。
- 配置解析优先级为系统默认 < 全局 < 模板 < 节点 < 批次，受参数允许覆盖的范围约束。节点定义参数先于模板节点绑定参数；`0`、`False` 等有效值须正确保留。新建批次保存快照，模板修改需显式同步到已有批次；旧批次需要确认转换。快照保存配置与组件路径，运行时仍从路径加载插件代码。
- 项目通过 Playwright 操作外部业务网站，并使用 `requests`、`httpx` 等调用外部接口。例如 `common/key_client.py` 调用激活服务的 `/api/key/activate`、`/api/key/verify`、`/api/key/renew`、`/api/key/revoke`；`utils/coze_api.py`、`utils/qiniu_utils.py` 分别封装 Coze 和七牛云接口。当前源码未发现独立 Web 服务端或 HTTP 路由入口。
- 主要固定依赖见 `requirements.txt`，如 PyQt5 5.15.11、Playwright 1.57.0、openpyxl 3.1.5、pandas 2.0.3、watchdog 6.0.0、pytest 9.0.1、PyInstaller 6.18.0、Cython 3.2.2，以及 OCR、OpenCV、ONNX Runtime、Pillow、加密和 Windows 系统相关库。同目录插件可通过 `requirements.txt` 声明 `包名==版本`，开发模式安装到 `components_deps/`，冻结发布版需要提前准备依赖。

## 5. 开发、启动、测试与构建

在项目根目录执行，使用 IDE 中的 `web_automation_framework` 环境。`SysPathUtils` 开发模式会按项目目录名 `webAutomationFramework` 向上定位资源，打包后定位 EXE 所在目录。启动会初始化/迁移实际业务库，并可能访问外部业务或激活接口。

```powershell
# 环境依赖（在开发环境需要安装时执行）
python -m pip install -r requirements.txt

# 启动桌面程序
python -m src.ui.ui_main_window

# 核心回归测试（Qt 图形环境，无界面时使用 offscreen）
$env:QT_QPA_PLATFORM = 'offscreen'
python -m pytest -q test/test_config_service.py test/test_workflow_editor.py test/test_template_settings.py test/test_batch_snapshot.py test/test_batch_config_edit.py test/test_config_safety.py test/test_batch_release.py test/test_release_compatibility.py test/test_course_relogin.py test/test_hot_reload.py

# 检查实际加载的任务模块（源码或 Cython 编译产物）
python -c "import src.frame.task as task; print(task.__file__)"

# 独立发布候选版，版本按发布任务指定
python release_build.py --version 2.1.0
```

- `test/test_*.py` 是主要回归测试，覆盖配置、迁移、快照、批次编辑、模板、流程、资源释放、重登、热更新和发布兼容，数据库测试使用临时库或 mock；`test/test.py`、`test/test1.py` 等编号/实验脚本可能直接运行浏览器或网络操作，测试前先检查入口和副作用。真实平台验证需使用授权测试账号与环境。
- 发布构建在 `tmp/release-builds/` 建立隔离工作区，先执行纯源码回归，再由 `cython_script/frame.py` 编译五个保护模块并执行回归、本地浏览器自检、PyInstaller 打包及 EXE 自检。输出为 `dist/小怪兽V<版本>-candidate-<时间戳>/`，检查 `build-result.json` 的 `ok`。使用 `--skip-browser` 的结果未通过完整发布验证。
- `builder.py` 中 `XGSBuilder` 也调用独立构建逻辑。现有 `.pyd` 与 `.py` 可同时存在，尤其是 `src/frame/task.py`、`common/key_client.py` 和 `utils/` 的 JWT、硬件指纹、RSA 模块；注意 `.pyd` 可能优先于源码被加载，验证源码改动时应使用隔离的纯源码副本，不随意删除或替换现有编译产物。

## 6. 代码规范与修改原则

- 遵循周围代码的 Python 命名方式（类使用 PascalCase，函数/变量/模块使用 snake_case），缩进使用四空格，新增接口适当使用类型注解。保留中文业务提示、日志和注释风格。根目录未发现统一的 lint/format 配置，避免无关的格式化与大规模重构。
- 按职责修改对应层级，平台特有的 URL、选择器和业务逻辑留在 `components/`，公共调度、配置解析、数据库事务和浏览器生命周期复用已有框架接口。UI 复用 `base/ui/`、`widgets/` 的表格、表单、弹窗及主题，避免阻塞 Qt 主线程；跨线程使用信号及既有调度接口。
- 新 Python 插件按用途继承 `BaseLoginTaskNode`、`BaseEnterCourseTaskNode`、`BaseMonitorCourseTaskNode`、`BaseMCQExamTaskNode` 或 `BasePYNode`。一个文件保留一个可加载的最终节点类，优先重写 `do_login()`、`enter_course()`、`single_poll_monitor()` 等业务钩子，遵循既有同步/异步签名。
- 保持节点执行协议兼容。`execute(context)` 为异步入口，`node_config['node_params']` 提供节点参数，`pack_result()`、`set_output_data()`、`get_prev_output()` 传递数据；执行前重置结果、清理时保留后继需要的输出。`outcome` 是 `node_result` 顶层调度字段，真实失败须明确标记；旧插件的布尔值及重登关键词规则仍有兼容语义。
- 模板允许课程循环、单一普通后继及独立的重登目标。保留 `is_support_relogin`、`relogin_node_id`、重登上限及 `SessionExpiredException`、`LoginElsewhereException` 的处理语义。重登会重置任务上下文和节点实例，课程与页面状态需要重新获取。热加载必须保留版本校验、安全交接、失败回退及暂停/停止语义。
- 保持批次执行状态、用户成功/失败计数、运行占用与浏览器资源生命周期一致。通过 `execution_service.task_manager()` 和 `TaskManager.start_ids()` 统一启动，不绕过占用、快照及用户范围校验。浏览器操作使用所属用户的上下文和事件循环，释放失败后应保留可重试的资源句柄。

## 7. 变更限制与文档维护

- 修改范围限定在用户授权的任务内，尊重已有未提交工作。未经明确要求，禁止改动业务数据库、用户文件、激活数据、浏览器资料及生产配置，禁止清理、重命名或移动现有文件和发布包。
- 配置写入复用 DAO/服务层及已有校验。跨表修改使用同一写事务，保留外键、原始数据、引用保护及并发冲突检测；数据库结构变更使用 `migrations.py` 增量迁移，保留升级前备份、版本检查和 `monster_snapshot_writer()` 旧版写入保护。避免直接编辑数据库或让旧执行器访问已升级的业务库。
- 兼容旧模板、旧参数格式、批次快照及平台组件接口。配置预览保持只读；系统管理字段（如 token、激活状态和用户文件路径）由系统流程处理。用户账号、密码、激活码、密钥、浏览器会话及业务文件内容不得写入普通日志、示例、测试数据或文档，日志账号使用既有脱敏方式。
- 按修改范围运行相关回归测试，使用临时数据库、模拟账号、本地页面；发布相关改动同时验证源码、编译和冻结程序的行为。不要为常规修改擅自触发正式发布。
- 修改插件接口、配置、流程、数据库或构建行为前，查阅对应文档：`docs/plugin-development.md`、`docs/config-service.md`、`docs/batch-snapshot-quick-create.md`、`docs/settings-template-management.md`、`docs/workflow-editor.md`、`docs/config-migration-v1.md`、`docs/release-verification.md`。
