"""项目文件树。"""

import os
from pathlib import Path

from PySide6.QtCore import QMimeData, Qt, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QDrag
from PySide6.QtWidgets import (
    QApplication,
    QLabel,
    QLineEdit,
    QMenu,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...core.workspace import allowed, linked
from .. import theme
from .index import scan

PATH_ROLE = Qt.ItemDataRole.UserRole
DIR_ROLE = Qt.ItemDataRole.UserRole + 1


class ProjectTree(QTreeWidget):
    """只提供复制路径的拖动操作，不在树中移动文件。"""

    def __init__(self, path_of):
        super().__init__()
        self.path_of = path_of
        self.setDragEnabled(True)

    def startDrag(self, supported_actions):
        paths = [
            QUrl.fromLocalFile(str(self.path_of(item)))
            for item in self.selectedItems()
            if item.data(0, DIR_ROLE) is False
        ]
        if paths:
            data = QMimeData()
            data.setUrls(paths)
            drag = QDrag(self)
            drag.setMimeData(data)
            drag.exec(Qt.DropAction.CopyAction)
            drag.deleteLater()


class FileTree(QWidget):
    open_file = Signal(str)
    quote_file = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.root: Path | None = None
        self.search = QLineEdit()
        self.search.setPlaceholderText(self.tr("Filter files…"))
        self.search.setClearButtonEnabled(True)
        self.search.addAction(
            theme.icon("search", theme.DIM, 15), QLineEdit.ActionPosition.LeadingPosition
        )
        self.files = None
        self.pending_root = None
        self.delay = QTimer(self, singleShot=True, interval=160)
        self.delay.timeout.connect(self._filter)
        self.search.textChanged.connect(lambda: self.delay.start())
        self.tree = ProjectTree(self._path_of)
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(13)
        self.tree.setAnimated(True)
        self.tree.setExpandsOnDoubleClick(False)
        self.tree.itemExpanded.connect(self._expand)
        self.tree.itemDoubleClicked.connect(self._open)
        self.tree.setToolTip(
            self.tr(
                "Double-click to open, right-click to quote into the input, "
                "drag onto the input to attach"
            )
        )
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._menu)
        self.count = QLabel()
        self.count.setObjectName("Dim")
        self.count.setStyleSheet(f"font-size: {theme.TINY}px;")
        box = QVBoxLayout(self)
        box.setContentsMargins(10, 8, 8, 8)
        box.setSpacing(6)
        box.addWidget(self.search)
        box.addWidget(self.tree, 1)
        box.addWidget(self.count)
        self.retranslate()
        from ... import i18n

        i18n.bind(self)

    def retranslate(self):
        self.search.setPlaceholderText(self.tr("Filter files…"))
        self.tree.setToolTip(
            self.tr(
                "Double-click to open, right-click to quote into the input, "
                "drag onto the input to attach"
            )
        )
        if not self.root:
            self.count.setText(self.tr("No project open"))
        else:
            self._fill()

    def set_root(self, root: Path | None):
        self.root = root
        self.delay.stop()
        self.files = None
        self.pending_root = None
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self.tree.clear()
        if not root:
            self.count.setText(self.tr("No project open"))
            return
        self._fill()

    def _fill(self):
        self.tree.clear()
        if not self.root:
            return
        try:
            entries = self._entries(self.root)
        except OSError as exc:
            self.count.setText(self.tr("Failed to read: {}").format(exc))
            return
        for path, is_dir in entries:
            self._add(self.tree, path, is_dir)
        self.count.setText(self.tr("{} items · double-click to edit").format(len(entries)))

    def _add(self, parent, path: Path, is_dir: bool):
        item = QTreeWidgetItem([path.name])
        item.setData(0, PATH_ROLE, path.name)
        item.setData(0, DIR_ROLE, is_dir)
        item.setIcon(
            0,
            theme.icon("folder", theme.MUTED, 15)
            if is_dir
            else theme.file_icon(path.name, theme.MUTED, 15),
        )
        if is_dir:
            item.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.ShowIndicator)
            item.addChild(QTreeWidgetItem(["…"]))
        if isinstance(parent, QTreeWidget):
            parent.addTopLevelItem(item)
        else:
            parent.addChild(item)

    def _entries(self, folder: Path):
        found = []
        with os.scandir(folder) as scan:
            for entry in scan:
                if not allowed(entry.name) or linked(Path(entry.path)):
                    continue
                if entry.is_dir():
                    found.append((Path(entry.path), True))
                elif entry.is_file():
                    found.append((Path(entry.path), False))
        found.sort(key=lambda pair: (not pair[1], pair[0].name.casefold()))
        return found

    def _expand(self, item: QTreeWidgetItem):
        if not item.data(0, DIR_ROLE):
            return
        if item.childCount() != 1 or item.child(0).text(0) != "…":
            return
        item.takeChildren()
        try:
            entries = self._entries(self._path_of(item))
        except OSError:
            return
        for path, is_dir in entries:
            self._add(item, path, is_dir)

    def _path_of(self, item: QTreeWidgetItem) -> Path:
        parts = []
        while item is not None:
            parts.append(item.text(0))
            item = item.parent()
        return self.root.joinpath(*reversed(parts))

    def _open(self, item: QTreeWidgetItem, column: int = 0):
        if item.data(0, DIR_ROLE):
            item.setExpanded(not item.isExpanded())
            return
        self.open_file.emit(self._path_of(item).relative_to(self.root).as_posix())

    def _menu(self, position):
        item = self.tree.itemAt(position)
        if item is None or item.data(0, DIR_ROLE):
            return
        menu = self._file_menu(item)
        menu.exec(self.tree.viewport().mapToGlobal(position))
        menu.deleteLater()

    def _file_menu(self, item: QTreeWidgetItem) -> QMenu:
        menu = QMenu(self)
        relative = self._path_of(item).relative_to(self.root).as_posix()
        menu.addAction(
            theme.icon("message-square", theme.TEXT2, 15),
            self.tr("Quote into the input"),
            lambda: self.quote_file.emit(relative),
        )
        menu.addAction(
            theme.icon("copy", theme.TEXT2, 15),
            self.tr("Copy path"),
            lambda: QApplication.clipboard().setText(relative),
        )
        return menu

    @Slot(object, list, str)
    def _scanned(self, root, files, error):
        if root != self.root:
            return
        self.pending_root = None
        if error:
            self.count.setText(error)
            return
        self.files = files
        self._filter()

    def _filter(self):
        text = self.search.text().strip().casefold()
        if not self.root:
            return
        if not text:
            self._fill()
            return
        self.tree.clear()
        if self.files is None:
            self.count.setText(self.tr("Searching files…"))
            if self.pending_root != self.root:
                self.pending_root = self.root
                scan(self.root, self._scanned)
            return
        results = [name for name in self.files if text in name.casefold()]
        for rel in results[:300]:
            item = QTreeWidgetItem([rel])
            item.setData(0, PATH_ROLE, rel)
            item.setData(0, DIR_ROLE, False)
            self.tree.addTopLevelItem(item)
        self.count.setText(
            self.tr("{} matching files").format(len(results))
            + (self.tr(" · showing the first 300") if len(results) > 300 else "")
        )
