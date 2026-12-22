"""按需打开的流程库。导入和编辑只影响模板，载入会话后仍需显式启动。"""

from pathlib import Path

from PySide6.QtCore import QCoreApplication, Qt
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from ... import config
from ...core.sessions.models import MAX_NODES
from .. import theme
from ..settings.role import DEPTH_LABELS, PERSPECTIVES
from ..widgets.common import Elided
from ..widgets.motion import ActionButton
from .presets import read_flow, save_template


def blocked_reason(flow, usable):
    if len(flow.nodes) > MAX_NODES:
        return QCoreApplication.translate(
            "library", "At most {} nodes are supported; edit the template to simplify it"
        ).format(MAX_NODES)
    for node in flow.nodes:
        backend = usable.get(node.target.provider)
        if backend is None:
            return QCoreApplication.translate(
                "library", 'Configure {} first, or edit "{}" to switch services'
            ).format(node.target.provider, node.name)
    return ""


class TemplateLibrary(QDialog):
    def __init__(self, builtins, backends, usable, parent=None):
        super().__init__(parent)
        self.builtins = builtins
        self.backends = backends
        self.usable = usable
        self.flow = None
        self.setWindowTitle(self.tr("Workflow templates"))
        self.resize(900, 590)
        box = QVBoxLayout(self)
        box.setContentsMargins(20, 18, 20, 16)
        box.setSpacing(13)
        head = QHBoxLayout()
        title = QLabel(self.tr("Workflow templates"))
        title.setObjectName("Title")
        head.addWidget(title)
        head.addStretch()
        self.import_btn = ActionButton(self.tr("Import JSON…"))
        self.import_btn.clicked.connect(self.import_file)
        head.addWidget(self.import_btn)
        box.addLayout(head)
        split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)
        left = QWidget()
        left.setMinimumWidth(245)
        col = QVBoxLayout(left)
        col.setContentsMargins(0, 0, 10, 0)
        self.search = QLineEdit()
        self.search.setObjectName("SessionSearch")
        self.search.setClearButtonEnabled(True)
        self.search.setPlaceholderText(self.tr("Search names, steps or services"))
        self.search.addAction(
            theme.icon("search", theme.MUTED, 15), QLineEdit.ActionPosition.LeadingPosition
        )
        col.addWidget(self.search)
        self.list = QListWidget()
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.currentRowChanged.connect(self.show_flow)
        self.list.itemDoubleClicked.connect(self.choose)
        col.addWidget(self.list)
        self.empty = QLabel(self.tr("No matching templates"))
        self.empty.setObjectName("Muted")
        col.addWidget(self.empty)
        split.addWidget(left)
        right = QWidget()
        col = QVBoxLayout(right)
        col.setContentsMargins(10, 6, 0, 0)
        col.setSpacing(9)
        self.title = Elided()
        self.title.setObjectName("Title")
        self.meta = Elided()
        self.meta.setObjectName("Muted")
        self.nodes = QListWidget()
        self.nodes.setObjectName("LibraryNodes")
        self.nodes.setWordWrap(True)
        self.nodes.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.nodes.setSelectionMode(QListWidget.SelectionMode.NoSelection)
        self.reason = QLabel()
        self.reason.setTextFormat(Qt.TextFormat.PlainText)
        self.reason.setWordWrap(True)
        self.reason.setObjectName("Muted")
        for widget in (self.title, self.meta, self.nodes, self.reason):
            col.addWidget(widget, 1 if widget is self.nodes else 0)
        split.addWidget(right)
        split.setSizes([264, 552])
        box.addWidget(split, 1)
        foot = QHBoxLayout()
        self.remove = ActionButton(self.tr("Delete"))
        self.remove.setObjectName("Danger")
        self.remove.clicked.connect(self.delete_current)
        self.edit = ActionButton(self.tr("Edit and save…"))
        self.edit.clicked.connect(self.edit_current)
        self.use = ActionButton(self.tr("Load into session"))
        self.use.setObjectName("Primary")
        self.use.setDefault(True)
        self.use.clicked.connect(self.choose)
        close = ActionButton(self.tr("Cancel"))
        close.clicked.connect(self.reject)
        foot.addWidget(self.remove)
        foot.addWidget(self.edit)
        foot.addStretch()
        foot.addWidget(close)
        foot.addWidget(self.use)
        box.addLayout(foot)
        self.search.textChanged.connect(self.filter)
        self.reload()

    def reload(self, selected=""):
        self.entries = [(flow, True) for flow in config.list_presets()] + [
            (flow, False) for flow in self.builtins
        ]
        self.search.clear()
        self.filter()
        if selected:
            for index, (flow, personal) in enumerate(self.visible):
                if personal and flow.name == selected:
                    self.list.setCurrentRow(index)
                    break

    def filter(self):
        query = self.search.text().strip().casefold()
        self.visible = []
        self.list.blockSignals(True)
        self.list.clear()
        for flow, personal in self.entries:
            fields = [
                flow.name,
                *[f"{n.name} {n.target.provider} {n.target.model}" for n in flow.nodes],
            ]
            if query not in " ".join(fields).casefold():
                continue
            self.visible.append((flow, personal))
            label = (self.tr("Mine") if personal else self.tr("Built-in")) + "    " + flow.name
            item = QListWidgetItem(label)
            item.setToolTip(flow.name)
            self.list.addItem(item)
        self.list.setCurrentRow(0)
        self.list.blockSignals(False)
        self.empty.setVisible(not self.visible)
        self.show_flow(self.list.currentRow())

    def show_flow(self, index):
        self.nodes.clear()
        self.title.set_full("")
        self.meta.set_full("")
        self.reason.clear()
        self.use.setEnabled(False)
        self.remove.hide()
        self.edit.setEnabled(index >= 0)
        if index < 0:
            return
        flow, personal = self.visible[index]
        self.title.set_full(flow.name)
        self.remove.setVisible(personal)
        layers = flow.layers()
        self.meta.set_full(
            self.tr("{} nodes   ·   {} stages   ·   up to {} in parallel").format(
                len(flow.nodes), len(layers), flow.parallel
            )
        )
        for number, layer in enumerate(layers, 1):
            for node in layer:
                who = node.target.model or node.target.provider
                detail = self.tr("{key}    {name}   ·   {who}   ·   {mode}").format(
                    key=f"{number:02d}",
                    name=node.name,
                    who=who,
                    mode=QCoreApplication.translate("labels", theme.MODE_LABELS[node.mode]),
                )
                role = node.target.instruction
                if role:
                    detail += "   ·   " + next(
                        (name for name, value in PERSPECTIVES.items() if value == role),
                        self.tr("Custom role"),
                    )
                if node.target.reasoning:
                    label = QCoreApplication.translate(
                        "labels", DEPTH_LABELS[node.target.reasoning]
                    )
                    detail += "   ·   " + self.tr("Reasoning {}").format(label)
                if node.confirm:
                    detail += "   ·   " + self.tr("Needs confirmation")
                item = QListWidgetItem(
                    detail + "\n       " + " ".join(node.instruction.split())[:95]
                )
                item.setToolTip(
                    "\n".join(filter(None, (node.target.instruction, node.instruction)))
                )
                self.nodes.addItem(item)
        reason = blocked_reason(flow, self.usable)
        self.use.setEnabled(not reason)
        self.reason.setText(
            reason
            or self.tr(
                "After loading you can adjust the split. Check the prompts, services and "
                "permissions, then click Run workflow."
            )
        )

    def choose(self):
        if self.use.isEnabled() and self.list.currentRow() >= 0:
            self.flow = self.visible[self.list.currentRow()][0]
            self.accept()

    def import_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self, self.tr("Import template"), "", self.tr("Flow JSON (*.json)")
        )
        if not path:
            return
        try:
            flow = read_flow(Path(path))
        except (OSError, ValueError):
            QMessageBox.warning(
                self,
                self.tr("Could not import"),
                self.tr("Choose a valid flow JSON: at most 1 MB and 12 nodes."),
            )
            return
        self._edit(flow)

    def edit_current(self):
        flow, personal = self.visible[self.list.currentRow()]
        if not personal:
            flow = flow.model_copy(update={"name": self.tr("{} copy").format(flow.name)[:64]})
        self._edit(flow)

    def _edit(self, flow):
        # 编辑器也从模板读取校验函数，按需创建，避免首页加载整个编辑器。
        from ..node import BlueprintDialog

        dialog = BlueprintDialog(flow, self.backends, self, allow_preset=False)
        dialog.setWindowTitle(self.tr("Edit template · saved locally after confirmation"))
        if dialog.exec() == QDialog.DialogCode.Accepted and dialog.blueprint:
            if save_template(self, dialog.blueprint):
                self.reload(dialog.blueprint.name)
        dialog.deleteLater()

    def delete_current(self):
        index = self.list.currentRow()
        if index < 0 or not self.visible[index][1]:
            return
        flow = self.visible[index][0]
        if (
            QMessageBox.question(
                self,
                self.tr("Delete template"),
                self.tr('Delete "{}"? Sessions already created are kept.').format(flow.name),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            != QMessageBox.StandardButton.Yes
        ):
            return
        try:
            if not config.delete_preset(flow.name):
                raise ValueError(
                    QCoreApplication.translate("library", "The template changed; reopen it")
                )
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, self.tr("Could not delete"), str(exc))
        self.reload()
