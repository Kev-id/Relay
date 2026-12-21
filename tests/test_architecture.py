"""用独立解释器检查依赖边界，避免 pytest 已加载的模块污染结果。"""

import subprocess
import sys
from pathlib import Path

import pytest


@pytest.mark.parametrize(
    ("module", "forbidden"),
    [
        ("relay.core.runtime", ["relay.ui", "relay.application", "relay.storage", "sqlite3"]),
        ("relay.storage.runs", ["relay.ui", "relay.application", "relay.core.runtime"]),
        (
            "relay.providers",
            ["relay.ui", "relay.application", "relay.core.runtime", "relay.storage"],
        ),
    ],
)
def test_headless_import_boundaries(module, forbidden):
    probe = """
import importlib
import sys

target, *forbidden = sys.argv[1:]
baseline = set(sys.modules)
importlib.import_module(target)
loaded = set(sys.modules) - baseline
unexpected = sorted(name for name in forbidden if name in loaded)
if unexpected:
    raise SystemExit(f"{target} unexpectedly imports {unexpected}")
"""
    subprocess.run(
        [sys.executable, "-B", "-c", probe, module, "PySide6", *forbidden],
        cwd=Path(__file__).resolve().parents[1],
        check=True,
        timeout=30,
    )
