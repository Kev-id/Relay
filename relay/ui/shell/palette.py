"""全局命令面板：模糊搜索并执行常用动作，键盘与点击均可操作。"""

from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtWidgets import (
    QDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
)

from .. import theme


@dataclass
class Command:
    label: str
    callback: Callable[[], None]
    keywords: str = ""
    icon: str = "square"
    enabled: Callable[[], bool] | None = None


class CommandPalette(QDialog):
    """Ctrl+K 调出，输入即筛选，Enter 执行，Esc 关闭。"""

    def __init__(self, commands: list[Command], parent=None):
        super().__init__(parent)
        self.setWindowTitle(self.tr("Quick commands"))
        self.setModal(True)
        self.resize(460, 380)
        self.commands = commands

        self.input = QLineEdit()
        self.input.setPlaceholderText(self.tr("Type a command…"))
        self.input.setObjectName("SessionSearch")
        self.input.setClearButtonEnabled(True)
        self.input.textChanged.connect(self._filter)
        self.input.installEventFilter(self)
        self.input.returnPressed.connect(self._run)

        self.list = QListWidget()
        self.list.setObjectName("Palette")
        self.list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.list.itemActivated.connect(self._execute)

        hint = QLabel(self.tr("↑ ↓ to select · Enter to run · Esc to close"))
        hint.setObjectName("Muted")

        box = QVBoxLayout(self)
        box.setContentsMargins(14, 12, 14, 10)
        box.setSpacing(8)
        box.addWidget(self.input)
        box.addWidget(self.list, 1)
        box.addWidget(hint)

        self._filter("")
        self.input.setFocus()
        if parent is not None:
            geometry = self.frameGeometry()
            geometry.moveCenter(parent.frameGeometry().center())
            self.move(geometry.topLeft())

    def eventFilter(self, watched, event):
        if watched is self.input and event.type() == QEvent.Type.KeyPress:
            if event.key() == Qt.Key.Key_Down:
                self.list.setCurrentRow(min(self.list.count() - 1, self.list.currentRow() + 1))
                return True
            if event.key() == Qt.Key.Key_Up:
                self.list.setCurrentRow(max(0, self.list.currentRow() - 1))
                return True
        return super().eventFilter(watched, event)

    def _visible(self) -> list[Command]:
        result = []
        for command in self.commands:
            if command.enabled is not None and not command.enabled():
                continue
            result.append(command)
        return result

    def _filter(self, text=""):
        query = text.strip().casefold()
        scored = []
        for command in self._visible():
            haystack = f"{command.label} {command.keywords}".casefold()
            if query and query not in haystack:
                continue
            score = (
                2
                if query and command.label.casefold().startswith(query)
                else (1 if query else 0)
            )
            scored.append((score, command))
        scored.sort(key=lambda pair: (-pair[0], pair[1].label))
        self.list.clear()
        for _score, command in scored:
            item = QListWidgetItem(command.label)
            item.setIcon(theme.icon(command.icon, theme.TEXT2, 16))
            item.setData(Qt.ItemDataRole.UserRole, command)
            self.list.addItem(item)
        if self.list.count():
            self.list.setCurrentRow(0)

    def _run(self):
        item = self.list.currentItem()
        if item is not None:
            self._execute(item)

    def _execute(self, item: QListWidgetItem):
        command = item.data(Qt.ItemDataRole.UserRole)
        if command is None:
            return
        self.accept()
        QTimer.singleShot(0, command.callback)
