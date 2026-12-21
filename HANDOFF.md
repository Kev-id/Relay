# Relay 0.11.0 工程说明

本次迭代以 Windows 原生客户端为交付对象。日常使用见 [README](README.md)，上手与分支操作见 [用户指南](docs/guide.md)。当前桌面程序不依赖浏览器或本地 HTTP 服务器。

## 自由协作

[使用说明](README.md) 与 [团队界面](docs/screenshots/team.png) 对应 0.11。长期记忆、复杂依赖自动重排与无人值守联调尚未实现。

- `Turn(kind="team")` 通过 Outbox 和 Bridge 进入 `Runtime.teams`。SQLite 保存 `Run.team`、分工、基线、提交、审查、进度。持续对话沿用草稿输入机制，列表状态由 `Run.list_status` 单独推导。启动时只恢复现场。序列号随快照读取，窗口轮询不覆盖同一版本的临时对话。
- `core/team/protocol.py` 解析总控分工与审查回执。总控没有授权写入的接口。`service.py` 按可见版本校验 UI 操作、维护运行中的成员和总控插话。普通工作流与同项目活跃团队互斥。
- `runner.py` 为每个成员启动独立 CLI，并在独立只读请求中审查提交。评审的 patch_complete 仅对未截断的小型文本差异为真。只有授权的开发调用传 `writable=True`。暂停只取消该成员的 CLI，已开始的 Git 操作收尾后才能继续。重审和改派保留工作树，费用由使用的 CLI 决定。
- `git.py` 固定仓库、分支和工作树，检查路径、文件大小、提交号、工作树是否干净。合并使用 merge-tree、commit-tree 与独立集成目录中的 fast-forward。冲突或版本不匹配停止。工作树不等同于权限沙箱，不能自动删除用户可能仍需要的分支。
- `ui/session/dispatch.py` 负责指派初稿和可编辑确认卡。`ui/session/team.py` 展示 CLI 状态与证据，`ui/shell/team_actions.py` 对接后台。集成验收由用户触发，使用只读总控。不能把成员自述或评审通过解释为应用已独立跑过整个项目的测试。
- 回归入口为 `tests/core/test_team.py`、`tests/core/test_team_cli.py` 与 `tests/ui/test_team.py`。测试使用临时 Git 仓库、Qt 窗口、SQLite、模拟 CLI 子进程，不调用实际服务。

## 启动与数据

- 启动脚本只启动匹配版本的 `Relay-0.11.exe`，优先查找 dist 目录。只有旧版本时会提示补齐安装包，避免误开旧版。使用 `start-relay.cmd self-test` 验证启动入口和安装包。如果旧版仍在运行，先正常退出旧窗口。两个版本在同一目录时共享单实例锁。构建流程不清空 `dist`。
- `relay_entry.py` 和 `python -m relay` 共用 `relay/__main__.py`。`desktop.py` 负责 QApplication、单实例锁、配置、数据库与窗口。`relay.spec` 打包默认模型表、静态样式、图标和旧版实验脚本。
- `ROOT` 在源码模式指向仓库根目录，打包模式指向可执行文件旁。`.relay/runs.sqlite3`、`.relay/ui.json`、`.relay/presets/`、`.relay/prefs.json`、`.relay/bookmarks.json`、`.relay/prompts.json`、`.relay/prompt_history.json`、`models.local.toml` 和 `agents.local.toml` 均属于用户数据。打包与自检不应复制、重置或改写正式用户数据。外观偏好、收藏与提示词独立成文件，可单独重置，不触碰运行快照。
- 启动时 `Store` 将上次异常退出时仍在运行的记录转为已停止，避免重复付费调用。新字段使用向前读取旧记录的默认值。新版数据未承诺可由旧版读取。

## 一条任务的路径

1. `ui/shell/session_actions.py` 负责创建与切换会话。空会话按工作区保存输入和选择，第一次发送、生成计划或套用模板时才写新记录。创建期间的后续消息跟随原会话迁移。`ui/shell/outbox.py` 将每次发送保存为一份 `core/turn.py` 中的 Turn，按会话维护在途请求、等待队列、暂停状态与错误信息。
2. `application/bridge.py` 持有后台 asyncio 事件循环。UI 通过请求号接收结果，运行对象跨线程时发送深拷贝。关闭时等待文件还原，取消尚未结束的模型调用。
3. `core/runtime.py` 负责草稿、开始、运行状态转换和项目互斥。`core/drafts.py` 组装初始任务、近期对话和用户选择的文件相对路径。模型返回前后检查版本，避免旧回复覆盖新草稿。
4. `core/blueprint.py` 使用 Pydantic 与标准库 graphlib 校验和分层。`core/review.py` 生成与普通计划相同的图。N 人联合评审包含 N 个独立方案、可选的 N 个复核和 1 个汇总。开启回应后，每份原案增加至多一个条件节点。复核只读下一份候选，回应只读对应的原案与复核，汇总直接依赖原案、复核与回应。
5. `core/pipeline/runner.py` 管理队列与唤醒时机，`node.py` 执行单个节点，`supervisor.py` 校验总控动作。`planner.py` 生成计划、提取交接报告，`models.py` 定义返回协议。
6. `providers/pool.py` 统一派发，`providers/cli.py` 管本机 CLI 和进程回收，`providers/events.py` 消费 Codex、Claude Code 和 OpenCode 事件流。Gemini CLI 和 AGY 分别输出 JSON、文本。`core/workspace.py` 负责路径校验、快照与 Git 检查点，`delivery.py` 负责撤销。`results.py` 组装可阅读的结果，`artifacts.py` 导出完整 ZIP。

## 关键约束

- 一个任务最多 12 个节点、同时 4 个节点。最多 3 个活动任务，共享 6 个节点执行名额。总控唤醒上限为每会话 1 至 24 次。该数值不限制所有请求或费用。
- 客户端新会话默认使用 `milestone`。有可执行节点时先调度，暂时无任务可跑或用户插话时汇报。`adaptive` 每批结束后处理事件，兼容旧记录。`manual` 仅在用户发消息时唤醒。用户选择的偏好在创建会话时冻结。
- 独立节点不共享其他分支的正文。直接依赖传递完整输出，更早节点附摘要、风险与最多三条核查记录。总控主要读取结构化报告。并行成员仍可能读取同一项目和用户选择的文件。
- 旧计划的 `when` 字符串按上游正文匹配。新条件 `{"review":"review_2"}` 要求指定直接依赖，只有全部上游完成且该复核给出有影响说明的反例或待核项才执行。缺失或无效的核查记录不会触发回应。每个回应都是新的 CLI 调用，依赖上下文传入原案。核查记录来自 Agent 自述。`core/retrospective.py` 负责本地汇总和旧记录回退。
- 只有原生授权在等待时，不自动唤醒总控。明确的额度错误保存在 `Step.quota_exhausted`，失败未归档前停止向同一服务和模型自动派发新工作。用户主动追问仍会尝试调用。已运行的兄弟分支不会被中止。
- 同一或嵌套项目避免同时启动运行。写入检查原始版本，原生执行串行并按节点授权。原生执行和外部程序同时编辑文件仍可能影响快照归属。撤销不等价于完整备份。
- 只读计划禁止总控新增写入节点。失败节点换模型时保留指令和权限，将原尝试存入 `previous`。再次执行原生节点仍需授权。复制草稿不会复制运行结果、授权与撤销记录。
- SQLite 的 `runs` 存当前完整快照，`updates` 存序列号，`session_meta` 单独存列表名称、置顶、归档、标签与回收站标记（软删除可恢复，彻底删除才清快照）。每条会话最多留 120 条消息和 12 份历史方案。高频日志在内存中合并，文件变更和终态及时写盘。大体积快照仍有整体序列化与磁盘开销。

## 界面维护

所有新任务只接入本机 CLI。`Providers.ask` 的 `folder` 指明工作目录，`writable` 决定是否使用执行模式，两者独立。固定工作流中只有获得单节点授权的执行分支可以传 `writable=True`。无项目时才用临时目录，写入模式必须有项目。不要给 CLI 手动附加目录清单或解析模型回复中的文件读写命令。`read` 使用原生只读或计划模式，`native` 串行执行并跟踪文件差异。旧 `edit` 在 Node 验证时迁移到 `native`。CLI 的实际权限取决于本机配置，尤其要保留 Codex 的 Windows 沙箱配置。

`ui/files/documents.py` 和 `word.py` 只供桌面预览和离线自检。项目附件只传相对路径，CLI 不需要等待文档解析。测试使用临时文件，不能提交用户原题。

`model_catalog.py` 统一读取本机 Codex 可见模型、`agy models` 和 `opencode models`。缓存按 CLI 类型区分。旧 `models.local.toml` 只导入 CLI 行，新配置单独写入 `agents.local.toml`。旧 API 标识需要用户明确重新选择，不可静默映射到新服务。

`providers/events.py` 只把工具名、用量和回复交给界面。缺少结束事件的结构化流不能作为成功交付。`core/drafts.py` 从部分 JSON 提取顶层 message。Outbox 按请求号路由临时文本，失败暂停队列。AGY 和 Gemini 的单次提示受 Windows 命令行长度限制。

`ui/widgets/markdown.py` 与 `syntax.py` 负责安全渲染、按需着色。`ui/session/answers.py` 只排版正在查看的终点输出。`results.py` 在本地快照上打乱并行结果，取消匿名时保持原位。引用在 `run_actions.py` 回到原会话的输入框，编辑器可撤销。

`ui/settings/role.py` 提供节点编辑器和联合评审共用的角色、深度选择。`ui/session/library.py` 负责模板查找和预览，`ui/session/presets.py` 集中处理导入限制、覆盖确认。`core/recovery.py` 计算只读失败节点的可略过范围，运行时再次检查。回归测试见 `tests/ui/test_templates.py`、`tests/core/test_recovery.py`。

运行中的插话走 `Runtime.ask_supervisor`。每次请求在事件循环中有单独的 `pipeline/reply.py` 回执，只有包含本次用户消息的总控回复能推进队列。取消这次调用时不要连带取消其他正在运行的步骤。自动汇报与手动插话的并发行为由 `tests/core/test_reply.py` 覆盖。

`core/progress.py` 为进度卡、待办切换和交付预览提供同一个节点顺序。`core/deliverables.py` 从已完成节点及 `run.applied` 构造勾选清单，压缩时不重新读项目。归档仍由 `core/artifacts.py` 单独处理。`tools/package_windows.py` 只打包发布白名单，按 `pyproject.toml` 版本生成 ZIP，同版本不会覆盖旧包。

`ui/session/scenarios.py` 定义两组使用场景，选中后调用现有的计划编辑接口。`settings/quick_picker.py` 与 `session/commands.py` 共用 `widgets/flyout.py` 的窗口内浮层。`widgets/motion.py` 负责按键反馈与动画偏好。`session/reading.py` 管理长消息展示、悬停操作行（复制、引用、收藏、导出）、查找与选中段落收集；`session/immersive.py` 提供长文目录与沉浸阅读；`session/inspiration.py` 是灵感收集箱；`session/prompts.py` 是常用提示词库，输入历史用 ↑ ↓ 回退。`shell/palette.py` 提供 Ctrl+K 命令面板，`shell/notifier.py` 在窗口未激活时对完成、失败与等待授权闪烁任务栏。收藏、提示词、外观偏好的存储分别在 `relay/bookmarks.py`、`relay/prompts.py` 与 `config.py`。

排队期间切换模型或附件只更新本地选择。`Bridge.submit_turn` 在事件循环中调用 `Runtime.configure`，重新验证工作区与附件再进入模型请求，避免下一条选择使当前版本检查失效。仅接受属于当前请求号的进度与回调。进行中的工作流仍通过 `Runtime.message` 接收补充。`.relay/drafts.json` 采用延迟 500 毫秒的合并写入，关闭时立即保存，重启不会自动发送或重新执行工作流。此文件含私人内容，严禁打包。

`tests/ui/test_conversation.py` 验证首发、排队、撤回、取消、跨会话与重启。`tests/ui/test_delivery.py` 使用真实线程和 SQLite，模型端用可控的延迟返回验证请求顺序和附件隔离。

`ui/shell/main_window.py` 负责生命周期和页面连接，`session_view.py` 切换对话、工作流与空态。每组动作在对应的 `*_actions.py`。输入组件与消息列表在 `ui/session/`，节点、图、文件和模型设置各自成包。`ui/theme/` 提供配色与字体，`static/relay.qss` 负责通用样式。

会话侧栏使用 Qt 绘制委托，正文首次显示最近 20 条，按需展开。文件搜索延迟 160 毫秒后在 Qt 线程池建立索引，后续输入复用列表。切换项目丢弃旧项目的结果。F5 重新读取文件。

## 提交前验证

`pyproject.toml` 提供版本号。切换主次版本时同步更新启动脚本和构建脚本的文件名。CI 通过启动脚本自检打包后的程序。打包后运行 `python -m tools.package_windows` 创建独立的 ZIP，校验文件清单和 CRC。工具拒绝覆盖同名归档。发布时只分发经过检查的 ZIP，不能直接压缩整个 dist 目录。

从仓库根目录执行 README 中的检查。`python -m tools.bench_ui` 使用临时数据库与合成数据，测量 1,000 条列表项、100 条消息和单条追加的界面耗时，不含网络、历史数据库查询和真实模型生成。`python -m relay self-test` 与打包程序的 `self-test` 只初始化临时数据、真实 Qt 窗口和示例节点图。

重点测试位于 `tests/core/test_collaboration.py`、`tests/sessions/test_draft_context.py`、`tests/ui/test_session_interactions.py` 和 `tests/ui/test_workbench.py`。Windows CI 配置在 `.github/workflows/windows.yml`。本地测试覆盖模拟模型、真实子进程、临时仓库、SQLite 与离屏 UI。上线前还需在目标机器验证具体 CLI 版本、登录、模型 ID 和原生工具权限。不要将真实密钥、模型日志或个人项目内容当作测试样例提交。
