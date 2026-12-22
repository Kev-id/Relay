"""单条回复的沉浸式阅读与目录导航，对话页和结果页共用。"""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QSplitter,
    QVBoxLayout,
)

from .. import theme
from ..widgets.markdown import Markdown
from ..widgets.motion import ActionButton


class HeadingList(QListWidget):
    """按层级缩进的目录列表，点击发出目标位置。"""

    jumped = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("TocList")
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.currentRowChanged.connect(self._emit)

    def load(self, headings: list[tuple[int, str, int]]):
        self.blockSignals(True)
        try:
            self.clear()
            for level, text, position in headings:
                item = QListWidgetItem("    " * (level - 1) + text)
                item.setData(Qt.ItemDataRole.UserRole, position)
                item.setToolTip(text)
                self.addItem(item)
            if self.count():
                self.setCurrentRow(0)
        finally:
            self.blockSignals(False)

    def _emit(self, row: int):
        item = self.item(row)
        if item is not None:
            self.jumped.emit(item.data(Qt.ItemDataRole.UserRole))


class ImmersiveReader(QDialog):
    """把一条回复单独展开：更宽的排版、可选的目录侧栏。"""

    def __init__(self, text: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle(self.tr("Focus reading"))
        self.resize(860, 620)
        self.view = Markdown()
        self.view.setObjectName("ImmersiveBody")
        self.view.show_text(text)
        self.view.document().setDocumentMargin(16)
        self.headings = self.view.headings()

        body = QVBoxLayout(self)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        head = QHBoxLayout()
        head.setContentsMargins(16, 10, 12, 10)
        title = ActionButton(self.tr("Focus reading"))
        title.setObjectName("ImmersiveTitle")
        head.addWidget(title)
        head.addStretch(1)
        close = ActionButton(self.tr("Close"))
        close.setObjectName("Tool")
        theme.set_icon(close, "x", theme.MUTED, 15)
        close.setToolTip(self.tr("Close (Esc)"))
        close.clicked.connect(self.close)
        head.addWidget(close)
        body.addLayout(head)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.toc = None
        if len(self.headings) >= 3:
            self.toc = HeadingList()
            self.toc.load(self.headings)
            self.toc.jumped.connect(self.view.go_to)
            splitter.addWidget(self.toc)
            splitter.setStretchFactor(0, 0)
        splitter.addWidget(self.view)
        splitter.setStretchFactor(1, 1)
        body.addWidget(splitter, 1)
