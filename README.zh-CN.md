<p align="center"><img src="relay/static/relay.svg" width="76" alt="Relay"></p>
<h1 align="center">Relay</h1>
<p align="center"><strong>在同一个桌面窗口里，给不同的 CLI 分工，检查它们的结果。</strong></p>
<p align="center"><a href="README.md">English</a> · <a href="#从源码启动">源码启动</a> · <a href="docs/guide.zh-CN.md">使用指南</a> · <a href="CONTRIBUTING.md">参与开发</a></p>

Relay 是一款 Windows 桌面应用。选好项目和总控，像聊天一样交代工作。总控可以先问你几个问题，再把具体分工交给你确认。

> 让 Codex 修复满 50 元包邮的边界问题，限定只改 cart.py。请 OpenCode 检查补丁和测试结果。

![在自由协作里选择 CLI，完善提示词，确认后查看状态板](docs/screenshots/relay.gif)

*客户端界面演示，使用示例数据。源码版可在「设置 → 语言」选择简体中文、英文或跟随系统。已发布的 0.11.0 测试包仅支持中文。*

## 第一次使用

1. 在终端安装并登录至少一个支持的 CLI。先确认它能独立完成一次简单对话。
2. 先按下方[源码启动](#从源码启动)步骤运行。若 [Releases](https://github.com/Kev-id/Relay/releases) 已提供 `Relay-0.11.0-win64.zip`，完整解压到可写目录，双击 `start-relay.cmd`。GitHub 自动生成的 Source code 压缩包只含源码。
3. 打开左下角的 [本机 Agent](docs/screenshots/agents.png)，选择总控。绿色勾只表示找到了程序。**测试连接会消耗模型额度**。
4. 打开一个项目，点 [任务指派](docs/screenshots/delegate.png)，或直接输入「让另一个 CLI 只读检查这个项目，告诉我测试从哪里开始」。在 [确认卡](docs/screenshots/project.png) 里核对提示词和执行权限，再启动成员。

没有 Git 仓库时也能聊天、分析材料和委派只读任务。只有一个 CLI 时，可以让同一个 CLI 分别承担执行与评审。

## 选哪种模式？

| 你想做的事 | 推荐入口 | 你能控制什么 |
| --- | --- | --- |
| 先聊需求，过程中随时找另一个 AI 帮忙 | **自由协作** | 逐项确认 CLI、模型、思考强度、提示词和验收条件。在 [状态板](docs/screenshots/team.png) 看每项任务的进度。 |
| 让多个 AI 独立解题、交叉审阅、汇总结论 | **方案工作流** | 检查[节点依赖](docs/screenshots/workflow.png)、修改角色与读写模式，再运行。常用方案可存为模板。 |

**自由协作中的代码变更**使用独立 Git 工作树。成员提交后，Reviewer 针对该提交检查差异。通过后才合入独立集成分支。原分支由你决定何时合并。详见[分支与权限](docs/guide.zh-CN.md#分支与权限)。

## 支持的 CLI

| 本机程序 | 选择方式 |
| --- | --- |
| Codex CLI、Claude Code、Antigravity CLI、Gemini CLI | 使用各自的登录与默认模型，也可在确认卡里指定模型。 |
| OpenCode | 先在 OpenCode 中连接服务，再选择 `provider/model`。可借此使用 DeepSeek 等模型。 |

实际模型、思考档位和工具权限取决于 CLI 版本和账号。详见[本次实测与已知限制](docs/validation.md)。

## 本地数据与费用

会话和配置保存在程序旁的 `.relay`。**本地运行仍可能产生网络请求**。所选 CLI 可能把提示词、代码、文件内容和上游输出发送到对应服务。总控、执行和审查都可能单独计费。只打开可信目录，授权前检查文件范围。不要把自己的 `dist` 目录整体打包分享。

## 从源码启动

在 Windows 上安装 Python 3.12 和 [uv](https://docs.astral.sh/uv/)，然后运行以下命令。

```powershell
git clone https://github.com/Kev-id/Relay.git
cd Relay
uv sync --locked
uv run --locked python -m relay self-test
uv run --locked python -m relay
```

[开发与测试](CONTRIBUTING.md) · [工程说明](HANDOFF.md) · [报告问题](https://github.com/Kev-id/Relay/issues/new/choose)

Relay 采用 [Apache-2.0](LICENSE)。感谢 [AgentFlow](https://github.com/harun-yardimci/agentflow) 对产品设计的启发。图标与第三方组件见 [NOTICE](NOTICE) 和 [第三方说明](THIRD_PARTY.md)。
