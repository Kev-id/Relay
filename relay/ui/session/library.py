"""按需打开的流程库。导入和编辑只影响模板，载入会话后仍需显式启动。"""

from pathlib import Path

from PySide6.QtCore import Qt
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
from ...core.state import MAX_NODES
from .. import theme
from ..settings.role import DEPTH_LABELS, PERSPECTIVES
from ..widgets.common import Elided
from ..widgets.motion import ActionButton
from .presets import read_flow, save_template


def blocked_reason(flow, usable):
    if len(flow.nodes) > MAX_NODES:
        return f"最多支持 {MAX_NODES} 个节点，请先编辑精简"
    for node in flow.nodes:
        backend = usable.get(node.target.provider)
        if backend is None:
            return f"请先配置 {node.target.provider}，或编辑「{node.name}」更换服务"
    return ""


class TemplateLibrary(QDialog):
    def __init__(self, builtins, backends, usable, parent=None):
        super().__init__(parent)
        self.builtins = builtins
        self.backends = backends
        self.usable = usable
        self.flow = None
        self.setWindowTitle("工作流模板")
        self.resize(900, 590)
        box = QVBoxLayout(self)
        box.setContentsMargins(20, 18, 20, 16)
        box.setSpacing(13)
        head = QHBoxLayout()
        title = QLabel("工作流模板")
        title.setObjectName("Title")
        head.addWidget(title)
        head.addStretch()
        self.import_btn = ActionButton("导入 JSON…")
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
        self.search.setPlaceholderText("搜索名称、步骤或服务")
        self.search.addAction(
            theme.icon("search", theme.MUTED, 15), QLineEdit.ActionPosition.LeadingPosition
        )
        col.addWidget(self.search)
        self.list = QListWidget()
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.currentRowChanged.connect(self.show_flow)
        self.list.itemDoubleClicked.connect(self.choose)
        col.addWidget(self.list)
        self.empty = QLabel("没有匹配的模板")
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
        self.remove = ActionButton("删除")
        self.remove.setObjectName("Danger")
        self.remove.clicked.connect(self.delete_current)
        self.edit = ActionButton("编辑并保存…")
        self.edit.clicked.connect(self.edit_current)
        self.use = ActionButton("载入会话")
        self.use.setObjectName("Primary")
        self.use.setDefault(True)
        self.use.clicked.connect(self.choose)
        close = ActionButton("取消")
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
            label = ("我的" if personal else "内置") + "    " + flow.name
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
            f"{len(flow.nodes)} 个节点   ·   {len(layers)} 个阶段   ·   最多 {flow.parallel} 项并行"
        )
        for number, layer in enumerate(layers, 1):
            for node in layer:
                who = node.target.model or node.target.provider
                detail = f"{number:02d}    {node.name}   ·   {who}   ·   {theme.MODE_LABELS[node.mode]}"
                role = node.target.instruction
                if role:
                    detail += "   ·   " + next(
                        (name for name, value in PERSPECTIVES.items() if value == role),
                        "自定义角色",
                    )
                if node.target.reasoning:
                    detail += "   ·   深度" + DEPTH_LABELS[node.target.reasoning]
                if node.confirm:
                    detail += "   ·   待确认"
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
            reason or "载入后可修改分工。核对指令、服务和权限后，再点开始运行。"
        )

    def choose(self):
        if self.use.isEnabled() and self.list.currentRow() >= 0:
            self.flow = self.visible[self.list.currentRow()][0]
            self.accept()

    def import_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "导入模板", "", "流程 JSON (*.json)")
        if not path:
            return
        try:
            flow = read_flow(Path(path))
        except (OSError, ValueError):
            QMessageBox.warning(
                self, "无法导入", "请选择有效的流程 JSON，最多 1 MB，节点数量不超过 12。"
            )
            return
        self._edit(flow)

    def edit_current(self):
        flow, personal = self.visible[self.list.currentRow()]
        if not personal:
            flow = flow.model_copy(update={"name": (flow.name + " 副本")[:64]})
        self._edit(flow)

    def _edit(self, flow):
        # 编辑器也从模板读取校验函数，按需创建，避免首页加载整个编辑器。
        from ..node import BlueprintDialog

        dialog = BlueprintDialog(flow, self.backends, self, allow_preset=False)
        dialog.setWindowTitle("编辑模板 · 确认后保存到本地")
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
                "删除模板",
                f"删除「{flow.name}」？已创建的会话将保留。",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            != QMessageBox.StandardButton.Yes
        ):
            return
        try:
            if not config.delete_preset(flow.name):
                raise ValueError("模板已更改，请重新打开")
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "删除未完成", str(exc))
        self.reload()
