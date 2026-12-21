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
        self.setWindowTitle("文件差异 · " + change.path)
        self.resize(920, 660)
        title = QLabel(change.path)
        title.setObjectName("Title")
        summary = QLabel(
            "新建文件"
            if change.before is None
            else "删除文件"
            if change.after is None
            else f"{len(change.before):,} → {len(change.after):,} 字节"
        )
        summary.setObjectName("Dim")
        view = QTextBrowser()
        view.setHtml(diff_html(change))
        close = QPushButton("关闭")
        theme.set_icon(close, "x", theme.MUTED, 15)
        close.clicked.connect(self.accept)
        top = QHBoxLayout()
        top.setContentsMargins(14, 12, 14, 6)
        top.addWidget(title)
        top.addWidget(summary, 1)
        if change.before is not None:
            edit = QPushButton("在编辑器中打开")
            theme.set_icon(edit, "pencil", theme.TEXT2, 15)
            edit.clicked.connect(self._edit)
            top.addWidget(edit)
        if can_revert:
            revert = QPushButton("还原这个文件")
            revert.setObjectName("Danger")
            revert.setToolTip("只把这个文件还原到本次运行写入前")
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
        self.list = QListWidget()
        self.list.itemDoubleClicked.connect(self._open)
        self.hint = QLabel("这一步没有文件改动")
        self.hint.setObjectName("Dim")
        self.hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.tip = QLabel("双击改动查看逐行差异")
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

    def set_changes(self, changes):
        self.list.clear()
        for change in changes:
            label = change.path
            if change.before is None:
                tag = "新增"
            elif change.after is None:
                tag = "删除"
            else:
                tag = "修改"
            item = QListWidgetItem(f"{tag}   {label}")
            item.setData(PATH_ROLE, change)
            if change.before is None:
                item.setForeground(QColor(theme.GREEN))
            elif change.after is None:
                item.setForeground(QColor(theme.RED))
            self.list.addItem(item)
        self.list.setVisible(bool(changes))
        self.tip.setVisible(bool(changes))
        self.hint.setVisible(not changes)

    def _open(self, item: QListWidgetItem):
        self.open_diff.emit(item.data(PATH_ROLE))
