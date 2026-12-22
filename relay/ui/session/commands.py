"""斜杠与 Ctrl+/ 共用的命令栏。键盘操作不改动原始草稿。"""

from PySide6.QtCore import QEvent, QSize, Qt
from PySide6.QtWidgets import QLineEdit, QListWidget, QListWidgetItem, QVBoxLayout

from .. import theme
from ..widgets.flyout import Flyout


class CommandMenu(Flyout):
    def __init__(self, anchor, actions):
        super().__init__(anchor)
        self.actions = actions
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 8)
        self.search = QLineEdit()
        self.search.setObjectName("SessionSearch")
        self.search.setPlaceholderText(
            self.tr("Type a command or keyword · ↑↓ to choose, Enter to run")
        )
        self.search.textChanged.connect(self.populate)
        self.search.returnPressed.connect(lambda: self.choose(self.choices.currentItem()))
        self.choices = QListWidget()
        self.choices.setObjectName("QuickChoices")
        self.choices.setIconSize(QSize(16, 16))
        self.choices.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.choices.itemClicked.connect(self.choose)
        self.choices.itemActivated.connect(self.choose)
        self.choices.setUniformItemSizes(True)
        layout.addWidget(self.search)
        layout.addWidget(self.choices, 1)
        self.populate()

    def open(self):
        self.reveal(328, 315)
        self.search.setFocus()

    def populate(self, query=""):
        self.choices.clear()
        for i, (command, description, icon, _) in enumerate(self.actions):
            text = f"/{command}     {description}"
            if query.strip().casefold() in text.casefold():
                item = QListWidgetItem(theme.icon(icon, theme.MUTED, 16), text)
                item.setSizeHint(QSize(0, 34))
                item.setData(Qt.ItemDataRole.UserRole, i)
                self.choices.addItem(item)
        self.choices.setCurrentRow(0)
        self.search.setPlaceholderText(
            self.tr("Type a command or keyword · ↑↓ to choose, Enter to run")
        )

    def eventFilter(self, watched, event):
        if watched is self.search and event.type() == QEvent.Type.KeyPress:
            if event.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down):
                step = 1 if event.key() == Qt.Key.Key_Down else -1
                self.choices.setCurrentRow(
                    (self.choices.currentRow() + step) % max(1, self.choices.count())
                )
                return True
        return super().eventFilter(watched, event)

    def choose(self, item):
        if item is None or not self.isVisible():
            return
        callback = self.actions[item.data(Qt.ItemDataRole.UserRole)][-1]
        self.hide()
        self.anchor.setFocus()
        callback()
