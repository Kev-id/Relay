# Contributing to Relay

Report issues and patches in either language. Describe the task you want done, current behavior and expected outcome. For UI changes, include before/after screenshots with synthetic data.

## Develop on Windows

Use Python 3.12, uv and Git with `merge-tree --write-tree` support. Tests use temporary repositories, simulated CLIs and offscreen Qt. You do not need model credentials.

```powershell
uv sync --locked --group build --python 3.12
$env:QT_QPA_PLATFORM = "offscreen"
uv run --no-sync ruff check relay tests tools
uv run --no-sync ruff format --check relay tests tools
uv run --no-sync python -m pytest -q
uv run --no-sync python -m relay self-test
```

Run `Remove-Item Env:QT_QPA_PLATFORM` in this shell before starting the interactive desktop. The [engineering guide](HANDOFF.md) maps the main entry points.

## Pull requests

- Keep each change focused. Include a regression test for a bug, especially for cancellation, retries, persistence or permission changes.
- For a new CLI adapter, cover missing executables, read and write modes, structured output and a stopped process. Keep the user's normal login and approval flow.
- Use synthetic project names, code and prompts in examples. Exclude session databases, local configuration, raw CLI output, credentials and personal filesystem paths.
- Describe tests you actually ran. Mark live provider tests explicitly. Those calls can incur charges.
- For sensitive reports, follow [the security policy](https://github.com/Kev-id/Relay/blob/main/SECURITY.md).

## Build a local Windows package

From a clean checkout, run `.\build-exe.cmd`, `.\start-relay.cmd self-test` and `uv run --no-sync python -m tools.package_windows`. This writes a new ZIP from an explicit file list. Never distribute your working `dist` directory. It may contain private data.

To prepare a release, run `python tools/bump_version.py X.Y.Z` with the new version, then `uv lock --offline` with the locked package metadata cached locally. Check the lockfile for unrelated dependency changes and review both Windows scripts. Update `RELEASE.md` and `CHANGELOG.md` for the release.

Before tagging, check third-party notices, run both [acceptance scenarios](docs/validation.md) and test a clean installation. The release job only publishes version tags after the Windows checks pass.
