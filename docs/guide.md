# Relay User Guide

[Home](../README.md) · [中文指南](guide.zh-CN.md)

## Free collaboration · Delegate from chat

1. Say "Ask Claude to investigate the search slowdown, find the cause first, don't change code," or click [Assign task](screenshots/delegate.png) to choose a CLI and draft a prompt. The home view only fills out the draft.
2. The lead agent can ask follow-up questions first, then place proposals in [the assignment card](screenshots/project.png). Adjust the CLI, model, reasoning level, prompt and acceptance criteria in the card, or click **Keep discussing**. Sending to the lead calls the lead agent; confirming the assignment launches each member.
3. Use the [CLI status board](screenshots/team.png) to see each member's current action and results. Read-only analysis works without Git. Development tasks confirm the write scope and review CLI before merging reviewed commits into a separate integration branch.

![CLI status board, offline demo](screenshots/team.png)

## Branches and permissions

**Worktrees and delivery**　Use a Git version with `git merge-tree --write-tree` support. First-time branch development requires at least one existing commit in the repository and clean tracked files. Worktrees are created next to the project at `.relay-worktrees/<session-prefix>/` and need extra disk space. Each member only receives files present in the baseline commit; untracked files, ignored dependencies and local secrets are not copied. Attachments must exist in that commit.

During review, Relay generates a diff from the baseline and the member's commit. A complete, small text patch can be checked directly. Binary patches, very long patches or patches with omitted sections need extra scrutiny; send the patch back when evidence is insufficient.

Branch worktrees share Git metadata. Path scope is checked before commit; actual tool permissions are enforced by the local CLI. Only authorise trusted projects and services. Each branch can start at most four development attempts, with a single commit touching at most 100 files and totalling at most 16 MiB after changes. On out-of-scope, conflict or failed review, Relay preserves the state and does not retry automatically.

**The original branch stays untouched.** The CLI status board can open the integration directory or copy the `relay/<session-prefix>/integration` branch name. Once you're satisfied and the original branch is still on the baseline, merge manually with `git merge --ff-only <copied-branch>`. If the original branch has new commits, check the diff first. Relay does not push. Restart, wait for confirmation, then run again. Deleting a session keeps the Git branches and worktrees — inspect with `git worktree list`.

### Let the model read problems or analyse materials

1. Bind a trusted project folder. You can directly prompt "Find the assignments and data in this folder; list each problem with its location." You can also drag project files from the file tree or explorer onto the input box to mark priority materials.
2. Chat, plan, run the lead agent and each node all launch the selected CLI in the workspace. Relay only passes relative attachment paths. Each agent chooses its own tools; whether it can read images, spreadsheets and formulas depends on its model, permissions and local environment.
3. For side-by-side comparison, open **Joint review** and pick members. Expand the pre-run check to verify participating agents and file permissions. To run experiments or save results, choose **Native execution** in the plan editor and authorise once the node is reached.

The desktop preview supports DOCX, XLSX, PPTX and text-based PDF. The preview has its own size limits; files it cannot preview can still be handed to the agent. Always verify recognition results for formulas, images and scans.

### Choosing agents and models

Click the model button next to the input box to search by agent or by specific model. Codex reads local cached models; AGY and OpenCode refresh their CLI lists. Other CLIs use defaults, aliases or manually entered model IDs. Actual availability is determined by each CLI. Refresh results are cached locally only.

- **Using DeepSeek or GLM**　First connect the provider inside OpenCode (e.g. `/connect`), then pick OpenCode in Relay, pull its models and select the matching `provider/model`. You can also add multiple OpenCode entries under Local agents, each with a different model and name. See [OpenCode integration](https://api-docs.deepseek.com/zh-cn/quick_start/agent_integrations/opencode/).
- **Upgrading from 0.7**　CLI settings from the old `models.local.toml` are still readable. Legacy HTTP services are not loaded any more and the old file is preserved. API nodes in old plans need a fresh agent choice; failed nodes can retry with another model. Old file proposals become per-authorisation execution steps.

### Starting from a question

In **Planned workflow**, click **Compare two approaches** on the home cards. It loads a read-only joint review — no project binding needed. Enter the question, check the services and division, then click **Run**. If only one service is available, both viewpoints use it. The other cards cover development, research writing, deep review, modelling exercises and project modification. Hovering, typing or manually paging a card pauses the carousel; you can reduce animations in Settings.

### Waiting and writing at the same time

- **Next message**　While waiting for a reply you can still type, switch model, adjust reasoning effort, add attachments or queue another plan. Enter adds to this session's queue. Each entry remembers the service, model, effort and attachment paths it was sent with; file paths are re-validated on send. Note that switching services sends recent conversation from this session as context to the new service.
- **Queue and withdraw**　After the previous step succeeds the queue continues in order, even if you switch sessions. Click **Withdraw** to pull the last queued entry back; typing is preserved in the input box when present. Click the queue counter to withdraw entries one by one or pause auto-send. The queue pauses when a step stops or fails — before resuming, review and remove entries that need rewriting. An already-started workflow keeps its original division; follow-up text is handled by the running lead.
- **Generation progress**　The status bar shows the model, stage, elapsed time and stop entry for the current request. When the service has not returned content it shows **Waiting for response**. CLI, planning and execution steps display their result once output completes. The left-side task entry jumps to progress, confirmations and completion messages of other sessions.
- **Reply preview**　Codex, Claude Code and OpenCode can surface tool activity and recognisable conversation text when structured events are provided. The live preview does not advance the send queue. A failure clears the preview and pauses the queue.
- **Drafts and attachments**　Dragging a project folder binds the workspace. Dragging project files from the file tree or explorer adds attachments to the input box; click a filename to remove it. Unsent text, queue entries and attachment paths are stored as plain text in local `.relay/drafts.json` — you need to manually resume after restart. Do not enter secrets or share this file.
- **Reading replies**　The find box counts matching messages; Enter / Shift+Enter move back and forth; Esc closes. Long replies can be expanded; you can copy the full Markdown or individual code blocks. Short code in common languages is syntax-highlighted. The final answer appears directly in chat. When the flow has multiple end points you can switch between them; Ctrl+F searches all answers.

Click the queue counter → Edit and sort to review attachments, model and effort for each entry, edit the body, move up, move down or remove. Opening the editor only pauses the queue and keeps the generating reply. If the previous step fails while editing, the failure message stays at the front and the queue stays paused.

### Custom joint review

> Add batch export to the inventory system. Propose two approaches and compare peak database pressure, failure recovery and maintenance cost. Don't write code — list the smallest experiment that can distinguish the two.

Pick 2 to 4 participants. They can use different CLIs or the same service with different model IDs. Each participant answers independently; cross-review has each agent read another participant's answer; finally a lead model synthesises candidates, evidence and disagreements. Joint review is read-only by default and does not require a project.

**Respond to challenge** is off by default. It becomes available after enabling cross-review with 2 or 3 members. When a review reports counterexamples or items to verify and points to a concrete impact on the decision, Relay sends the original proposal and that review back to the authoring agent for at most one response. Nodes without valid review records skip the response step; the final synthesis still sees the original proposal and the skip reason. The base two-participant flow has 5 node calls; enabling responses can add up to 2 more. Lead summaries and retries are counted separately. A four-participant full-cross configuration would exceed the 12-node limit, so four-participant reviews use regular cross-review instead.

Use **Result comparison → Retrospective** to see how verdicts were reached, counterexamples, items to verify, authorisation count and usage. Retrospective reads the local snapshot and does not consume quota. When old tasks lack structured review records, the report falls back to risks mentioned in the lead summary. Trace evidence back through the node's **Report** panel. Review records are provided by agents; important decisions still need to be checked against the original materials.

When only native authorisation is left, the client shows the confirmation entry directly and you still authorise each step individually. When a CLI clearly reports quota exhaustion, the current flow pauses dispatching nodes that use that service+model; other runnable branches continue. You can **Retry with another model** on the failed node or wait for quota to reset. In-flight parallel requests may hit quota errors at the same time. When a CLI only returns a generic error, Relay cannot determine whether it was a quota issue.

In the joint-review setup you can assign each member a role and supported reasoning depth — for example, one checks evidence, one looks for counterexamples, one estimates cost. Tick **Save as template** to store this configuration; open the template library with Ctrl+Shift+T, search by name, step or service, check permissions and load. Imports support flow JSON up to 1 MB and 12 nodes. Check templates for private data in instructions before sharing.

Read-only review failures can be retried individually. When other valid answers exist and dependencies allow, you can also **Skip** the failed node. Affected steps are listed before confirming; the synthesis and report mark missing items. Write- or command-execution flows do not offer this option.

- When **Anonymous comparison** is enabled, the first batch of completed parallel answers are shuffled and titles, services and usage are hidden — untick to reveal them in place. The body is not rewritten and may still contain identity clues.
- Ctrl+F searches, F3 and Shift+F3 move back and forth across the two columns. Supports sync scrolling, copying originals, viewing previous attempts and exporting Markdown. Highlight text and click **Quote** to bring it back into the input box, preserving the current draft; send after confirming. When nothing is highlighted, the entire reply is quoted.

The exported report only summarises steps with content; model answers themselves may still contain sensitive references. The **full ZIP** additionally includes requests, run records and change information — review before sharing.

## How to pick a workflow

| Goal | Where to start |
| --- | --- |
| Custom division of labour | Describe the number of participants, roles and acceptance criteria, then click Generate plan. Use Edit plan to change nodes, dependencies, services or confirmation points |
| Only compare answers | Joint review, cross-review off |
| Discuss first, then write | Parallel discussion, confirm at synthesis |
| Change code and review it | Develop and review — pick an agent with command permissions for execution/test nodes |
| Writing, research and modelling | Research writing, deep review or modelling exercise. Human-verified sources, calculations, results and submission rules |
| Save your team's workflow | Save template or export JSON from the plan editor. You can also import JSON from the editor |

- **Reuse and resume**　Copy any session to a new draft from the top-right action — goal, plan and project are kept; results and authorisations are reset. Drafts keep up to 12 old plan versions that you can restore as new revisions.
- **Failure recovery**　Failed nodes can be retried individually, or retried with another model. A full retry processes failed or cancelled nodes. Before switching models, confirm the new service can read the relevant materials.
- **Manage sessions**　Right-click the list to rename, pin or archive. The filter buttons on the right of the search box show pending, running, drafts, completed or archived sessions.
- **Control call volume**　The **Critical moment** setting lets ready nodes execute first and merges reports when idle. You can also choose to report after each batch, or only wake up when you send a message. New sessions default to **Critical moment**. Each task can cap the total lead-agent wake-up count; nodes, draft chat, planning and retries are called separately. Usage counts actual runtime data returned by the service, not a cost cap.

## Handling disagreements and deliverables

- **Pending items**　The progress card can expand the division of labour. Other confirmation items appear directly in the card. Click the row or press F6 to switch; the sidebar preserves drafts for each item. Draft comments are only kept until the client closes. Failed nodes can retry with another model from the sidebar. Native execution may have written to the project even if it failed — re-authorisation is requested before retrying.
- **Follow-up to lead agent**　Follow-up messages during a workflow also wait for the previous reply. The **Stop** button on the progress bar only aborts this follow-up; other nodes keep running. The top-right **Stop** ends the whole run.
- **Delivery bundle**　Ctrl+Shift+E previews and lets you select delivery content. By default completed answers at terminal dependency nodes are included; other completed outputs and snapshot files can be hand-selected. Selected answers go under `answers/`, files under `files/`. Files come from the runtime snapshot; later external edits are not included. Deleted, withdrawn or non-snapshot files do not appear. Always verify output and binary files for shareability.
- **Complete record**　Ctrl+E is for personal archiving and retrospective. Contains raw records, session data, prompts, context, attachment paths and file diffs — likely to contain private data; inspect every item before sharing.

## Files, permissions and privacy

| CLI | Analysis mode | Per-authorisation execution |
| --- | --- | --- |
| Codex | read-only | workspace-write |
| Claude Code | plan | acceptEdits |
| Antigravity | plan | accept-edits |
| Gemini CLI | plan | auto_edit |
| OpenCode | plan | build |

- **Only bind trusted folders.** From the draft conversation onwards the CLI can read the project. Selected attachments only mark priority materials. CLIs may run project- or user-configured tools, hooks and plugins; the exact boundary is determined by each local CLI's permission policy. Plan mode does not guarantee OS-level read-only isolation.
- Pre-run authorisation applies to a single attempt of the current execution node. Relay does not skip CLI internal approvals on your behalf. Non-interactive operations that need further approval may fail. Analysis-only workflows do not let the lead agent add execution nodes on its own.
- You can undo all or individual file changes after the run ends. Changes detected as external modifications are skipped. Common credentials, links and oversize files may not appear in snapshots. Single files cap at 8 MB; the full native snapshot caps at 96 MB; native changes exceeding 100 files or 16 MiB cannot be undone fully.
- You can enable Git checkpoints in Settings — only tracked files are covered. Restoring a checkpoint overwrites later workspace changes to those files. For critical projects, back up or commit independently.
- New agent configurations go into `agents.local.toml` next to the executable; sessions live under `.relay/`. In source mode ROOT points at the repository; packaged builds point at the exe directory. Secrets are managed by each CLI. Never commit local data or paste secrets into prompts.

## Keyboard shortcuts

| Action | Shortcut |
| --- | --- |
| New session / Focus input / Search sessions | Ctrl+N / Ctrl+K / Ctrl+P |
| Quick commands | `/` in empty input or Ctrl+/ |
| Find in current conversation / Jump to latest | Ctrl+F / Ctrl+End |
| Joint review / Result comparison | Ctrl+Shift+R / Ctrl+Shift+O |
| Workflow template library | Ctrl+Shift+T |
| Workflow / Conversation | Ctrl+B / Ctrl+Shift+B |
| Session list / Workspace files | Ctrl+1 / Ctrl+2 |
| Next pending item / Undo this change | F6 / Ctrl+Shift+Z |
| Choose delivery content / Export complete record | Ctrl+Shift+E / Ctrl+E |
| Refresh / Help | F5 / F1 |
