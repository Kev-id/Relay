"""按关键片段筛选并多选项目文件。"""

from pathlib import Path

from PySide6.QtCore import Qt, Slot
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
)

from .. import theme
from .index import scan


class FilePicker(QDialog):
    """按关键片段筛选并多选项目文件。"""

    def __init__(self, root: Path, chosen: list[str], parent=None):
        super().__init__(parent)
        self.setWindowTitle("选择文件")
        self.resize(640, 520)
        self.chosen = dict.fromkeys(chosen)
        self.search = QLineEdit()
        self.search.setPlaceholderText("输入路径片段筛选")
        self.search.textChanged.connect(self.reload)
        self.list = QListWidget()
        self.list.itemChanged.connect(self._toggle)
        self.list.setUniformItemSizes(True)
        self.status = QLabel()
        self.status.setObjectName("Dim")
        cancel = QPushButton("取消")
        theme.set_icon(cancel, "x", theme.MUTED, 15)
        cancel.clicked.connect(self.reject)
        self.confirm = confirm = QPushButton("确定")
        confirm.setObjectName("Primary")
        theme.set_icon(confirm, "check", "#ffffff", 15)
        confirm.clicked.connect(self.accept)
        head = QHBoxLayout()
        head.addWidget(self.search, 1)
        foot = QHBoxLayout()
        foot.addWidget(self.status, 1)
        foot.addWidget(cancel)
        foot.addWidget(confirm)
        box = QVBoxLayout(self)
        box.setContentsMargins(14, 14, 14, 12)
        box.setSpacing(10)
        box.addLayout(head)
        tip = QLabel("选中的文件会优先交给 Agent 查阅。它还可以自行查看项目内的其他文件。")
        tip.setObjectName("Muted")
        tip.setWordWrap(True)
        box.addWidget(tip)
        box.addWidget(self.list, 1)
        box.addLayout(foot)
        self.files: list[str] = []
        self.confirm.setEnabled(False)
        self.search.setEnabled(False)
        self.status.setText("正在读取文件列表…")
        scan(root, self._scanned)

    @Slot(object, list, str)
    def _scanned(self, root, files, error):
        if error:
            self.status.setText(error)
            return
        self.files = files
        self.search.setEnabled(True)
        self.search.setFocus()
        self.chosen = {p: None for p in self.chosen if p in self.files}
        self.reload()

    def _toggle(self, item):
        if item.checkState() == Qt.CheckState.Checked:
            self.chosen[item.text()] = None
        else:
            self.chosen.pop(item.text(), None)
        self._count()

    def _count(self):
        count = len(self.chosen)
        self.confirm.setEnabled(count <= 32)
        self.status.setText(f"已选 {count} / 32　·　匹配 {self.list.count()} 个文件")

    def reload(self):
        word = self.search.text().strip().casefold()
        self.list.clear()
        for name in self.files:
            if word and word not in name.casefold():
                continue
            item = QListWidgetItem(name)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(
                Qt.CheckState.Checked if name in self.chosen else Qt.CheckState.Unchecked
            )
            self.list.addItem(item)
        self._count()

    def selection(self) -> list[str]:
        return list(self.chosen)
