# Third-party components

[Apache-2.0](LICENSE) covers Relay's own code. Components below retain their respective licenses. The Windows package includes the notices listed here. No provider CLI, account, model or access token is bundled.

## UI and inspiration

- [Lucide](https://lucide.dev/) icons · [ISC and MIT notices](relay/static/icons/LICENSE)
- [AgentFlow](https://github.com/harun-yardimci/agentflow/tree/1da83c3bff21b397b50eef1860cd8bb010afa70b) · product design reference, credited in [NOTICE](NOTICE). Its repository, demo assets and server are not shipped.

## Qt

The Windows app uses unmodified Qt 6.8.3 shared libraries, PySide6 Essentials 6.8.3 and Shiboken6 6.8.3 under the [GNU LGPL v3](licenses/LGPL-3.0-only.txt) and the terms incorporated from [GNU GPL v3](licenses/GPL-3.0-only.txt). Qt is a trademark of The Qt Company Ltd.

- [Qt sources, including qtbase and qtsvg](https://download.qt.io/archive/qt/6.8/6.8.3/submodules/)
- [Qt for Python source, including Shiboken](https://code.qt.io/cgit/pyside/pyside-setup.git/tree/?h=v6.8.3)
- [Qt for Python third-party notices](https://doc.qt.io/qtforpython-6.8/licenses.html) · [Qt module attribution](https://doc.qt.io/qt-6.8/licenses-used-in-qt.html)

You may modify, replace and debug the LGPL libraries, including reverse engineering for debugging modifications. To use a compatible modified Qt build, check out the matching Relay release tag and run `uv sync --locked --group build`. Install the replacement PySide6 and Shiboken wheels in that virtual environment, then run `uv run --no-sync python -m relay` or rebuild with `uv run --no-sync pyinstaller --noconfirm relay.spec`. Use `--no-sync` to keep your replacements. The launcher and build scripts are included in the source repository.

## Runtime and tooling

| Component | Notices |
| --- | --- |
| CPython | [Python](licenses/Python.txt) |
| Validation | [Pydantic](licenses/pydantic.txt), [pydantic-core](licenses/pydantic_core.txt), [annotated-types](licenses/annotated-types.txt), [typing-extensions](licenses/typing_extensions.txt), [typing-inspection](licenses/typing-inspection.txt) |
| File preview | [defusedxml](licenses/defusedxml.txt), [openpyxl](licenses/openpyxl.txt), [et_xmlfile](licenses/et_xmlfile.txt), [pypdf](licenses/pypdf.txt) |
| Syntax highlighting | [Pygments](licenses/Pygments.txt) |
| Packaging | [PyInstaller and its bootloader exception](licenses/pyinstaller.txt) |

Exact Python package versions are recorded in the source tree's `uv.lock`. Windows builds also use platform runtime libraries and libraries shipped with CPython or Qt.
