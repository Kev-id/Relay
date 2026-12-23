## Summary

Describe what this PR changes and why.

## Changes

- 

## Verification

List the commands you ran and their results (mark any live CLI tests explicitly):

- [ ] `uv run --no-sync ruff check relay tests tools`
- [ ] `uv run --no-sync ruff format --check relay tests tools`
- [ ] `uv run --no-sync python -m pytest -q`
- [ ] `uv run --no-sync python -m relay self-test`

## Checklist

- [ ] Changes are focused and include regression tests where applicable.
- [ ] Core, provider, and storage modules remain Qt-free (`tests/test_architecture.py` passes).
- [ ] No local session data (`.relay/`), credentials, or personal paths are included.
- [ ] UI text changes update `relay_zh_CN.ts` and compiled `relay_zh_CN.qm` via `tools.translations`.
