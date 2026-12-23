"""Maintain UI translation resources: extract, fill, compile.

Usage:
    uv run --no-sync python -m tools.translations              # extract + release
    uv run --no-sync python -m tools.translations release      # compile .qm only
    uv run --no-sync python -m tools.translations fill zh.json # fill zh_CN.ts from JSON

The JSON mapping for ``fill`` maps source text to the translation, optionally
scoped to a context with ``"Context::source"`` keys. The ``.ts`` file stays
the canonical resource; the mapping file is a transient authoring aid.

To add a language: copy ``relay_zh_CN.ts`` to the new code (for example
``relay_ja_JP.ts``), register it in ``relay/i18n/manager.py::_FILES`` and ``config.LANGUAGE_CODES``, then add
the option in the settings dialog.
"""

import json
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TS_FILE = ROOT / "relay" / "i18n" / "translations" / "relay_zh_CN.ts"
SOURCES = (
    "relay/config.py",
    "relay/errors.py",
    "relay/model_catalog.py",
    "relay/i18n",
    "relay/ui",
    "relay/application",
    "relay/desktop.py",
)
SKELETON = (
    '<?xml version="1.0" encoding="utf-8"?>\n'
    "<!DOCTYPE TS>\n"
    '<TS version="2.1" language="zh_CN" sourcelanguage="en_US"></TS>\n'
)


def _tool(name: str) -> str:
    candidates = [
        Path(sys.executable).with_name(f"{name}.exe"),
        ROOT / ".venv" / "Scripts" / f"{name}.exe",
    ]
    for candidate in candidates:
        if candidate.exists():
            return str(candidate)
    found = shutil.which(name)
    if not found:
        raise SystemExit(f"{name} not found. Install PySide6 first (uv sync).")
    return found


def _ensure_ts(path: Path = TS_FILE) -> None:
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(SKELETON, encoding="utf-8")


def _sources() -> list[str]:
    """lupdate's directory mode is unreliable for .py; list files explicitly."""
    files: list[str] = []
    for source in SOURCES:
        path = ROOT / source
        if path.is_file():
            files.append(source)
        elif path.is_dir():
            files.extend(str(item.relative_to(ROOT)) for item in sorted(path.rglob("*.py")))
    return files


def _write_ts(tree: ET.ElementTree):
    body = ET.tostring(tree.getroot(), encoding="unicode")
    TS_FILE.write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE TS>\n' + body, encoding="utf-8"
    )


def extract(destination: Path = TS_FILE) -> None:
    _ensure_ts(destination)
    subprocess.run(
        [_tool("pyside6-lupdate"), *_sources(), "-no-obsolete", "-ts", str(destination)],
        cwd=ROOT,
        check=True,
    )


def fill(mapping_file: Path) -> None:
    _ensure_ts()
    data = json.loads(mapping_file.read_text(encoding="utf-8"))
    tree = ET.parse(TS_FILE)
    filled = 0
    for context in tree.getroot().iter("context"):
        name = context.findtext("name") or ""
        for message in context.iter("message"):
            source = message.findtext("source") or ""
            node = message.find("translation")
            if node is None:
                continue
            text = data.get(f"{name}::{source}", data.get(source))
            if text is None:
                continue
            numerus = node.findall("numerusform")
            if numerus:
                numerus[0].text = text
                for extra in numerus[1:]:
                    extra.text = text
            else:
                node.text = text
            node.attrib.pop("type", None)
            filled += 1
    _write_ts(tree)
    print(f"filled {filled} translation(s)")


def release() -> None:
    subprocess.run(
        [_tool("pyside6-lrelease"), str(TS_FILE), "-qm", str(TS_FILE.with_suffix(".qm"))],
        cwd=ROOT,
        check=True,
    )


def main() -> int:
    _ensure_ts()
    argv = sys.argv[1:]
    if argv and argv[0] == "fill":
        if len(argv) != 2:
            raise SystemExit("usage: python -m tools.translations fill <mapping.json>")
        fill(ROOT / argv[1])
        return 0
    if "release" not in argv:
        extract()
    release()
    print(f"updated {TS_FILE.name} and compiled output")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
