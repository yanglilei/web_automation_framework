# 小怪兽 Python 插件开发手册

小怪兽按任务模板调度节点。接入新平台时，开发者交付平台专用的 Python 文件，客户在节点列表登记文件，再把节点接入模板。平台页面、登录判定和课程选择由插件维护；执行顺序、每个用户的浏览器上下文、重登次数和任务结果由框架管理。

本手册对应仓库当前实现，包含结构化节点结果和课程重登机制。使用这两项能力的插件，需要交付到已包含本次调度器更新的客户端。

## 1. 跑通第一个插件

下面是一个完整的采集节点。它从本地示例页面读取标题并传给下一节点，适合先验证文件路径、组件加载和模板配置。

将代码保存为应用目录下的 `components/others/local_title.py`。

```python
from src.frame.base.base_task_node import BasePYNode


class LocalTitleNode(BasePYNode):
    async def execute(self, context):
        self.reset_node_result()
        params = self.node_config.get("node_params", {})
        page = self.get_current_page() or await self.context.new_page()
        await page.goto(params["page_url"])
        title = await page.title()
        if not title:
            self.pack_result(False, "页面缺少标题")
            self.node_result["outcome"] = "failed"
            return False

        self.pack_result(page_title=title)
        self.logger.info(f"已读取页面标题：{title}")
        return True
```

1. 在「配置中心 → 节点列表」新增节点，填入唯一编号 `local_title_demo`、名称「读取页面标题」、类型 `collect` 和上述组件路径。
2. 在节点参数中填入下面的 JSON。相对组件路径以应用根目录为基准，便于将同一套文件交付到不同客户的机器。
3. 打开「任务模板 → 配置流程」，将节点拖入画布，设为起点并保存。单节点示例可以留空普通后继。
4. 从该模板创建测试批次并运行。日志应显示「已读取页面标题：小怪兽插件示例」。接上后继节点时，可用 `self.get_prev_output()["page_title"]` 读取同一个标题。

```json
{"page_url": "data:text/html;charset=utf-8,<title>小怪兽插件示例</title>"}
```

**每个组件文件只保留一个可加载的最终节点类。** 加载器会检查模块命名空间，包括直接导入的类。可以导入自己继承的基类；把另一个独立节点类也导入同一文件，可能导致“存在多个子类”。辅助函数和普通数据类可以放在同一文件。[组件加载器](../src/frame/component_manager.py)

## 2. 为业务选择基类

| 节点用途 | 基类与入口 | 实现要点 |
|---|---|---|
| 登录，类型 `login` | `BaseLoginTaskNode.do_login()` | 异步返回 `(True, 描述)` 或 `(False, 原因)`。基类校验账号、收拢当前用户的页面并打开节点参数 `login_url`。需要先展开登录表单时，重写 `async enter_login_page()`。 |
| 进入课程，类型 `enter_course` | `BaseEnterCourseTaskNode` 的三个异步方法 | 首次进入和切课分别做前置导航，两条路径随后都调用 `enter_course()`。进入成功返回 `(True, 课程名称)`。 |
| 监听课程，类型 `monitor` | `BaseMonitorCourseTaskNode.single_poll_monitor()` | 一次调用检查一次平台状态。基类负责循环和暂停；平台确认本课完成时调用 `self.terminate("本课已完成")` 并从本轮方法返回。 |
| 采集、查询、上传等自定义功能 | `BasePYNode.execute(self, context)` | 自行封装结果并返回。例见第 1 节。已有选择题类节点另有专用基类 `BaseMCQExamTaskNode`。 |

前三种课程相关基类从 `src.frame.base` 导入；通用节点从 `src.frame.base.base_task_node` 导入。平台插件通常只重写业务方法，保留基类的 `execute()` 来处理结果、清理和调度信号。

### 进入课程与监听如何配合

| 时机 | 框架调用 | 平台插件负责 |
|---|---|---|
| 首次登录或重登后 | `prepare_before_first_enter_course()` → `enter_course()` | 从登录后的页面导航到课程列表，读取平台当前进度，选择待完成课程。 |
| 当前课程结束 | 监听节点正常退出时输出 `is_need_switch_course=True` | 模板把普通后继连回进入课程节点；后者调用 `handle_after_course_finished()`，成功后继续调用 `enter_course()`。在前置方法内重复调用会进入两次。 |
| 开始监听下一课 | `handle_prev_output()` → 环境校验 → `prepare_before_poll_monitor_course()` → `single_poll_monitor()` | 读取这次进入节点提供的页面和课程名称，初始化本课监听状态。覆盖 `handle_prev_output()` 时，调用 `await super().handle_prev_output(prev_output)` 可保留基类的课程名处理。 |

进入课程的两个前置方法都返回 `(是否继续, 描述)`。监听间隔由 `poll_interval` 控制，基类默认 10 秒；`max_poll_times` 默认 -1，表示不限次数。若设置有限次数，到限也会走普通退出和后继连线，因此该值应与模板的切课行为配合。

进入节点可在 **异步** `send_node_output()` 中调用 `self.set_output_data("course_page", page)`；监听基类的同名钩子是**同步**方法。进入基类已经输出 `course_name`。[进入课程接口](../src/frame/base/base_enter_course_node.py) · [监听接口](../src/frame/base/base_monitor_course_node.py)

## 3. 读参数、传数据、返回结果

| 数据 | 读取或写入方式 | 有效范围 |
|---|---|---|
| 节点参数 | `self.node_config.get("node_params", {})` | 当前批次解析后的节点配置，适合平台入口、栏目等可变设置。 |
| 账号与浏览器 | `self.username`、`self.password`、`self.context`、`self.get_current_page()` | `self.context` 是当前用户的 Playwright `BrowserContext`；使用异步页面 API。日志可使用 `self.username_showed` 展示脱敏账号。 |
| 任务数据 | `execute(self, context)` 的参数 `context` | 当前用户任务的共享字典。重登时清空。 |
| 上一节点输出 | 写入 `self.set_output_data(key, value)` 或 `self.pack_result(**output_data)`；读取 `self.get_prev_output()` | 来自实际执行链中最近的前序节点。重登进入登录节点时为空。 |

`set_up()` 是同步的实例初始化钩子。正常切课循环中节点实例可以复用，重登时框架重新实例化节点。每次执行通用节点时先调用 `reset_node_result()`，避免上次的输出或失败状态影响本轮。覆盖 `async clean_up()` 时释放本节点持有的资源，并保留 `node_result` 给后继读取。覆盖监听基类的清理或初始化时调用相应的父类方法，以保留轮询参数和退出标志的处理。

**通用节点的调度动作写在 `node_result["outcome"]` 顶层。** `pack_result(status, desc, **output_data)` 的额外参数都进入业务输出，所以 `pack_result(outcome="failed")` 会把它传给下一节点，无法表达任务失败。

| 业务结果 | 插件表达 | 调度器行为 |
|---|---|---|
| 本节点成功 | `pack_result(...)` 后返回 `True`，或显式使用 `continue` | 沿普通后继继续；无后继时成功结束。 |
| 整个用户任务正常完成 | 设 `outcome="finished"`，可配合 `return False` | 成功结束当前用户任务。 |
| 业务失败 | `pack_result(False, 原因)`，设 `outcome="failed"` 并返回 `False` | 记录原因，当前用户任务计为失败。 |
| 会话过期或异地登录 | 在课程业务方法中抛出第 4 节的异常 | 框架分别处理为 `relogin_required` 和 `login_elsewhere`。 |

旧插件省略 `outcome` 时，框架先检查已启用的重登关键词，再看 `execute()` 的布尔返回值。单独返回 `False` 可表示“课程已全部学完”，会正常结束任务。因此新插件遇到真实故障应明确标记 `failed`。进入课程的业务方法可先设置顶层 `outcome` 再返回 `(False, 原因)`；登录基类会自动把 `do_login()` 的失败结果标记为 `failed`。[节点协议](../src/frame/base/base_task_node.py) · [调度器](../src/frame/task.py)

## 4. 课程重登与异地登录

插件负责识别本站的可信提示。例如在进入课程或一次轮询中读到平台状态后，可以使用下面的函数。参数是示例平台已解析的提示文本，实际匹配规则随平台插件交付。

```python
from src.frame.common.exceptions import LoginElsewhereException, SessionExpiredException


def check_session_notice(notice):
    if notice == "账号已在别处登录":
        raise LoginElsewhereException(notice)
    if notice == "登录已过期，请重新登录":
        raise SessionExpiredException(notice)
```

在可能遇到提示的导航、进入和监听步骤调用检查函数。普通超时应保留其原始原因。自定义的宽泛异常处理要让这两种异常继续向上抛出。基类上的 `validate_session()` 是预留接口，当前调度器不会自动调用它。

**模板只需一套登录流程。** 普通连线设为「登录 → 进入课程 → 监听 → 进入课程」，有项目导航时把它接在登录后。进入和监听两个节点都勾选「启用异常重登」，将橙色重登连线指向本模板原来的 `login` 节点。节点开关对应 `is_support_relogin`，目标对应 `relogin_node_id`。

在模板的「重登规则」字段中，可填写如下值。两个节点共享当前用户本次运行的额度，首次登录不计数。

```json
{"max_task_relogin_times": 2}
```

| 遇到的情况 | 用户任务如何继续 |
|---|---|
| 进入时过期一次、监听时再过期一次 | 上例允许两次重登。每次清空旧任务上下文和执行链，重建节点实例。登录基类只保留一个页面打开登录地址；没有页面时先新建。登录后沿普通后继重新选课。 |
| 上例第三次过期 | 结束当前用户任务，记录次数已用尽。默认上限为 3，设置 0 可关闭自动重登。 |
| 平台明确提示异地登录 | 立即记录原因并停止该用户，保留重登额度，其他用户继续运行。 |
| 未启用异常重登、目标无效或重新认证失败 | 结束该用户任务，查看节点日志中的具体原因。 |

旧插件可以继续使用模板的 `relogin_trigger_errors` 匹配 `error_msg`。采用上述异常的新插件无需配置关键词。恢复课程时重新读取平台状态；上一轮的页面、frame、课程名和切课标志均不适合作为恢复依据。[流程配置说明](workflow-editor.md)

## 5. 交付新平台、更新已有插件

1. **准备交付文件。** 提供各节点的 Python 文件、相对组件路径、节点类型、参数示例及模板连线。典型学习平台使用 `components/login/`、`components/enter_course/`、`components/monitor_course/`，对应类型是 `login`、`enter_course`、`monitor`。客户已有可复用节点时，直接绑定该节点。
2. **处理第三方依赖。** 加载器读取组件文件所在目录的 `requirements.txt`，逐行按 `包名==版本` 检查，空行和整行注释会跳过。同目录组件共用这份清单，开发环境安装目标为应用下的 `components_deps/`。发布版需预先准备好缺失依赖，更新依赖后重启客户端；发布流程支持随包提供已准备好的依赖目录。[依赖管理器](../src/frame/compenent_dependency_manager.py)
3. **绑定配置。** 在节点列表登记组件，在模板里选择起点、普通后继和必要的重登目标。平台自定义参数可写入节点高级 JSON，通过「预览参数」检查生效值。新建批次会保存配置快照；要让已创建的待运行批次采用模板修改，在运行中心「预览并同步配置」。快照保存配置和组件路径，运行时仍从该路径加载代码。[配置优先级](config-service.md) · [批次快照](batch-snapshot-quick-create.md)
4. **更新与兼容。** 更新同一路径下的 Python 插件，启用 `is_support_hot_reload` 后框架会验证入口文件并通知所有运行中的关联任务。课程监控节点完成当前轮询后交接新版，保留登录环境和前序节点输出。普通节点在下次执行时使用新版本。新版本校验或实例构造失败时，已在运行的任务继续使用旧版。新实例会重新执行初始化方法，插件的临时实例变量需要在准备钩子中根据当前课程环境重新建立。本地辅助模块与第三方依赖修改需要重启客户端。若开发目录同时有 `task.py` 和 `task.pyd`，核对实际加载的模块路径；交付前确认客户运行的调度器支持插件所用的异常和结果字段。[发布验证说明](release-verification.md)

## 6. 开发验收与排查

在项目的 `web_automation_framework` Python 环境、仓库根目录运行：

```powershell
python -m pytest -q test/test_course_relogin.py test/test_hot_reload.py
python -c "import src.frame.task as task; print(task.__file__)"
```

回归测试包含可通过模板加载的登录、进入和监听示例插件，并覆盖普通过期、次数耗尽、异地登录、登录失败和用户隔离。安装项目自带 Chrome 后，还会用本地浏览器验证多页面和零页面重登。交付具体平台时，另用测试账号验证真实页面判定、选课与正常完成。[可执行插件和模板示例](../test/test_course_relogin.py)

| 现象 | 优先核对 |
|---|---|
| 节点加载失败 | 组件相对路径、最终节点类数量、抽象方法是否实现、同目录依赖版本。 |
| 调用了普通后继，本意是失败退出 | 顶层 `outcome` 是否正确；是否误把它写进了 `output_data`。 |
| 页面已掉线，日志只有“没有课程”或“元素不存在” | 检查插件是否在查找课程之前识别了平台登录提示，异常是否被插件自己的 `except` 吞掉。 |
| 重登后切错课或页面已关闭 | 从本次登录后的平台课程列表获取进度，重新传递页面；核对模板中登录后的普通连线。 |
| 修改模板后某个批次仍按旧规则运行 | 比对该批次的配置快照、节点级覆盖和实际加载的客户端版本。 |
