"""常用提示词库：保存、分类、搜索与快速插入。"""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
)

from ... import prompts
from .. import theme
from ..widgets.motion import ActionButton


def _excerpt(text: str, limit: int = 100) -> str:
    flat = " ".join(text.split())
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


class PromptLibrary(QDialog):
    """搜索常用提示词，双击或点插入带回输入框；也可把当前输入存成提示词。"""

    chosen = Signal(str)

    def __init__(self, current: str = "", parent=None):
        super().__init__(parent)
        self.setWindowTitle("提示词库")
        self.resize(560, 460)
        self.current = current
        self.entries: list[dict] = []

        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索提示词")
        self.search.setObjectName("SessionSearch")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._reload)

        self.list = QListWidget()
        self.list.setObjectName("LibraryNodes")
        self.list.itemDoubleClicked.connect(self._insert)
        self.list.itemActivated.connect(self._insert)

        self.empty = QLabel(
            "还没有保存的提示词。\n在输入框写好常用提示词，点「保存当前输入」。"
        )
        self.empty.setObjectName("Muted")
        self.empty.setWordWrap(True)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.count = QLabel()
        self.count.setObjectName("Muted")

        self.insert_button = ActionButton("插入")
        self.insert_button.setObjectName("Primary")
        theme.set_icon(self.insert_button, "check", "#ffffff", 15)
        self.insert_button.clicked.connect(lambda: self._insert(self.list.currentItem()))
        self.save_button = ActionButton("保存当前输入")
        self.save_button.setObjectName("Tool")
        theme.set_icon(self.save_button, "save", theme.MUTED, 14)
        self.save_button.setEnabled(bool(current.strip()))
        self.save_button.clicked.connect(self._save_current)
        self.delete_button = ActionButton("删除选中")
        self.delete_button.setObjectName("Tool")
        theme.set_icon(self.delete_button, "trash", theme.MUTED, 14)
        self.delete_button.clicked.connect(self._delete)

        tools = QHBoxLayout()
        tools.setSpacing(6)
        tools.addWidget(self.count)
        tools.addStretch(1)
        tools.addWidget(self.insert_button)
        tools.addWidget(self.save_button)
        tools.addWidget(self.delete_button)

        box = QVBoxLayout(self)
        box.setContentsMargins(14, 12, 14, 12)
        box.setSpacing(8)
        box.addWidget(self.search)
        box.addWidget(self.list, 1)
        box.addWidget(self.empty, 1)
        box.addLayout(tools)
        self._reload()

    def _visible(self) -> list[dict]:
        query = self.search.text().strip().casefold()
        if not query:
            return self.entries
        return [
            entry
            for entry in self.entries
            if query
            in f"{entry.get('title', '')} {entry.get('category', '')} {entry.get('text', '')}".casefold()
        ]

    def _reload(self):
        self.entries = prompts.library()
        visible = self._visible()
        self.list.clear()
        for entry in visible:
            category = entry.get("category") or ""
            label = entry.get("title") or _excerpt(entry.get("text", ""), 40)
            if category:
                label += f"  ·  {category}"
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, entry.get("id"))
            item.setToolTip(entry.get("text", ""))
            self.list.addItem(item)
        self.count.setText(f"{len(visible)} 条")
        empty = not visible
        self.list.setVisible(not empty)
        self.empty.setVisible(empty)
        self.insert_button.setEnabled(bool(visible))
        self.delete_button.setEnabled(bool(visible))

    def _entry_of(self, item: QListWidgetItem | None) -> dict | None:
        if item is None:
            return None
        entry_id = item.data(Qt.ItemDataRole.UserRole)
        return next((e for e in self.entries if e.get("id") == entry_id), None)

    def _insert(self, item: QListWidgetItem | None):
        entry = self._entry_of(item)
        if entry:
            self.chosen.emit(entry.get("text", ""))
            self.accept()

    def _save_current(self):
        label, ok = QInputDialog.getText(
            self,
            "保存提示词",
            "标题（可用「标题 · 分类」），内容来自输入框",
            text=self.current.strip()[:60],
        )
        if not ok:
            return
        title, _, category = label.partition("·")
        prompts.add_prompt(title.strip() or "提示词", self.current, category.strip())
        self._reload()

    def _delete(self):
        for row in range(self.list.count()):
            item = self.list.item(row)
            if item.isSelected():
                prompts.remove_prompt(item.data(Qt.ItemDataRole.UserRole))
        self._reload()
