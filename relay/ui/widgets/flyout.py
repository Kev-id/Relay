"""锚定在按钮附近的窗口内选择栏。键盘和鼠标都不需要进入模态循环。"""

from PySide6.QtCore import QEvent, QPoint, Qt, Signal
from PySide6.QtWidgets import QApplication, QFrame, QWidget

from .. import theme
from .motion import slide_in


class Flyout(QFrame):
    dismissed = Signal()

    def __init__(self, anchor: QWidget):
        super().__init__(anchor.window())
        self.anchor = anchor
        self._open = False
        self.setObjectName("Flyout")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        theme.shadow(self, blur=25, y=4, alpha=29)
        self.hide()

    def reveal(self, width: int, height: int):
        host = self.parentWidget()
        origin = self.anchor.mapTo(host, QPoint())
        top = origin.y() - 8
        bottom = origin.y() + self.anchor.height() + 8
        above = top >= height + 10 or top >= host.height() - bottom
        available = top if above else host.height() - bottom
        self.setFixedSize(min(width, host.width() - 24), min(height, available - 10))
        x = max(12, min(origin.x(), host.width() - self.width() - 12))
        y = top - self.height() if above else bottom
        self._open = True
        slide_in(self, QPoint(x, y), 6 if above else -6)
        QApplication.instance().installEventFilter(self)

    def hideEvent(self, event):
        QApplication.instance().removeEventFilter(self)
        super().hideEvent(event)
        if self._open:
            self._open = False
            self.dismissed.emit()
            self.deleteLater()

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Escape:
            self.hide()
            self.anchor.setFocus()
            return True
        if kind == QEvent.Type.MouseButtonPress:
            if (
                isinstance(watched, QWidget)
                and watched is not self
                and not self.isAncestorOf(watched)
            ):
                self.hide()
                return watched is self.anchor
        if watched is self.parentWidget() and kind in (
            QEvent.Type.Resize,
            QEvent.Type.WindowDeactivate,
        ):
            self.hide()
        return False
