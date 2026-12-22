<p align="center"><img src="relay/static/relay.svg" width="76" alt="Relay"></p>
<h1 align="center">Relay</h1>
<p align="center"><strong>Delegate work to different CLI agents from one Windows desktop app.</strong></p>
<p align="center"><a href="README.zh-CN.md">简体中文</a> · <a href="#run-from-source">Run from source</a> · <a href="CONTRIBUTING.md">Contribute</a></p>

Choose a project and a lead agent, then describe the job in chat. The lead can ask questions and propose assignments. You review the prompt, model, scope and acceptance criteria before starting each worker.

> Ask Codex to fix the free shipping threshold at $50. Only edit cart.py. Have OpenCode review the patch and test results.

![Selecting an agent, reviewing the assignment and tracking a worker](docs/screenshots/relay.gif)

*Demo data in the desktop UI. The source build supports English and Simplified Chinese under Settings → Language. The 0.11.0 beta download predates language switching.*

## Try it

1. Install and sign in to a supported CLI in your terminal. Verify it can answer a simple prompt.
2. [Run from source](#run-from-source) or, when available, download `Relay-0.11.0-win64.zip` from [Releases](https://github.com/Kev-id/Relay/releases). Extract the entire archive to a writable folder and run `start-relay.cmd`. GitHub's source archives do not include the executable.
3. Open **Local agents** at the bottom left and choose a lead. A check mark indicates that the executable was found. A connection test makes a real request.
4. Select a project folder. Ask the lead to delegate a read-only project review or click **Assign task**. Review the [assignment card](docs/screenshots/project.png) and click **Confirm assignment**.

One installed CLI is enough to try multiple roles. Use the credentials and model access you already have in Codex CLI, Claude Code, Antigravity CLI, Gemini CLI or OpenCode. For OpenCode, connect a provider there first and choose its `provider/model` ID in Relay.

## Two ways to work

| Mode | When to use it |
| --- | --- |
| **Free collaboration** | Discuss a task, approve individual assignments and follow the [CLI status board](docs/screenshots/team.png). Read-only analysis works without Git. |
| **Planned workflow** | Set up independent answers, cross-review and synthesis. Edit [dependencies](docs/screenshots/workflow.png) and save repeatable workflows as templates. |

For branch development in free collaboration, select the root of a Git repository with an existing commit and clean tracked files. Use Git with `merge-tree --write-tree` support. Workers edit separate worktrees. A reviewer checks the actual commit before it enters a separate integration branch. Inspect and merge that branch yourself. Worktrees share Git metadata and are not security sandboxes.

## Supported CLIs

| Native executable | How Relay discovers it |
| --- | --- |
| Codex CLI, Claude Code, Antigravity CLI, Gemini CLI | Use each CLI's own sign-in and default model, or pick a different one on the assignment card. |
| OpenCode | Add a provider in OpenCode first, then choose its `provider/model` ID in Relay. This gives access to models such as DeepSeek. |

Actual model, reasoning level and tool permissions depend on the CLI version and your account. See [validation notes](docs/validation.md) for what was tested.

## Privacy and costs

Session data lives in `.relay` next to the executable. Agents may send prompts, files and earlier responses to remote providers. Calls for planning, work and review can each incur charges. Use trusted projects and check permissions before approving. Avoid sharing your entire installation folder.

## Run from source

On Windows with Python 3.12 and [uv](https://docs.astral.sh/uv/), run the following commands.

```powershell
git clone https://github.com/Kev-id/Relay.git
cd Relay
uv sync --locked
uv run --locked python -m relay self-test
uv run --locked python -m relay
```

[Testing and building](CONTRIBUTING.md) · [Engineering notes](HANDOFF.md) · [Validation notes](docs/validation.md) · [Issue tracker](https://github.com/Kev-id/Relay/issues/new/choose)

Relay is distributed under [Apache-2.0](LICENSE). [AgentFlow](https://github.com/harun-yardimci/agentflow) inspired parts of the interaction design. See [NOTICE](NOTICE) and [third-party credits](THIRD_PARTY.md).
