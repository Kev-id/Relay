"""通用小组件与格式化函数。"""

import time

from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QPainter,
    QPen,
)
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .. import theme
from .motion import reduced


def human_time(stamp: float) -> str:
    return time.strftime("%m-%d %H:%M", time.localtime(stamp))


def duration(seconds: float) -> str:
    seconds = max(0, int(seconds))
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        return f"{seconds // 60}m {seconds % 60:02d}s"
    return f"{seconds // 3600}h {seconds % 3600 // 60:02d}m"


def elapsed(start: float, end: float | None) -> str:
    return duration((end or time.time()) - start)


def state_color(state: str) -> str:
    return theme.STATE_COLORS.get(state, theme.DIM)


class Dot(QWidget):
    """状态圆点；运行中带呼吸光晕，等待时有静态外圈。"""

    def __init__(self, state: str = "idle", size: int = 8, parent=None):
        super().__init__(parent)
        self.base = size
        self.state = state
        self.phase = 0.0
        self.timer = QTimer(self)
        self.timer.setInterval(16)
        self.timer.timeout.connect(self._tick)
        self.setFixedSize(size * 3, size * 3)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def set_state(self, state: str):
        if state == self.state:
            return
        self.state = state
        if state == "running" and self.isVisible() and not reduced():
            self.timer.start()
        else:
            self.timer.stop()
            self.phase = 0.0
        self.update()

    def showEvent(self, event):
        super().showEvent(event)
        if self.state == "running" and not reduced():
            self.timer.start()

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)

    def _tick(self):
        if reduced():
            self.timer.stop()
            return
        self.phase = (self.phase + 0.02) % 1.0
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        color = QColor(state_color(self.state))
        box = QRectF(
            (self.width() - self.base) / 2,
            (self.height() - self.base) / 2,
            self.base,
            self.base,
        )
        if self.state == "running":
            ring = QColor(color)
            ring.setAlpha(int(90 * (1 - self.phase)))
            painter.setBrush(ring)
            grow = self.base * (0.4 + self.phase * 1.25)
            painter.drawEllipse(box.center(), grow / 2, grow / 2)
            painter.setBrush(color)
            painter.drawEllipse(box)
            return
        if self.state == "waiting":
            ring = QColor(color)
            ring.setAlpha(60)
            painter.setBrush(ring)
            painter.drawEllipse(box.center(), self.base * 0.95, self.base * 0.95)
        painter.setBrush(color)
        painter.drawEllipse(box)


class Spinner(QWidget):
    """等待中的旋转圆环；16ms 一帧，避免肉眼可见的卡顿。"""

    def __init__(self, size: int = 16, color: str = theme.TEXT, parent=None):
        super().__init__(parent)
        self.setFixedSize(size, size)
        self.color = color
        self.angle = 0
        self.timer = QTimer(self)
        self.timer.setInterval(16)
        self.timer.timeout.connect(self._tick)

    def start(self):
        self.timer.start()

    def stop(self):
        self.timer.stop()
        self.update()

    def _tick(self):
        self.angle = (self.angle + 7) % 360
        self.update()

    def paintEvent(self, event):
        if not self.timer.isActive():
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        ring = QPen(QColor(self.color), 2.0)
        ring.setCapStyle(Qt.PenCapStyle.RoundCap)
        faded = QColor(self.color)
        faded.setAlpha(28)
        ring.setColor(faded)
        painter.setPen(ring)
        rect = QRectF(2, 2, self.width() - 4, self.height() - 4)
        painter.drawEllipse(rect)
        pen = QPen(QColor(self.color), 2.0)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.drawArc(rect, -self.angle * 16, 100 * 16)


class ProgressRow(QWidget):
    """带阶段文案、计时和取消的进度条，用于测试连接与生成流程。"""

    cancel = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.stages: list[tuple[float, str]] = []
        self.started = 0.0
        self.spinner = Spinner(15)
        self.label = QLabel()
        self.label.setWordWrap(True)
        self.label.setStyleSheet(f"color: {theme.TEXT2}; font-size: {theme.SMALL}px;")
        self.clock = QLabel("0s")
        self.clock.setStyleSheet(f"color: {theme.DIM}; font-size: {theme.TINY}px;")
        self.cancel_button = QPushButton(self.tr("Cancel"))
        self.cancel_button.setObjectName("Ghost")
        self.cancel_button.setStyleSheet(f"font-size: {theme.TINY}px; padding: 3px 9px;")
        theme.set_icon(self.cancel_button, "x", theme.MUTED, 13)
        self.cancel_button.clicked.connect(self.cancel)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        row.addWidget(self.spinner)
        row.addWidget(self.label, 1)
        row.addWidget(self.clock)
        row.addWidget(self.cancel_button)
        self.timer = QTimer(self)
        self.timer.setInterval(200)
        self.timer.timeout.connect(self._tick)
        self.hide()

    def start(self, text: str, stages: list[tuple[float, str]] | None = None, *, started=0.0):
        self.stages = list(stages or [])
        self.started = started or time.time()
        self.label.setText(text)
        self._tick()
        self.spinner.setVisible(not reduced())
        if not reduced():
            self.spinner.start()
        else:
            self.spinner.stop()
        self.timer.start()
        self.show()

    def stage(self, text: str):
        self.label.setText(text)

    def stop(self):
        self.timer.stop()
        self.spinner.stop()
        self.hide()

    def seconds(self) -> float:
        return time.time() - self.started if self.started else 0.0

    def _tick(self):
        waited = self.seconds()
        self.clock.setText(f"{int(waited)}s")
        for limit, text in self.stages:
            if waited >= limit:
                self.label.setText(text)


class Pill(QLabel):
    """带底色的小状态标签。"""

    def __init__(self, text: str = "", color: str = theme.GRAY, parent=None):
        super().__init__(text, parent)
        self.setObjectName("Badge")
        self.set_tone(color)

    def set_tone(self, color: str, text: str | None = None):
        if text is not None:
            self.setText(text)
        self.setStyleSheet(
            f"color: {theme.ink(color, 0.88)}; background: {theme.tint(color, 0.13)};"
            f"border-radius: 6px; padding: 2px 8px; font-size: {theme.TINY}px;"
            "font-weight: 650;"
        )


class Chip(QLabel):
    def __init__(self, text: str = "", parent=None):
        super().__init__(text, parent)
        self.setObjectName("Chip")


class Elided(QLabel):
    """单行文本按控件宽度省略，避免长任务名撑坏布局。"""

    def __init__(self, text: str = "", parent=None):
        super().__init__(parent)
        self.full = text
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setMinimumWidth(40)
        self._apply()

    def set_full(self, text: str):
        self.full = text or ""
        self._apply()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._apply()

    def _apply(self):
        super().setText(
            self.fontMetrics().elidedText(
                self.full, Qt.TextElideMode.ElideRight, max(40, self.width())
            )
        )
        self.setToolTip(self.full)


def section(text: str) -> QLabel:
    label = QLabel(text.upper())
    label.setObjectName("Section")
    return label


def divider(vertical: bool = False) -> QFrame:
    line = QFrame()
    line.setObjectName("VLine" if vertical else "HLine")
    if vertical:
        line.setFixedWidth(1)
        line.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
    else:
        line.setFixedHeight(1)
        line.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    return line


def clear_layout(layout):
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            # 立即从父级移除，否则 deleteLater 之前旧控件仍会覆盖新内容。
            widget.hide()
            widget.setParent(None)
            widget.deleteLater()
        elif item.layout() is not None:
            clear_layout(item.layout())


class ScrollBox(QWidget):
    """统一的内边距与纵向布局容器。"""

    def __init__(self, spacing: int = 8, margin: int = 0, parent=None):
        super().__init__(parent)
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(margin, margin, margin, margin)
        self.box.setSpacing(spacing)
