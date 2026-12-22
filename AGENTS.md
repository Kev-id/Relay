# Working on Relay

Relay is a local Windows desktop app built with Python 3.12+, PySide6 and asyncio.
Read [HANDOFF.md](HANDOFF.md) for the product flows and [CONTRIBUTING.md](CONTRIBUTING.md)
for the development setup. Keep changes small enough to review independently.

## Where behavior belongs

- `relay/desktop.py` assembles the desktop. `ui/` renders state and handles gestures.
  Keep widget updates on the Qt thread. Prefer a small state object with explicit
  inputs over adding another mixin or passing the whole window into a service.
- `application/bridge.py` owns the background loop. Match responses to the original
  request and session even when the user switches views. Copy live runs before
  handing them to the UI. Keep queue policy independent of widgets and timers.
- `core/runtime.py` owns active tasks, cancellation and project exclusion.
  `core/sessions/service.py` handles drafts, selections and starting a saved plan.
  `core/pipeline/transitions.py` changes a snapshot. The runtime schedules and saves it.
  `core/team/` owns free collaboration, including worktree and review rules.
- `core/sessions/models.py` defines snapshots and the `RunStore` protocol.
  `storage/runs.py` implements SQLite persistence and startup recovery.
  `storage/json_files.py` handles atomic JSON files. Keep `core/state.py` as a
  compatibility import path. New callers should import from the owning module.
- `providers/` implements the native CLI adapters and event streams. Keep file
  access in the CLI. Desktop document previews must stay out of model requests.

## Invariants to preserve

- Core, providers and storage run without Qt. Keep translation and layout in the
  presentation layer. Use stable values for decisions, CLI protocols and stored
  records. Preserve user text, file paths, model IDs and agent output verbatim.
- Freeze a turn's selection on enqueue. Only success advances a queue automatically.
  Restored queues remain paused. A late reply cannot revive a deleted session.
- Keep native write approval scoped to the reviewed operation. Preserve project
  exclusion, revision checks and cancellation cleanup. A worktree is not a sandbox.
- Read older local data with defaults. Advance the saved revision only after a
  successful commit. Use temporary directories and stub providers for tests.

## Verification

Run targeted tests first, then the same offline checks used by CI.

```powershell
uv run --no-sync ruff check relay tests tools
uv run --no-sync ruff format --check relay tests tools
uv run --no-sync python -m pytest -q
```

For dependency changes, check `tests/test_architecture.py` in a clean interpreter.
For desktop behavior, exercise both session modes. If packaging changes, also run
the Windows build and packaged self-test described in [RELEASE.md](RELEASE.md).

Check `git status` and `git worktree list` before editing. Keep unrelated changes,
local session data, credentials and generated builds out of commits. Use explicit
branch and tag names when publishing. A version tag triggers the release workflow.
