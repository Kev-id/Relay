"""排队概览常驻一行，需要时展开逐条撤回。"""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QMenu, QWidget

from .. import theme
from ..widgets.common import Elided
from ..widgets.motion import ActionButton


class QueueBar(QWidget):
    withdraw = Signal(object)
    resume = Signal()
    pause = Signal()
    manage = Signal()

    def __init__(self):
        super().__init__()
        self.items = []
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        self.summary = ActionButton()
        self.summary.setObjectName("Tool")
        self.menu = QMenu(self)
        self.menu.aboutToShow.connect(self._populate)
        self.summary.setMenu(self.menu)
        self.preview = Elided("")
        self.preview.setObjectName("Muted")
        self.proceed = ActionButton("继续发送")
        self.proceed.clicked.connect(self.resume)
        self.recall = ActionButton("撤回")
        self.recall.clicked.connect(self._recall)
        for item in (self.proceed, self.recall):
            item.setObjectName("Tool")
        theme.set_icon(self.recall, "undo-2", theme.MUTED, 14)
        row.addWidget(self.summary)
        row.addWidget(self.preview, 1)
        row.addWidget(self.proceed)
        row.addWidget(self.recall)
        self.hide()

    def _recall(self):
        if self.items:
            self.withdraw.emit(self.items[-1])

    def show_items(self, items, paused):
        self.items = list(items)
        self.setVisible(bool(items))
        if not items:
            return
        self.paused = paused
        self.proceed.setVisible(paused)
        self.summary.setText(("已暂停" if paused else "排队中") + f" · {len(items)}")
        self.preview.set_full(self._description(items[0]))
        self.summary.setToolTip("编辑和排序、暂停发送或逐条撤回")
        self.recall.setToolTip("撤回最后一条 · " + self._description(items[-1]))

    @staticmethod
    def _description(turn):
        target = turn.selection.target
        mode = (target.model or target.provider) if target else turn.title
        if turn.kind in {"plan", "template"}:
            mode = turn.title
        if turn.selection.files:
            mode += f" · {len(turn.selection.files)} 个附件"
        return f"{mode}  ·  " + (
            " ".join(turn.text.split()) or (turn.flow.name if turn.flow else turn.title)
        )

    def _populate(self):
        self.menu.clear()
        self.menu.setToolTipsVisible(True)
        if not self.paused:
            self.menu.addAction("暂停自动发送", self.pause.emit)
        self.menu.addAction("编辑与排序…", self.manage.emit)
        self.menu.addSection("选择要撤回的消息")
        for i, turn in enumerate(self.items, 1):
            text = self.fontMetrics().elidedText(
                self._description(turn), Qt.TextElideMode.ElideRight, 340
            )
            action = self.menu.addAction(f"{i}   {text.replace('&', '&&')}")
            action.setToolTip(turn.text + "\n" + "\n".join(turn.selection.files))
            action.triggered.connect(lambda _=False, item=turn: self.withdraw.emit(item))
