"""短促、可打断的交互动效。仅在活动期间重绘，不改变控件的布局尺寸。"""

from PySide6.QtCore import QEasingCurve, QPoint, QPropertyAnimation, Qt, QVariantAnimation
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QApplication,
    QPushButton,
    QStyle,
    QStyleOptionButton,
    QStylePainter,
)


def reduced() -> bool:
    return bool(QApplication.instance().property("reduceMotion"))


class ActionButton(QPushButton):
    """复用 Qt 的焦点、快捷键和无障碍状态，悬停和按压由同一条曲线衔接。"""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._level = 0.0
        self._fade = QVariantAnimation(self)
        self._fade.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._fade.valueChanged.connect(self._frame)
        self.pressed.connect(lambda: self._animate(1.0, 70))
        self.released.connect(lambda: self._animate(0.52 if self.underMouse() else 0.0, 135))

    def _frame(self, amount):
        self._level = amount
        self.update()

    def _animate(self, goal, duration):
        self._fade.stop()
        if reduced() or not self.isVisible() or not self.isEnabled():
            self._frame(0.0)
            return
        self._fade.setDuration(duration)
        self._fade.setStartValue(self._level)
        self._fade.setEndValue(goal)
        self._fade.start()

    def enterEvent(self, event):
        super().enterEvent(event)
        self._animate(0.52, 120)

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self._animate(0.0, 145)

    def hideEvent(self, event):
        self._fade.stop()
        self._level = 0.0
        super().hideEvent(event)

    def paintEvent(self, event):
        if reduced() or not self.isEnabled():
            super().paintEvent(event)
            return
        option = QStyleOptionButton()
        self.initStyleOption(option)
        option.state &= ~(QStyle.StateFlag.State_MouseOver | QStyle.StateFlag.State_Sunken)
        painter = QStylePainter(self)
        painter.drawControl(QStyle.ControlElement.CE_PushButton, option)
        if self._level > 0.001:
            accent = self.objectName() in {"Send", "Primary", "Stop"}
            tint = QColor("#002d27" if accent else "#216e63")
            tint.setAlpha(round((62 if accent else 37) * self._level))
            radius = self.height() / 2 if self.objectName() in {"Send", "Stop"} else 8
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(tint)
            painter.drawRoundedRect(self.rect(), radius, radius)
        painter.end()


def slide_in(widget, destination: QPoint, offset: int):
    """移动独立浮层，避开布局重算和整窗透明度特效。"""
    widget.move(destination)
    widget.show()
    widget.raise_()
    if reduced():
        return
    animation = QPropertyAnimation(widget, b"pos", widget)
    animation.setStartValue(destination + QPoint(0, offset))
    animation.setEndValue(destination)
    animation.setDuration(125)
    animation.setEasingCurve(QEasingCurve.Type.OutCubic)
    animation.start(QPropertyAnimation.DeletionPolicy.DeleteWhenStopped)
