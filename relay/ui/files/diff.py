"""文件差异渲染、差异对话框与改动列表。"""

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from .. import theme
from ..widgets.common import divider
from .tree import PATH_ROLE


def diff_html(change) -> str:
    """把统一差异渲染成带颜色的 HTML。"""
    return patch_html(change.diff())


def patch_html(text: str) -> str:
    body = []
    for line in text.splitlines():
        escaped = line.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        color = theme.TEXT2
        background = "transparent"
        if line.startswith(("+++", "---")):
            color = theme.MUTED
        elif line.startswith("@@"):
            color = theme.BLUE
        elif line.startswith("+"):
            color = theme.GREEN
            background = "#eef7f0"
        elif line.startswith("-"):
            color = theme.RED
            background = "#fbeeeb"
        body.append(
            f'<div style="background:{background}; white-space:pre; color:{color};">'
            f"{escaped or '&nbsp;'}</div>"
        )
    return (
        f"<div style=\"font-family:'{theme.mono_family()}', monospace; font-size:11px; "
        f'line-height:1.45;">' + "".join(body) + "</div>"
    )


class DiffDialog(QDialog):
    edit_requested = Signal(str)
    revert_requested = Signal(str)

    def __init__(self, change, parent=None, can_revert: bool = False):
        super().__init__(parent)
        self.path = change.path
        self.setWindowTitle(self.tr("File diff · ") + change.path)
        self.resize(920, 660)
        title = QLabel(change.path)
        title.setObjectName("Title")
        summary = QLabel(
            self.tr("New file")
            if change.before is None
            else self.tr("Deleted file")
            if change.after is None
            else self.tr("{:,} → {:,} bytes").format(len(change.before), len(change.after))
        )
        summary.setObjectName("Dim")
        view = QTextBrowser()
        view.setHtml(diff_html(change))
        close = QPushButton(self.tr("Close"))
        theme.set_icon(close, "x", theme.MUTED, 15)
        close.clicked.connect(self.accept)
        top = QHBoxLayout()
        top.setContentsMargins(14, 12, 14, 6)
        top.addWidget(title)
        top.addWidget(summary, 1)
        if change.before is not None:
            edit = QPushButton(self.tr("Open in editor"))
            theme.set_icon(edit, "pencil", theme.TEXT2, 15)
            edit.clicked.connect(self._edit)
            top.addWidget(edit)
        if can_revert:
            revert = QPushButton(self.tr("Revert this file"))
            revert.setObjectName("Danger")
            revert.setToolTip(self.tr("Restore only this file to the state before this run"))
            theme.set_icon(revert, "undo-2", theme.RED, 15)
            revert.clicked.connect(self._revert)
            top.addWidget(revert)
        top.addWidget(close)
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 10)
        box.addLayout(top)
        box.addWidget(view, 1)

    def _edit(self):
        self.edit_requested.emit(self.path)
        self.accept()

    def _revert(self):
        self.revert_requested.emit(self.path)
        self.accept()


class ChangeList(QWidget):
    """显示一个节点或整次运行的文件改动。"""

    open_diff = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._changes: list = []
        self.list = QListWidget()
        self.list.itemDoubleClicked.connect(self._open)
        self.hint = QLabel(self.tr("No file changes in this step"))
        self.hint.setObjectName("Dim")
        self.hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.tip = QLabel(self.tr("Double-click a change to see the line-by-line diff"))
        self.tip.setStyleSheet(f"color: {theme.DIM}; font-size: {theme.TINY}px;")
        self.tip.hide()
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(6)
        box.addWidget(self.hint)
        box.addWidget(self.list, 1)
        box.addWidget(self.tip)
        box.addWidget(divider())
        self.list.hide()

    def retranslate(self):
        self.hint.setText(self.tr("No file changes in this step"))
        self.tip.setText(self.tr("Double-click a change to see the line-by-line diff"))
        self.set_changes(self._changes)

    def set_changes(self, changes):
        self._changes = list(changes)
        self.list.clear()
        for change in self._changes:
            label = change.path
            if change.before is None:
                tag = self.tr("New")
            elif change.after is None:
                tag = self.tr("Deleted")
            else:
                tag = self.tr("Modified")
            item = QListWidgetItem(f"{tag}   {label}")
            item.setData(PATH_ROLE, change)
            if change.before is None:
                item.setForeground(QColor(theme.GREEN))
            elif change.after is None:
                item.setForeground(QColor(theme.RED))
            self.list.addItem(item)
        self.list.setVisible(bool(self._changes))
        self.tip.setVisible(bool(self._changes))
        self.hint.setVisible(not self._changes)

    def _open(self, item: QListWidgetItem):
        self.open_diff.emit(item.data(PATH_ROLE))
