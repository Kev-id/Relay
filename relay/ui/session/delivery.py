"""交付预览只显示可选快照，导出清单与预览严格对应。"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from ...core.deliverables import deliverables
from .. import theme
from ..widgets.common import Elided
from ..widgets.motion import ActionButton


def readable_size(count):
    if count < 1024:
        return f"{count} B"
    if count < 1024 * 1024:
        return f"{count / 1024:.1f} KB"
    return f"{count / 1024 / 1024:.1f} MB"


class DeliveryDialog(QDialog):
    def __init__(self, run, parent=None):
        super().__init__(parent)
        self.setWindowTitle(self.tr("Export deliverables"))
        self.resize(900, 590)
        self.entries = deliverables(run)
        box = QVBoxLayout(self)
        box.setContentsMargins(22, 20, 22, 18)
        box.setSpacing(12)
        head = QLabel(self.tr("Choose what to include"))
        head.setObjectName("Title")
        box.addWidget(head)
        note = QLabel(
            self.tr(
                "Only the checked items are exported. Project files come from the snapshot "
                "written during this run and may differ from the current disk version. "
                "Review the text and files for private information before sharing."
            )
        )
        note.setObjectName("Muted")
        note.setWordWrap(True)
        box.addWidget(note)
        split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)
        left = QWidget()
        col = QVBoxLayout(left)
        col.setContentsMargins(0, 0, 10, 0)
        self.items = QListWidget()
        self.items.setObjectName("DeliveryChoices")
        self.items.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.items.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.items.setMinimumWidth(240)
        for item in self.entries:
            label = (self.tr("Final output") + "  ·  " if item.recommended else "") + item.name
            entry = QListWidgetItem(label)
            entry.setToolTip(f"{item.path}  ·  {readable_size(len(item.data))}")
            entry.setCheckState(
                Qt.CheckState.Checked if item.recommended else Qt.CheckState.Unchecked
            )
            self.items.addItem(entry)
        col.addWidget(self.items)
        select = QHBoxLayout()
        for title, rule in (
            (self.tr("Final output only"), lambda x: x.recommended),
            (self.tr("Select all"), lambda _: True),
            (self.tr("Clear"), lambda _: False),
        ):
            button = ActionButton(title)
            button.setObjectName("Tool")
            button.clicked.connect(lambda _=False, test=rule: self.select(test))
            select.addWidget(button)
        select.addStretch()
        col.addLayout(select)
        split.addWidget(left)
        right = QWidget()
        col = QVBoxLayout(right)
        col.setContentsMargins(10, 0, 0, 0)
        self.path = Elided()
        self.path.setObjectName("Muted")
        col.addWidget(self.path)
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setPlaceholderText(
            self.tr("No completed outputs or recorded files to export")
        )
        col.addWidget(self.preview, 1)
        split.addWidget(right)
        split.setSizes([305, 525])
        box.addWidget(split, 1)
        foot = QHBoxLayout()
        self.count = Elided()
        foot.addWidget(self.count, 1)
        cancel = ActionButton(self.tr("Cancel"))
        cancel.clicked.connect(self.reject)
        foot.addWidget(cancel)
        self.save = ActionButton(self.tr("Save ZIP…"))
        self.save.setObjectName("Primary")
        theme.set_icon(self.save, "download", "#ffffff", 15)
        self.save.clicked.connect(self.accept)
        foot.addWidget(self.save)
        box.addLayout(foot)
        self.items.currentRowChanged.connect(self.show_item)
        self.items.itemChanged.connect(self.refresh)
        self.items.setCurrentRow(0)
        self.refresh()

    def show_item(self, index):
        if index < 0:
            return
        item = self.entries[index]
        self.path.set_full(item.path + "  ·  " + readable_size(len(item.data)))
        text = item.preview
        if text is None:
            text = self.tr(
                "This file cannot be previewed as text; the export keeps its original format."
            )
        self.preview.setPlainText(text)

    def chosen(self):
        return tuple(
            entry
            for i, entry in enumerate(self.entries)
            if self.items.item(i).checkState() == Qt.CheckState.Checked
        )

    def select(self, rule):
        self.items.blockSignals(True)
        for i, item in enumerate(self.entries):
            self.items.item(i).setCheckState(
                Qt.CheckState.Checked if rule(item) else Qt.CheckState.Unchecked
            )
        self.items.blockSignals(False)
        self.refresh()

    def refresh(self):
        chosen = self.chosen()
        size = readable_size(sum(len(item.data) for item in chosen))
        self.count.set_full(
            self.tr("{} / {} selected    ·    {}").format(len(chosen), len(self.entries), size)
        )
        self.save.setEnabled(bool(chosen))
