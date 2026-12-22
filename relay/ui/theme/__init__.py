"""克制的中性色主题：纸张背景、居中对话列、清晰层级与轻量浮层。"""

import re
from functools import cache
from string import Template

from PySide6.QtCore import QT_TRANSLATE_NOOP
from PySide6.QtGui import QColor, QFont, QFontDatabase, QPalette
from PySide6.QtWidgets import QApplication, QGraphicsDropShadowEffect

from ... import ASSETS
from .icons import file_icon as file_icon
from .icons import icon as icon
from .icons import set_icon as set_icon

STATIC = ASSETS / "static"
ARROW = (STATIC / "arrow.svg").as_posix()
UP_ARROW = (STATIC / "arrow-up.svg").as_posix()
CHECK = (STATIC / "check.svg").as_posix()

# 所有主视图共用同一套颜色。仅主操作、选中项强调绿色。
BG = "#ffffff"
SURFACE1 = "#ffffff"
SURFACE2 = "#f5f7f8"
SURFACE3 = "#e9eef0"
SURFACE4 = "#dce4e6"
BORDER = "#e3e9eb"
BORDER2 = "#d5dee2"
BORDER3 = "#97aaa9"
TEXT = "#18242f"
TEXT2 = "#3f5060"
MUTED = "#637381"
DIM = "#73828e"
ACCENT = "#087768"
ACCENT_DARK = "#075f56"
ACCENT_BG = "#e1f3ee"
BLUE = "#306ac0"
GREEN = "#097961"
AMBER = "#a7650a"
RED = "#b43d39"
VIOLET = "#7356ac"
ORANGE = "#a85c2b"
GRAY = "#71808e"
USER_BG = "#e9f5f2"
USER_BORDER = USER_BG
USER_TEXT = "#193e3b"
BOT_BG = BG
BOT_BORDER = BG

STATE_COLORS = {
    "draft": MUTED,
    "running": BLUE,
    "completed": GREEN,
    "waiting": AMBER,
    "failed": RED,
    "cancelled": ORANGE,
    "skipped": GRAY,
    "closed": GRAY,
    "idle": "#94a4b0",
}

STATE_BG = {
    "draft": "#f2eee6",
    "running": "#eaf1fc",
    "completed": "#eaf4ee",
    "waiting": "#fbf1dc",
    "failed": "#fbece8",
    "cancelled": "#f9eee5",
    "skipped": "#f1eee7",
    "closed": "#f1eee7",
    "idle": "#f3efe7",
}

STATE_LABELS = {
    "draft": QT_TRANSLATE_NOOP("labels", "To plan"),
    "running": QT_TRANSLATE_NOOP("labels", "Running"),
    "completed": QT_TRANSLATE_NOOP("labels", "Completed"),
    "waiting": QT_TRANSLATE_NOOP("labels", "Waiting"),
    "failed": QT_TRANSLATE_NOOP("labels", "Failed"),
    "cancelled": QT_TRANSLATE_NOOP("labels", "Cancelled"),
    "skipped": QT_TRANSLATE_NOOP("labels", "Skipped"),
    "closed": QT_TRANSLATE_NOOP("labels", "Closed"),
    "idle": QT_TRANSLATE_NOOP("labels", "Pending"),
}

MODE_LABELS = {
    "read": QT_TRANSLATE_NOOP("labels", "Read-only"),
    "native": QT_TRANSLATE_NOOP("labels", "Execute"),
}
RUN_LABELS = {
    "draft": QT_TRANSLATE_NOOP("labels", "Not started"),
    "running": QT_TRANSLATE_NOOP("labels", "Running"),
    "waiting": QT_TRANSLATE_NOOP("labels", "Waiting for you"),
    "completed": QT_TRANSLATE_NOOP("labels", "Completed"),
    "failed": QT_TRANSLATE_NOOP("labels", "Failed"),
    "cancelled": QT_TRANSLATE_NOOP("labels", "Cancelled"),
    "infeasible": QT_TRANSLATE_NOOP("labels", "Infeasible"),
}

BASE = 15
SMALL = 13
MEDIUM = 14
TINY = 12
TITLE = 18

# 外观偏好：字号缩放与正文行距（百分比）。运行时可通过 set_scale 调整。
_SCALE = 1.0
_LINE_HEIGHT = 145
_BASE_SIZES = (BASE, SMALL, MEDIUM, TINY, TITLE)


def font_scale() -> float:
    return _SCALE


def line_height_percent() -> int:
    return _LINE_HEIGHT


UI_CANDIDATES = (
    "Microsoft YaHei UI",
    "Segoe UI",
    "PingFang SC",
    "Noto Sans",
    "Arial",
)
MONO_CANDIDATES = (
    "Cascadia Mono",
    "Cascadia Code",
    "JetBrains Mono",
    "Consolas",
    "DejaVu Sans Mono",
    "Courier New",
)


@cache
def _pick(candidates: tuple[str, ...], fallback: str) -> str:
    families = set(QFontDatabase.families())
    for name in candidates:
        if name in families:
            return name
    return fallback


def ui_family() -> str:
    return _pick(UI_CANDIDATES, "Segoe UI")


def mono_family() -> str:
    return _pick(MONO_CANDIDATES, "Consolas")


CJK_FALLBACKS = ("Microsoft YaHei UI", "Microsoft YaHei", "SimHei", "Segoe UI")


def font(size: int | None = None, bold: bool = False) -> QFont:
    if size is None:
        size = BASE
    item = QFont()
    item.setFamilies([ui_family(), *CJK_FALLBACKS])
    item.setPixelSize(size)
    item.setBold(bold)
    item.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
    return item


def mono_font(size: int | None = None) -> QFont:
    if size is None:
        size = SMALL
    item = QFont()
    item.setFamilies([mono_family(), *CJK_FALLBACKS])
    item.setPixelSize(size)
    item.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
    return item


def mix(color: str, base: str, ratio: float) -> str:
    first, second = QColor(color), QColor(base)
    red = round(first.red() * ratio + second.red() * (1 - ratio))
    green = round(first.green() * ratio + second.green() * (1 - ratio))
    blue = round(first.blue() * ratio + second.blue() * (1 - ratio))
    return QColor(red, green, blue).name()


def tint(color: str, ratio: float = 0.12) -> str:
    return mix(color, "#ffffff", ratio)


def ink(color: str, ratio: float = 0.72) -> str:
    return mix(color, TEXT, ratio)


def state_bg(state: str) -> str:
    return STATE_BG.get(state, STATE_BG["idle"])


def repolish(widget):
    widget.style().unpolish(widget)
    widget.style().polish(widget)


def shadow(widget, blur: int = 30, y: int = 8, alpha: int = 20):
    effect = QGraphicsDropShadowEffect(widget)
    effect.setBlurRadius(blur)
    effect.setOffset(0, y)
    effect.setColor(QColor(40, 32, 22, alpha))
    widget.setGraphicsEffect(effect)
    return effect


def qss() -> str:
    stylesheet = (STATIC / "relay.qss").read_text(encoding="utf-8")
    if _SCALE != 1.0:
        stylesheet = re.sub(
            r"font-size:\s*(\d+)px",
            lambda match: f"font-size: {max(10, round(int(match.group(1)) * _SCALE))}px",
            stylesheet,
        )
    tokens = {name: value for name, value in globals().items() if name.isupper()}
    return Template(stylesheet).substitute(tokens)


def set_scale(scale: float | None = None, line_height: int | None = None, refresh: bool = True):
    """调整字号缩放与正文行距；refresh 时立即重刷所有窗口。"""
    global _SCALE, _LINE_HEIGHT, BASE, SMALL, MEDIUM, TINY, TITLE
    if scale is not None and 0.8 <= scale <= 1.4:
        _SCALE = scale
        BASE, SMALL, MEDIUM, TINY, TITLE = (round(size * scale) for size in _BASE_SIZES)
    if line_height is not None and 110 <= line_height <= 200:
        _LINE_HEIGHT = line_height
    if refresh:
        repolish_all()


def repolish_all():
    app = QApplication.instance()
    if app is None:
        return
    app.setStyleSheet(qss())
    app.setFont(font(BASE))
    for widget in app.topLevelWidgets():
        repolish(widget)


def apply_theme(app: QApplication):
    app.setStyle("Fusion")
    # Qt 的 offscreen 平台在部分 Windows 机器上没有注册任何系统字体。
    if app.platformName() == "offscreen" and not QFontDatabase.families():
        import os
        from pathlib import Path

        fonts = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
        for name in ("msyh.ttc", "msyhbd.ttc", "segoeui.ttf", "segoeuib.ttf", "consola.ttf"):
            if (fonts / name).exists():
                QFontDatabase.addApplicationFont(str(fonts / name))
    _pick.cache_clear()
    from ... import config

    try:
        prefs = config.load_prefs()
    except OSError:
        prefs = {}
    set_scale(prefs.get("font_scale"), prefs.get("line_height"), refresh=False)
    app.setStyleSheet(qss())
    app.setFont(font(BASE))
    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor(BG))
    palette.setColor(QPalette.ColorRole.Base, QColor(SURFACE1))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor(SURFACE2))
    palette.setColor(QPalette.ColorRole.Text, QColor(TEXT))
    palette.setColor(QPalette.ColorRole.WindowText, QColor(TEXT))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor(TEXT))
    palette.setColor(QPalette.ColorRole.Button, QColor(SURFACE1))
    palette.setColor(QPalette.ColorRole.Highlight, QColor("#dce9f8"))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor(TEXT))
    palette.setColor(QPalette.ColorRole.ToolTipBase, QColor(SURFACE1))
    palette.setColor(QPalette.ColorRole.ToolTipText, QColor(TEXT))
    app.setPalette(palette)
