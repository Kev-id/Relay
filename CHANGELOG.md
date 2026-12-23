# Changelog

All notable changes to Relay are documented in this file.

## [0.12.0] - 2026-12-23

### Added
- Bilingual desktop UI (English source and Simplified Chinese via Qt `.ts`/`.qm` translations) with live language switching in Settings.
- Modular desktop controller architecture (`relay/ui/shell/controllers/`), explicit application outbox/selection policies, and SQLite run storage boundary (`relay/storage/`).
- Architecture boundary test (`tests/test_architecture.py`) verifying headless modules remain Qt-free.
- Structured application `Fault` diagnostics (`relay/errors.py`, `relay/application/diagnostics.py`).
- Bilingual documentation (`README.md`, `README.zh-CN.md`, `docs/guide.md`, `docs/guide.zh-CN.md`) and contributor guidance (`AGENTS.md`, `HANDOFF.md`).

### Fixed
- Async request routing, stale-reply protection, and soft-delete safety across session switches.
- Queue advancement, restoration pause behavior, and turn selection freezing on enqueue.
- Synchronized `uv.lock` version metadata and Windows release notes for `0.12.0`.

## [0.11.0-beta] - 2026-12-21

### Added
- Initial Windows desktop public beta (`Relay-0.11.exe` packaged via `start-relay.cmd`).
- Free collaboration mode with lead-agent task assignment cards, CLI status board, isolated Git worktrees, and commit-pinned review before integration.
- Planned workflow mode with visual node board, dependencies, cross-review, synthesis, and reusable workflow templates.
- Native CLI adapters for Codex CLI, Claude Code, Antigravity CLI, Gemini CLI, and OpenCode with local model catalog discovery.
- Offline self-test (`python -m relay self-test`), packaged release builder (`tools/package_windows.py`), and Windows GitHub Actions CI/release workflow.
