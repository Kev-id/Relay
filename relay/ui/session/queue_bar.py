"""排队概览常驻一行，需要时展开逐条撤回。"""

from PySide6.QtCore import QCoreApplication, Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QMenu, QWidget

from .. import theme
from ..labels import turn_label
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
        self.proceed = ActionButton(self.tr("Resume"))
        self.proceed.clicked.connect(self.resume)
        self.recall = ActionButton(self.tr("Withdraw"))
        self.recall.clicked.connect(self._recall)
        for item in (self.proceed, self.recall):
            item.setObjectName("Tool")
        theme.set_icon(self.recall, "undo-2", theme.MUTED, 14)
        row.addWidget(self.summary)
        row.addWidget(self.preview, 1)
        row.addWidget(self.proceed)
        row.addWidget(self.recall)
        self.retranslate()
        from ... import i18n

        i18n.bind(self)
        self.hide()

    def retranslate(self):
        self.proceed.setText(self.tr("Resume"))
        self.recall.setText(self.tr("Withdraw"))
        if self.items:
            self.show_items(self.items, self.paused)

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
        state = self.tr("Paused") if paused else self.tr("Queued")
        self.summary.setText(f"{state} · {len(items)}")
        self.preview.set_full(self._description(items[0]))
        self.summary.setToolTip(
            self.tr("Edit and reorder, pause sending, or withdraw one by one")
        )
        self.recall.setToolTip(
            self.tr("Withdraw the last one · {}").format(self._description(items[-1]))
        )

    def _description(self, turn):
        target = turn.selection.target
        mode = (target.model or target.provider) if target else turn_label(turn.kind)
        if turn.kind in {"plan", "template"}:
            mode = turn_label(turn.kind)
        if turn.selection.files:
            mode += " · " + QCoreApplication.translate("QueueBar", "{} attachments").format(
                len(turn.selection.files)
            )
        return QCoreApplication.translate("QueueBar", "{}  ·  {}").format(
            mode,
            " ".join(turn.text.split())
            or (turn.flow.name if turn.flow else turn_label(turn.kind)),
        )

    def _populate(self):
        self.menu.clear()
        self.menu.setToolTipsVisible(True)
        if not self.paused:
            self.menu.addAction(self.tr("Pause auto-send"), self.pause.emit)
        self.menu.addAction(self.tr("Edit and reorder…"), self.manage.emit)
        self.menu.addSection(self.tr("Pick a message to withdraw"))
        for i, turn in enumerate(self.items, 1):
            text = self.fontMetrics().elidedText(
                self._description(turn), Qt.TextElideMode.ElideRight, 340
            )
            action = self.menu.addAction(f"{i}   {text.replace('&', '&&')}")
            action.setToolTip(turn.text + "\n" + "\n".join(turn.selection.files))
            action.triggered.connect(lambda _=False, item=turn: self.withdraw.emit(item))
