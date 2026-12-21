"""Lucide 图标：按主题色重绘并缓存，保证 18/20px 下清晰。"""

from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QByteArray, QSize, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from ... import ASSETS

ICON_DIR: Path = ASSETS / "static" / "icons"

ALIASES = {
    "help": "circle-question-mark",
    "warning": "circle-dot",
    "history": "clock-3",
    "trash": "trash",
}

FILE_CODES = {
    "py",
    "js",
    "jsx",
    "ts",
    "tsx",
    "java",
    "go",
    "rs",
    "c",
    "cc",
    "cpp",
    "h",
    "hpp",
    "cs",
    "rb",
    "php",
    "sh",
    "ps1",
    "sql",
    "json",
    "toml",
    "yaml",
    "yml",
    "ini",
    "cfg",
    "html",
    "css",
    "scss",
}
FILE_TEXTS = {"md", "markdown", "txt", "rst", "log", "csv", "tsv", "tex"}
FILE_IMAGES = {"png", "jpg", "jpeg", "gif", "webp", "svg", "bmp", "ico"}


def _name(name: str) -> str:
    return ALIASES.get(name, name)


@lru_cache(maxsize=512)
def _pixmap(name: str, color: str, size: int, ratio: int = 2) -> QPixmap:
    path = ICON_DIR / f"{_name(name)}.svg"
    try:
        svg = path.read_text(encoding="utf-8").replace("currentColor", color)
    except OSError:
        pixmap = QPixmap(int(size * ratio), int(size * ratio))
        pixmap.fill(Qt.GlobalColor.transparent)
        return pixmap
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    pixmap = QPixmap(int(size * ratio), int(size * ratio))
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    renderer.render(painter)
    painter.end()
    pixmap.setDevicePixelRatio(ratio)
    return pixmap


def icon(name: str, color: str = "#4d4841", size: int = 18) -> QIcon:
    result = QIcon()
    result.addPixmap(_pixmap(name, color, size), QIcon.Mode.Normal, QIcon.State.Off)
    result.addPixmap(_pixmap(name, "#b8b0a1", size), QIcon.Mode.Disabled, QIcon.State.Off)
    return result


def set_icon(button, name: str, color: str = "#4d4841", size: int = 18):
    button.setIcon(icon(name, color, size))
    button.setIconSize(QSize(size, size))
    return button


def file_kind(name: str) -> str:
    suffix = name.rsplit(".", 1)[-1].casefold() if "." in name else ""
    if suffix in FILE_CODES:
        return "file-code"
    if suffix in FILE_TEXTS:
        return "file-text"
    if suffix in FILE_IMAGES:
        return "image"
    return "file"


def file_icon(name: str, color: str = "#7c766c", size: int = 16) -> QIcon:
    return icon(file_kind(name), color, size)
