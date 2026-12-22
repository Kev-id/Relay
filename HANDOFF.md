# Relay 工程交接 · 桌面控制器重构

> 下一位开发者请先读完本节，再读 [AGENTS.md](AGENTS.md)。下方保留英文技术参考。本文记录交接时的代码和验证范围。继续之前用 Git 核对现场，有更新时以当前分支的代码和测试为准。

## 先确认从哪里继续

本轮代码在 **`refactor/desktop-controllers`**，最后一个功能提交为 **`7e27204`**，之后还有交接文档提交。请在这个工作树继续。已整合国际化，不需要再次合并国际化分支。没有发布新版，没有把本轮提交推到 GitHub。

| 本地参照 | 用途 |
| --- | --- |
| `17f1463` | 交接时本地 `main`，旧版公开基线。不能从这里重新做第二阶段 |
| `2ffc3b1` | `refactor/core-boundaries`，会话服务、存储、运行生命周期、消息队列和依赖测试 |
| `c5c27e7` | `integration/desktop-i18n`，包含 `b3d60d2` 的翻译工作及整合修复。比较界面行为时优先用这个基线 |
| `baf9a34` | 请求回调与取消收口至 `application/requests.py` |
| `7e27204` | 七组主窗口混入类退出继承链，改由控制器组合，包含相关测试和翻译文件位置更新 |

在仓库根目录运行以下只读检查。当前分支、合并基线或工作树与预期不同时，先确认是否有新的人工或其他代理改动，不要重置现场。

```powershell
git status --short --branch
git worktree list
git log -6 --oneline --decorate
git merge-base --is-ancestor 7e27204 HEAD
git diff --stat c5c27e7..HEAD
```

`feature/internationalization` 有独立工作树，保留原样。不要批量推送分支或标签，本地另有未公开的早期历史。每个独立修复只暂存相关文件并本地提交。用户本次只安排本地开发和交接。远端推送、合入主线、打版本标签和正式发布留到用户明确安排。提交前检查身份配置，沿用项目的 GitHub noreply 身份，避免修改全局配置或把个人邮箱带到公开历史。

## 产品边界与优先级

Relay 是 Python + PySide6 的 Windows 本地桌面多 CLI 协作工具。用户用聊天提出任务、选择项目和附件、看进度与结果。可以打开本地项目、看差异、审查写入。数模是重要用例，通用能力优先。保持现有产品形态，涉及交互模式的大改先与用户讨论。当前优先级是完成第二阶段的工程收尾，再进入测试和发布准备。不要同时重做首页、增加一批第三方依赖或扩张 Agent 协议。

- **自由协作**和**方案工作流**是两个独立入口。自由协作默认跟总控说话，可以点任务指派。总控提案，用户确认执行 CLI、模型、推理强度、任务和范围。活动页只展示成员状态。工作流模式使用计划、依赖、节点审批和图。保持聊天优先，明确请求用户决定的事项。
- 默认接入本地 CLI。CLI 自己读取相对附件路径、执行原生工具和处理项目。DOCX 等文件的本地解析仅用于预览与离线自检，预览失败不应阻断 CLI。保留 OpenCode 对 DeepSeek、GLM 等的接入路径。避免增加自制的 Agent 文件读写命令或让预览器代替 Agent 理解项目。
- 模型正在回复时允许继续编辑。Enter 冻结该条消息的模型、强度和附件，成功才自动推进下一条。失败、取消、重启均不得自动重放。草稿按模式、工作区和会话隔离。切换语言不能清空输入、触发调用、恢复已撤销的请求或让工作流按钮出现在自由协作页。
- 用户授权限定本次操作。工作树提供修改隔离，权限仍由 CLI 与本机配置控制。不可扩大默认写权限、自动批准后续节点或跳过 Reviewer。只读审查针对指定提交。成员报告和审核意见不能冒充独立验收。不要自动合回用户原分支或清理仍可能需要的分支与工作树。

## 代码地图与数据归属

以下路径相对 `relay/`。当前主窗口只继承 `QMainWindow`。旧 `*_actions.py` 中除 `palette_actions.py` 外的逻辑已迁移。调用方和测试使用明确的对象路径，避免用 `__getattr__`、猴子补丁或大量同名代理方法恢复隐式共享。

| 模块 | 当前职责和可追踪入口 |
| --- | --- |
| `desktop.py`、`ui/window.py` | 桌面启动、安装翻译器、组装 Store 与 Bridge、主窗口导出 |
| `ui/shell/main_window.py` | `_controllers` 建立控制器并连接跨域信号，`_wire_sidebar`、`_wire_session` 连接控件。`activate_session` 处理切换，`poll` 对比序列号，`show_run`、`update_head` 刷新，关闭时处理编辑器、队列、后台 |
| `ui/shell/active.py` | `ActiveSession` 存当前会话标识、快照、序列、项目、模式、选中节点、设置与待确认集合。`draft_key`、`draft()`、`current_pending`、`current` 是请求与草稿入口。不要塞入控件、整个服务或新增业务模块 |
| `application/requests.py` | `Requests.watch` 登记单次回调，重复 ID 报错。`cancel` 先移除再通知 Bridge，关闭时先清空回调。迟到和重复回执被忽略。无自定义处理器的请求也要显式 `watch` 才会走默认报错 |
| `application/bridge.py` | 后台 asyncio 事件循环、请求号和 Qt 信号。保持跨线程时复制运行快照。耗时文件、Git、CLI 操作不可搬到 Qt 主线程 |
| `application/outbox.py` | 无 Qt 的草稿、排队快照、撤回、暂停恢复、失败重排、首页创建迁移策略。`ui/shell/controllers/chat.py` 只负责视图、进度、定时保存和触发请求 |
| `ui/shell/controllers/session.py` | 会话创建、发送、快捷命令、模板、附件、联合评审。创建期间同一首页继续收到的消息随其迁移。此处仍偏大，是后续收敛点 |
| `controllers/models.py` | 模型菜单、选择快照、服务设置和模型列表请求。`selection()`、`stage_choice()`、`choose_files()`、`ready_to_send()` 也在这里。其他 `controllers/` 路径均相对 `ui/shell/` |
| `controllers/workspace.py`、`controllers/runs.py` | 项目选择、文件编辑器、差异、单文件还原，以及运行、节点动作、停止、重试、导出、撤销和检查点 |
| `controllers/history.py` | 历史列表数据、筛选、分组、回收站、任务通知、缓存。通过信号请求激活、停止、导出 |
| `controllers/team.py`、`ui/session/team.py` | 前者协调派工卡、审核、成员操作、差异请求，后者展示状态板并发 Qt 信号。状态板已去掉 `host` 和通过父控件寻找主窗口的调用。`set_run` 由控制器提供快照与进度 |
| `core/sessions/models.py`、`storage/runs.py` | 前者定义快照与 `RunStore` 协议，后者实现 SQLite 迁移、启动恢复和事务写入。`core/state.py` 仅用于旧调用兼容。`storage/json_files.py` 负责原子配置写入 |
| `core/runtime.py`、`core/sessions/service.py`、`core/pipeline/`、`core/team/` | 活跃任务、项目互斥和取消回收，草稿与计划，工作流调度与转换，自由协作及 Git 工作树。`providers/` 负责 CLI 和事件流 |
| `errors.py`、`application/diagnostics.py`、`core/turn.py`、`ui/labels.py` | `Fault` 和 `TurnStage` 是稳定的错误与进度标识，在桌面边界展示。现有部分旧诊断仍为原文。原始 CLI 输出、用户输入、历史记录、路径和模型 ID 不能靠字符串替换来翻译 |

**排查路径示例**。首条消息从 `SessionView.send` 进入 `SessionController.send_text`，交给 `ChatController.enqueue/advance`。首页先发 `create_requested`，`SessionController.create_session` 用原始 draft key 匹配请求，成功迁移后再发 `Bridge.submit_turn`。普通聊天进 Sessions，自由协作进 Teams，已运行的工作流追问进 Runtime。进度和预览由 ChatController 接收，最终回执由 Requests 分发，`Outbox.finish` 校验请求号。只刷新原会话，当前页面已切换时使用历史通知。

## 交接时验证记录

- 在功能提交 `7e27204` 对应的源码上，全量 pytest **398 passed in 110.18s**。Ruff 检查和格式检查均通过，源码 `python -m relay self-test` 通过。新增测试在 `tests/ui/test_requests.py`，覆盖取消和重复回执、关闭后回执、重复注册以及还原确认时切会话。原有 UI 测试已按控制器路径更新。两项团队场景曾引用旧窗口字段，修正测试入口后全量通过。
- 本机 `tools.bench_ui` 临时数据、离屏 Qt、七次预热后样本的中位数为列表 1,000 行 29.0 ms，打开 100 条消息 110.3 ms，追加一条 12.1 ms。与回归测试有并行执行，供复测参考。没有同环境的改动前基线，不据此宣称加速。
- 重新提取 1,092 个源键，无新增、无未完成译文。这个数量只覆盖已经提取的源键。测试校验了 TS、QM 和格式占位符的一致性。尚未逐页完成真人目视验收，未调用真实收费模型，未验证不同真实 CLI 的最新版本和额度。
- 重点文件可先读 `tests/ui/test_conversation.py` 中两种模式并发创建会话的场景、`tests/ui/test_team.py` 的从聊天到集成审查场景，以及 `tests/ui/test_i18n.py` 的切语言场景。先理解现有用户行为，随后在原测试基础上增加边界场景。

## 下一步工作单，按顺序做

### A. 先验证交接点，再处理异步归属

建议第一笔提交只处理状态板请求的跨会话归属。以下为代码走查发现的风险，除标明已覆盖的场景，均需先写复现测试。不要依据文字假定都存在可见错误。

1. 查 `TeamController.request_patch`、`TeamBoard._diff/show_patch/set_run`。当前发请求会禁用按钮，只按会话 ID 判断回执。检查在同一会话从成员 A 切到 B、A 的提交已更新、隐藏看板、切走又切回、请求乱序返回时，旧差异是否弹在错误对象上，按钮是否永远不可点。保留请求 ID、会话 ID、成员编号、提交号，按实际语义检查必要字段。旧回执不得恢复新请求的按钮，失败后能重试。用 Stub 控制完成顺序。
2. 检查 `ModelController._fetch_menu/_close_menu`。快速切换两种 CLI 或打开新菜单后旧请求返回，必须确保当前菜单只显示当前 CLI 的模型。关闭和换服务时取消旧请求，不能吞掉下一条请求的回调。测试同一菜单内连续两次请求、新旧菜单交错、关闭窗口后迟到的失败。首页轮播目前通过 `menu_open` 暂停自动前进，验证所有关闭入口。
3. 继续检查 `RunController.changed/undone/_restored/exported`、`WorkspaceController.revert_one`、`SessionController.edit_plan` 与 `TeamController.control_team`。已对撤销、还原和单文件确认添加快照身份检查，补测确认框打开期间换会话、运行版本改变、提交后换项目等情况。特别核对回调刷新文件树、显示错误和导出默认文件名时使用的是哪一个会话。对会写盘的动作，底层仍应校验版本及路径，不要只靠 UI。
4. 看 `ActiveSession.select`、`MainWindow._restore/poll/show_run` 的状态一致性。当前启动恢复允许先有 run_id 后取得快照。检查删除、恢复、旧回复、后台完成、点历史列表、空会话切模式。确保不把过期状态写回、不丢草稿、不在每次 650 ms 轮询时重绘整个列表。保持后台结果经过 Qt 线程边界，测试中注意 Qt slot 异常可能只写到标准错误。

### B. 继续收敛客户端结构

- 主窗口已没有多重继承，组合后仍有约 780 行，尤其是快捷键、菜单、帮助文本、节点详情切换和分栏布局。优先把快捷键注册与命令面板共用的动作声明整合，保持已有快捷键、可用性判断和切换语言刷新。布局逻辑可逐步放进对应视图。不要为降低行数把原方法照搬到一个新的万能类里。
- `SessionController` 构造目前有十个参数，同时处理会话、模板和命令。先识别可以独立测试的规则，如模板选择、角色选择和可用服务校验。让模板操作和聊天首发各有清晰入口。`ModelController` 同时处理配置弹窗与当前选择，必要时把纯选择策略移入不依赖 Qt 的模块。拆分依据是变更原因和依赖关系。不要引入服务定位器、全局可变字典、大型通用事件总线或只为转发调用而增加的接口。
- 收紧相互直接访问。例子有 `session.py` 读取 `team.dispatch_edits`、多个控制器直接 `chat.save_timer.start()`、主窗口写 `history.sessions_key/notices`。用所有者方法表达“取当前提案”“安排保存”“已读并刷新”。可将 QMainWindow 参数收窄至对话框父控件、状态消息等实际需要的接口。现有控制器构造顺序有意义，不能调回窗口方法去间接访问其它控制器。
- `history.py` 仍有按翻译后的 “Waiting for you” 文字统计待处理数的逻辑，建议从稳定状态计算。检查通知缓存、切语言后进度提示、工作流卡片、中文启动后切英文。新增 Qt 文案必须能被 lupdate 提取。保持 `relay.core`、`relay.providers`、`relay.storage`、`relay.application.outbox` 可脱离 Qt 导入。不要把 Qt 翻译器放进领域层。
- `ui/session/` 仍较大。先读依赖与测试，再决定是否按输入、消息阅读、模板和团队视图拆子包。不要同时改导入路径、产品交互和存储格式。`providers/` 已有原生 CLI 适配，后续检查命令构造、事件解析、可用性和权限差异；只有发现明确重复再提取公共实现。不能把五种 CLI 的权限和输出能力强行视作相同。

### C. 工程验收与性能

- 为上述风险补回归，优先按真实行为断言。覆盖乱序回执、切换中英文、同项目互斥、即时取消、审批、恢复旧库、写入失败后的版本号、旧草稿与回收站。保留 `tests/test_architecture.py` 的独立解释器检测。对 UI 测试使用临时目录和 Stub。跨线程时跑真实 Bridge + SQLite，替换模型调用。Git 测试使用临时仓库。不要通过删除断言、固定语言或增加 sleep 来掩盖错误。
- 比较 `tools/bench_ui.py` 相同输入的预热中位数，另测真实历史库读取、重复开关会话和多次切语言后的内存、定时器、信号连接及子进程清理。基准属于局部测量，不等于端到端速度。若想加 CI 检查，先确保 Windows 环境可重复，再把新测试接入现有 pytest。
- 真机手动抽查中文和英文、不同缩放、小窗口、焦点、快捷键和弹层定位。要能从侧栏切换模式，打开项目，附加含中文路径的 DOCX，选择模型与推理强度，排队、撤回并查看进度。用测试替身验证时明确标记模拟，真实 CLI 是否能解读特定文件另行核验。不要私自消耗用户 CLI 配额或拿用户真实文件做演示。

### D. 打包、发布和长期方向

1. 本轮只改源码，第二阶段没有重新打包。现有 `dist`、桌面入口及上一阶段 `build/i18n-verify/dist/Relay-0.11.exe` 都可能是旧版。调试运行源码，重构稳定后再做独立测试构建。当前 `pyproject.toml` 为 0.11.0，别把旧包或测试包当成 0.12 正式版。
2. 规划 0.12 时统一版本、脚本查找逻辑、包名、示例、发布说明和中英文文档。保留便携 ZIP。Windows 安装程序尚未实现，可评估 Inno Setup 等成熟工具，先处理用户数据路径、升级迁移和卸载保留，避免把数据写到受保护的安装目录。安装包、签名和自动更新是分开的工作。
3. `.github/workflows/windows.yml` 在主线推送、PR 或手动触发时验证；推送匹配的 `v*` 标签且版本检查通过才会发布。当前发布资产为便携 ZIP 和校验文件。发布前验证干净 Windows 环境、解压与启动、历史数据兼容、语言包、回滚路径及许可证。不要动已发布标签。
4. 稳定后再讨论 Relay 的协作内核。关注独立上下文、条件复核、分支证据、Reviewer 独立性、交接压缩和预算控制。自由协作允许总控按需指派，保留用户确认和独立集成分支。数模可作为可选 Skill/Harness 场景评估，例如主线冻结、删减评审、数字与图表溯源，不要把赛题专用规则写死到通用调度器。大规模真实 CLI 试验另行安排。

## 可直接使用的验证命令

在 Windows PowerShell 和仓库根目录执行。先核对 `.venv` 是否可用，缺依赖时按项目说明用 `uv sync --locked --group build --python 3.12`。设置离屏模式只作用于测试进程所在终端。交互调试请另开不带该设置的终端。

```powershell
$env:PYTHONUTF8 = '1'
$env:QT_QPA_PLATFORM = 'offscreen'
.\.venv\Scripts\ruff.exe check relay tests tools
.\.venv\Scripts\ruff.exe format --check relay tests tools
.\.venv\Scripts\python.exe -B -m pytest -q tests/test_architecture.py tests/ui/test_requests.py tests/ui/test_conversation.py tests/ui/test_delivery.py tests/ui/test_team.py tests/ui/test_i18n.py
.\.venv\Scripts\python.exe -B -m pytest -q --tb=short
.\.venv\Scripts\python.exe -B -m relay self-test
.\.venv\Scripts\python.exe -B -m tools.bench_ui
git diff --check
git status --short --branch
```

交互启动用 `.\.venv\Scripts\python.exe -B -m relay`。改动 Qt 翻译源后执行 `.\.venv\Scripts\python.exe -B -m tools.translations`，检查 TS 差异，补齐后执行 `.\.venv\Scripts\python.exe -B -m tools.translations release`。仅移动代码时 TS 行号更新而 QM 没有变化是正常情况。新测试应覆盖翻译键、占位符和语义行为。禁止提交本机配置、会话数据库、日志、附件、密钥或临时构建产物。

---

## Engineering reference · 0.11 series

This iteration delivers a Windows native client. For day-to-day usage see [README](README.md); for getting started and branching workflows see the [User Guide](docs/guide.md). The desktop application does not depend on a browser or a local HTTP server.

## Collaborative Team Mode

The [Usage Guide](README.md) and [Team UI screenshot](docs/screenshots/team.png) correspond to version 0.11. Long-term memory, automatic re-planning of complex dependencies, and unattended joint-debugging are not yet implemented.

- `Turn(kind="team")` enters `Runtime.teams` through Outbox and Bridge. SQLite persists `Run.team`, role assignments, baselines, commits, reviews, and progress. Ongoing conversations reuse the draft-input mechanism; list state is derived separately from `Run.list_status`. On startup only the live session state is restored. Sequence numbers are read together with snapshots; window polling must not overwrite ephemeral conversations of the same version.
- `core/team/protocol.py` parses supervisor role assignments and review receipts. The supervisor exposes no write-authorization interface. `service.py` validates UI actions against visible versions, maintains running members and supervisor side-interjections. Ordinary workflows are mutually exclusive with an active team on the same project.
- `runner.py` spawns an independent CLI per member and reviews commits through separate read-only requests. `patch_complete` of a review is only true for small, non-truncated text diffs. Only authorized dev invocations pass `writable=True`. Pause cancels only that member's CLI; Git operations already in flight must finish before resuming. Re-review and reassignment preserve the worktree; cost depends on the CLI used.
- `git.py` pins the repository, branch, and worktree, and validates paths, file sizes, commit IDs, and worktree cleanliness. Merging uses merge-tree, commit-tree, and fast-forward in an isolated integration directory. Conflicts or version mismatches halt execution. The worktree is not a permission sandbox — do not auto-delete branches the user may still need.
- `ui/session/dispatch.py` handles first-draft assignment and editable confirmation cards. `ui/session/team.py` surfaces CLI status and evidence; `ui/shell/controllers/team.py` bridges to the backend. Integration acceptance is user-triggered through a read-only supervisor. Do not treat a member's self-report or a passing review as proof that the application has independently run the full project test suite.
- Regression entry points are `tests/core/test_team.py`, `tests/core/test_team_cli.py`, and `tests/ui/test_team.py`. Tests use temporary Git repositories, Qt windows, SQLite, and mocked CLI subprocesses — no real services are invoked.

## Startup and Data

- The startup script launches only the version-matching `Relay-0.12.exe`, preferring the dist directory. When only an older build is present it prompts to obtain the correct installer, preventing accidental launches of stale versions. Use `start-relay.cmd self-test` to verify the launcher and installer. If an older instance is still running, exit it cleanly first. Two co-located builds share a single-instance lock. The build pipeline does not wipe `dist`.
- `relay_entry.py` and `python -m relay` both route through `relay/__main__.py`. `desktop.py` owns the QApplication, single-instance lock, configuration, database, and main window. `relay.spec` packages the default model catalog, static styles, icons, and legacy experimental scripts.
- `ROOT` points to the repository root in source mode, and to the executable's directory in packaged mode. `.relay/runs.sqlite3`, `.relay/ui.json`, `.relay/presets/`, `.relay/prefs.json`, `.relay/bookmarks.json`, `.relay/prompts.json`, `.relay/prompt_history.json`, `models.local.toml`, and `agents.local.toml` are all user data. Packaging and self-test must never copy, reset, or mutate production user data. Appearance preferences, bookmarks, and prompts live in separate files that can be reset independently without touching run snapshots.
- On startup, `Store` flips records that were still running at the last abnormal exit to stopped, preventing duplicate paid invocations. New fields default forward-compatibly when reading older records. New-version data is not guaranteed to be readable by older versions.

## Path of a Task

1. `ui/shell/controllers/session.py` handles session creation and switching. Empty sessions persist input and selections per workspace; a new record is written only on the first send, plan-generation, or template application. Follow-up messages during creation migrate with the original session. `ui/shell/controllers/chat.py` connects Qt signals and saves drafts. `application/outbox.py` owns pending requests, paused queues and draft migration for each session.
2. `application/bridge.py` owns the background asyncio event loop. The UI receives results keyed by request ID; deep copies are sent when running objects cross threads. On shutdown it waits for file restoration and cancels unfinished model calls.
3. `core/runtime.py` owns task lifetimes and project exclusion. `core/sessions/service.py` handles drafts and prepares runs. `core/pipeline/transitions.py` applies changes to a run snapshot. `storage/runs.py` implements the `RunStore` contract from `core/sessions/models.py`. `core/drafts.py` assembles the initial task, recent conversation, and relative paths of user-selected files. Versions are checked before and after the model returns so stale replies cannot overwrite newer drafts.
4. `core/blueprint.py` validates and layers plans using Pydantic and the stdlib `graphlib`. `core/review.py` produces the same graph structure as normal plans. An N-person joint review contains N independent proposals, an optional N re-reviews, and one synthesis. With reply enabled, each proposal gains at most one conditional node. A re-review reads only the next candidate; a reply reads only its paired proposal and re-review; the synthesis depends directly on proposals, re-reviews, and replies.
5. `core/pipeline/runner.py` manages the queue and wake-up timing; `node.py` executes individual nodes; `supervisor.py` validates supervisor actions. `planner.py` generates plans and extracts handoff reports; `models.py` defines the return protocol.
6. `providers/pool.py` dispatches uniformly; `providers/cli.py` manages local CLIs and process cleanup; `providers/events.py` consumes Codex, Claude Code, and OpenCode event streams. Gemini CLI and AGY emit JSON and text respectively. `core/workspace.py` handles path validation, snapshots, and Git checkpoints; `delivery.py` handles undo. `results.py` assembles human-readable results; `artifacts.py` exports full ZIP archives.

## Key Constraints

- A task has a maximum of 12 nodes, with 4 running concurrently. At most 3 active tasks share 6 node execution slots. Supervisor wake-up cap is 1–24 per session. This number does not cap total requests or cost.
- New client sessions default to `milestone`. It schedules first when executable nodes exist, and reports when there is nothing runnable or on a user side-interjection. `adaptive` processes events after each batch and is backward-compatible with legacy records. `manual` wakes only on user messages. The user's preference is frozen at session creation.
- Independent nodes do not share the body text of other branches. Direct dependencies receive full output; earlier nodes attach a summary, risks, and up to three verification records. The supervisor primarily reads structured reports. Parallel members may still read the same project files and user-selected documents.
- Legacy plan `when` strings match against upstream body text. New conditions like `{"review":"review_2"}` require an explicit direct dependency, and execute only when all upstream nodes have completed AND that re-review produced an impact-annotated counterexample or pending-item list. Missing or invalid verification records do not trigger replies. Each reply is a fresh CLI invocation, with the proposal passed in via dependency context. Verification records come from Agent self-reports. `core/retrospective.py` handles local aggregation and legacy-record fallback.
- Do not auto-wake the supervisor when only native-authorization is pending. Explicit quota errors are stored in `Step.quota_exhausted`; until the failure is archived, auto-dispatch of new work to the same service and model is halted. An active user follow-up still attempts the call. Sibling branches already running are not aborted.
- Avoid launching concurrent runs on the same or nested projects. Writes are checked against the original version; native execution is serialized and authorized per node. Concurrent edits from native execution and external programs can still affect snapshot attribution. Undo is not a full backup.
- Read-only plans forbid the supervisor from adding new write nodes. When a failed node retries with a different model, instructions and permissions are preserved and the original attempt is stored in `previous`. Re-executing a native node still requires authorization. Copying a draft does not carry over run results, authorizations, or undo records.
- SQLite `runs` stores the current full snapshot; `updates` stores sequence numbers; `session_meta` separately stores list name, pin state, archive flag, tags, and recycle-bin marker (soft-delete is recoverable, hard-delete clears the snapshot). Each session retains at most 120 messages and 12 historical plans. High-frequency logs are coalesced in memory; file changes and terminal states are flushed promptly. Large snapshots still incur full serialization and I/O overhead.

## UI Maintenance

All new tasks integrate only with local CLIs. `Providers.ask`'s `folder` parameter specifies the working directory, and `writable` determines whether to use execution mode — the two are independent. In fixed workflows only execution branches that hold per-node authorization may pass `writable=True`. A temporary directory is used only when no project is present; write mode requires a project. Never manually append directory listings to a CLI, nor parse file-read/write commands from model replies. `read` uses native read-only or plan mode; `native` executes serially and tracks file diffs. The legacy `edit` mode is migrated to `native` during Node validation. A CLI's actual permissions depend on local configuration — in particular, preserve Codex's Windows sandbox settings.

`ui/files/documents.py` and `word.py` exist only for desktop preview and offline self-tests. Project attachments are passed as relative paths only; CLIs need not wait for document parsing. Tests use temporary files and must not ship with user originals.

`model_catalog.py` uniformly reads locally-visible Codex models, `agy models`, and `opencode models`. Caches are segregated by CLI type. The legacy `models.local.toml` imports CLI rows only; new configuration is written separately to `agents.local.toml`. Legacy API identifiers require explicit user re-selection — never silently map them to new services.

`providers/events.py` forwards only tool names, usage, and replies to the UI. A structured stream missing an end event does not count as a successful delivery. `core/drafts.py` extracts the top-level `message` from partial JSON. Outbox routes ephemeral text by request ID and pauses the queue on failure. Single-turn prompts for AGY and Gemini are subject to Windows command-line length limits.

`ui/widgets/markdown.py` and `syntax.py` handle safe rendering and on-demand syntax highlighting. `ui/session/answers.py` lays out only the terminal output currently being viewed. `results.py` shuffles parallel results over local snapshots, keeping them anchored when anonymity is disabled. Citations in `run_actions.py` jump back to the input box of the originating session; the editor supports undo.

`ui/settings/role.py` provides the role and depth selector shared by the node editor and joint-review flows. `ui/session/library.py` handles template lookup and preview; `ui/session/presets.py` centralizes import restrictions and overwrite confirmations. `core/recovery.py` computes the skippable range of read-only failed nodes and re-checks at runtime. Regression tests live in `tests/ui/test_templates.py` and `tests/core/test_recovery.py`.

Side-interjections during a run go through `Runtime.ask_supervisor`. Each request has its own `pipeline/reply.py` receipt on the event loop; only a supervisor reply that includes this specific user message can advance the queue. When cancelling this call, do not cancel other in-flight steps as collateral. Concurrency between auto-reporting and manual side-interjections is covered by `tests/core/test_reply.py`.

`core/progress.py` provides a single, shared node ordering for progress cards, todo switching, and delivery preview. `core/deliverables.py` builds a checklist from completed nodes and `run.applied`; it does not re-read the project during packing. Archiving is still handled separately by `core/artifacts.py`. `tools/package_windows.py` packages only the release whitelist, generates ZIPs from the `pyproject.toml` version, and never overwrites an existing archive of the same version.

`ui/session/scenarios.py` defines two usage scenario groups, each of which invokes the existing plan-editing interface when selected. `settings/quick_picker.py` and `session/commands.py` share the in-window flyout from `widgets/flyout.py`. `widgets/motion.py` handles key feedback and animation preferences. `session/reading.py` manages long-message presentation, the hover action row (copy, cite, bookmark, export), search, and selected-passage collection; `session/immersive.py` provides long-document outlines and immersive reading mode; `session/inspiration.py` is an inspiration inbox; `session/prompts.py` is a frequent-prompts library with ↑ ↓ cycling through input history. `shell/palette.py` provides the Ctrl+K command palette; `shell/notifier.py` flashes the taskbar on completion, failure, and authorization-wait when the window is inactive. Bookmarks, prompts, and appearance preferences are stored in `relay/bookmarks.py`, `relay/prompts.py`, and `config.py` respectively.

Switching models or attachments while queued only updates the local selection. `Bridge.submit_turn` calls `Runtime.configure` on the event loop, re-validating workspace and attachments before issuing a model request — this prevents a subsequent selection from invalidating the current version check. Only progress and callbacks belonging to the current request ID are accepted. Running workflows still receive supplements via `Runtime.message`. `.relay/drafts.json` uses a 500 ms debounced coalesced write, saves immediately on close, and never auto-sends or re-executes a workflow on restart. This file contains private content — never package it.

`tests/ui/test_conversation.py` validates first-send, queueing, recall, cancellation, cross-session behavior, and restart. `tests/ui/test_delivery.py` uses real threads and SQLite, with controllable delayed model responses to verify request ordering and attachment isolation.

`ui/shell/main_window.py` owns lifecycle and page wiring; `session_view.py` switches between conversation, workflow, and empty states. The window wires controllers under `ui/shell/controllers/` and shares selection through `ui/shell/active.py`. `application/requests.py` routes single-use bridge callbacks. Input widgets and message lists live in `ui/session/`; node, graph, file, and model settings each have their own package. `ui/theme/` provides color schemes and fonts; `static/relay.qss` handles general styling.

The session sidebar uses Qt item delegates for rendering. The body initially shows the most recent 20 entries, expanding on demand. File search indexes in a Qt thread pool after a 160 ms debounce; subsequent keystrokes reuse the list. Switching projects discards results from the previous project. F5 re-reads files.

## Desktop translations

English is the UI source language. Qt loads Simplified Chinese from the compiled QM.
Use literal translation keys in widgets. For dynamic labels, keep the source key and
translate it on each refresh. Preserve drafts, queues and the current mode across a switch.

Use `TurnStage` for live progress and `Fault` for structured errors. Translate them
in `ui/labels.py` and `application/diagnostics.py` respectively. Keep external CLI
output, prompts, persisted text and paths intact. For unsupported UI languages,
the desktop falls back to English.

Run `uv run --no-sync python -m tools.translations` to update the TS catalog. Fill
new entries in `relay/i18n/translations/relay_zh_CN.ts`, then run
`uv run --no-sync python -m tools.translations release`. Commit both TS and QM.
Run `tests/ui/test_i18n.py` to check compiled keys, placeholders and switching.

## Pre-Commit Verification

`pyproject.toml` provides the version number. When bumping the major or minor version, update the startup and build script filenames in lockstep. CI self-tests the packaged binary via the startup script. After packaging, run `python -m tools.package_windows` to produce a standalone ZIP and verify the file manifest and CRC. The tool refuses to overwrite an archive with the same name. Ship only inspected ZIPs at release time — never zip up the entire `dist` directory directly.

Run the checks documented in README from the repository root. `python -m tools.bench_ui` uses a temporary database and synthetic data to measure UI latency for 1,000 list items, 100 messages, and a single append — it excludes network, history DB queries, and real model generation. `python -m relay self-test` and the packaged binary's `self-test` both initialize only temporary data, a real Qt window, and an example node graph.

Key tests live in `tests/core/test_collaboration.py`, `tests/sessions/test_draft_context.py`, `tests/ui/test_session_interactions.py`, and `tests/ui/test_workbench.py`. The Windows CI configuration is at `.github/workflows/windows.yml`. Local tests cover mocked models, real subprocesses, temporary repositories, SQLite, and off-screen UI. Before rollout, also validate on the target machine the exact CLI versions, login state, model IDs, and native-tool permissions. Never commit real credentials, model logs, or personal project content as test fixtures.
