"""灵感收集箱：浏览、搜索、复制与导出收藏的内容。"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QVBoxLayout,
)

from ... import bookmarks
from .. import theme
from ..widgets.motion import ActionButton


def _excerpt(text: str, limit: int = 120) -> str:
    flat = " ".join(text.split())
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


class InspirationBox(QDialog):
    """收藏的段落与回复，支持搜索、复制全部和导出 Markdown。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(self.tr("Inspiration inbox"))
        self.resize(600, 500)
        self.entries: list[dict] = []

        self.search = QLineEdit()
        self.search.setPlaceholderText(self.tr("Search saved items"))
        self.search.setObjectName("SessionSearch")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._reload)

        self.list = QListWidget()
        self.list.setObjectName("LibraryNodes")
        self.list.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        self.list.itemDoubleClicked.connect(self._copy_item)

        self.empty = QLabel(
            self.tr(
                'Nothing collected yet.\nSelect text in a reply and choose "Save to inbox", '
                "or hover a reply and click the save button."
            )
        )
        self.empty.setObjectName("Muted")
        self.empty.setWordWrap(True)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.count = QLabel()
        self.count.setObjectName("Muted")

        self.copy_all = ActionButton(self.tr("Copy all"))
        self.copy_all.setObjectName("Tool")
        theme.set_icon(self.copy_all, "copy", theme.MUTED, 14)
        self.copy_all.clicked.connect(self._copy_all)
        self.export_button = ActionButton(self.tr("Export Markdown"))
        self.export_button.setObjectName("Tool")
        theme.set_icon(self.export_button, "download", theme.MUTED, 14)
        self.export_button.clicked.connect(self._export)
        self.delete_button = ActionButton(self.tr("Delete selected"))
        self.delete_button.setObjectName("Tool")
        theme.set_icon(self.delete_button, "trash", theme.MUTED, 14)
        self.delete_button.clicked.connect(self._delete)

        tools = QHBoxLayout()
        tools.setSpacing(6)
        tools.addWidget(self.count)
        tools.addStretch(1)
        tools.addWidget(self.copy_all)
        tools.addWidget(self.export_button)
        tools.addWidget(self.delete_button)

        close = ActionButton(self.tr("Close"))
        close.setObjectName("Primary")
        theme.set_icon(close, "x", "#ffffff", 15)
        close.clicked.connect(self.close)

        box = QVBoxLayout(self)
        box.setContentsMargins(14, 12, 14, 12)
        box.setSpacing(8)
        box.addWidget(self.search)
        box.addWidget(self.list, 1)
        box.addWidget(self.empty, 1)
        box.addLayout(tools)
        foot = QHBoxLayout()
        foot.addStretch(1)
        foot.addWidget(close)
        box.addLayout(foot)
        self._reload()

    def _visible(self) -> list[dict]:
        query = self.search.text().strip().casefold()
        if not query:
            return self.entries
        return [
            entry
            for entry in self.entries
            if query in str(entry.get("text", "")).casefold()
            or query in str(entry.get("source", "")).casefold()
        ]

    def _reload(self):
        self.entries = bookmarks.load()
        visible = self._visible()
        self.list.clear()
        for entry in visible:
            item = QListWidgetItem(
                self.tr("{}  —  from {}").format(
                    _excerpt(entry.get("text", "")), entry.get("source") or "Relay"
                )
            )
            item.setData(Qt.ItemDataRole.UserRole, entry.get("id"))
            item.setToolTip(entry.get("text", ""))
            self.list.addItem(item)
        self.count.setText(self.tr("{} items").format(len(visible)))
        empty = not visible
        self.list.setVisible(not empty)
        self.empty.setVisible(empty)
        self.copy_all.setEnabled(bool(visible))
        self.export_button.setEnabled(bool(visible))
        self.delete_button.setEnabled(bool(visible))

    def _selected(self) -> list[dict]:
        ids = {
            self.list.item(row).data(Qt.ItemDataRole.UserRole)
            for row in range(self.list.count())
            if self.list.item(row).isSelected()
        }
        return [entry for entry in self.entries if entry.get("id") in ids]

    def _copy_item(self, item: QListWidgetItem):
        entry = next(
            (e for e in self.entries if e.get("id") == item.data(Qt.ItemDataRole.UserRole)),
            None,
        )
        if entry:
            QApplication.clipboard().setText(entry.get("text", ""))

    def _copy_all(self):
        QApplication.clipboard().setText(bookmarks.to_plain(self._visible()))

    def _export(self):
        path, _ = QFileDialog.getSaveFileName(
            self,
            self.tr("Export inspiration"),
            "Inspiration.md",
            self.tr("Markdown files (*.md)"),
        )
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(bookmarks.to_markdown(self._visible()))
        except OSError as exc:
            QMessageBox.warning(self, self.tr("Export failed"), str(exc))

    def _delete(self):
        for entry in self._selected():
            bookmarks.remove(entry.get("id", ""))
        self._reload()


def open_inspiration(parent=None) -> InspirationBox:
    box = InspirationBox(parent)
    box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
    box.show()
    return box
