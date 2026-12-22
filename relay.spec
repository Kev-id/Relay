# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 打包配置。文件名跟随主版本和次版本。"""

import tomllib
from pathlib import Path
from PySide6.QtCore import QSize
from PySide6.QtGui import QImageReader

ROOT = Path(SPECPATH)
version = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["project"]["version"]
series = ".".join(version.split(".")[:2])
icon_path = Path(workpath) / "relay.ico"
reader = QImageReader(str(ROOT / "relay" / "static" / "relay.svg"))
reader.setScaledSize(QSize(128, 128))
if not reader.read().save(str(icon_path), "ICO"):
    raise RuntimeError("无法生成 Windows 应用图标")

a = Analysis(
    ["relay_entry.py"],
    pathex=[str(ROOT)],
    binaries=[],
    datas=[
        (str(ROOT / "models.toml"), "."),
        (str(ROOT / "pyproject.toml"), "."),
        (str(ROOT / "relay" / "static"), "relay/static"),
        (str(ROOT / "relay" / "i18n" / "translations"), "relay/i18n/translations"),
        (str(ROOT / "relay" / "legacy" / "experiment.py"), "relay/legacy"),
    ],
    hiddenimports=[],
    hookspath=[],
    runtime_hooks=[],
    excludes=["tkinter", "pytest", "PySide6.QtWebEngineCore", "PySide6.QtQuick"],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name=f"Relay-{series}",
    icon=str(icon_path),
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
)
