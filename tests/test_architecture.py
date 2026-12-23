"""用独立解释器检查依赖边界，避免 pytest 已加载的模块污染结果。"""

import subprocess
import sys
from pathlib import Path

import pytest

# 包内所有模块都要能独立导入，包括 Runtime 平时不会加载的导出和恢复功能。
PROBE = """
import importlib
import pkgutil
import sys

target, *forbidden = sys.argv[1:]
baseline = set(sys.modules)
module = importlib.import_module(target)
if hasattr(module, "__path__"):
    for info in pkgutil.walk_packages(module.__path__, target + "."):
        if info.name != "relay.core.state":  # 兼容入口显式重导出 SQLite Store
            importlib.import_module(info.name)
unexpected = sorted(set(forbidden) & (set(sys.modules) - baseline))
if unexpected:
    raise SystemExit(f"{target} unexpectedly imports {unexpected}")
"""


@pytest.mark.parametrize(
    ("module", "forbidden"),
    [
        (
            "relay.errors",
            ["relay.application", "relay.core", "relay.storage", "relay.providers"],
        ),
        ("relay.application.outbox", ["relay.storage", "relay.core.runtime", "sqlite3"]),
        ("relay.application.selection", ["relay.storage", "relay.core.runtime", "sqlite3"]),
        ("relay.core", ["relay.application", "relay.storage", "sqlite3"]),
        ("relay.storage", ["relay.application", "relay.core.runtime"]),
        ("relay.providers", ["relay.application", "relay.core", "relay.storage"]),
    ],
)
def test_headless_import_boundaries(module, forbidden):
    shared = ["PySide6", "relay.ui", "relay.i18n", "relay.core.state"]
    subprocess.run(
        [sys.executable, "-B", "-c", PROBE, module, *shared, *forbidden],
        cwd=Path(__file__).resolve().parents[1],
        check=True,
        timeout=30,
    )
