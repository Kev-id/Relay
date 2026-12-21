"""Relay 本地协作工作台。"""

import sys
import tomllib
from pathlib import Path

ASSETS = Path(__file__).resolve().parent
ROOT = Path(sys.executable).parent if getattr(sys, "frozen", False) else ASSETS.parent


def version() -> str:
    with (ASSETS.parent / "pyproject.toml").open("rb") as source:
        return tomllib.load(source)["project"]["version"]
