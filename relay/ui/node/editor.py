"""流程图编辑器：节点、依赖、模型、权限和确认点。"""

import json
from pathlib import Path

from pydantic import ValidationError
from PySide6.QtCore import QT_TRANSLATE_NOOP, QCoreApplication, Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from ...core.blueprint import Blueprint, Node, ReviewTrigger
from ...core.sessions.models import MAX_NODES, MAX_PARALLEL
from ...providers import Backend, Target
from .. import theme
from ..session.presets import read_flow, save_template
from ..settings.model_choice import ModelChoice
from ..settings.role import DepthChoice, RoleChoice

MODES = [
    (QT_TRANSLATE_NOOP("labels", "Read-only"), "read"),
    (QT_TRANSLATE_NOOP("labels", "Execute"), "native"),
]


def blank_draft(identifier: str) -> dict:
    return {
        "id": identifier,
        "name": identifier,
        "provider": "",
        "model": "",
        "instruction": QCoreApplication.translate(
            "BlueprintDialog", "Describe what this node should do."
        ),
        "needs": [],
        "mode": "read",
        "confirm": False,
        "when": "",
        "timeout": 600,
        "retries": 0,
    }


def draft_of(node: Node) -> dict:
    return {
        "id": node.id,
        "name": node.name,
        "provider": node.target.provider,
        "model": node.target.model,
        "target_instruction": node.target.instruction,
        "reasoning": node.target.reasoning,
        "instruction": node.instruction,
        "needs": list(node.needs),
        "mode": node.mode,
        "confirm": node.confirm,
        "when": node.when,
        "timeout": node.timeout,
        "retries": node.retries,
    }


def to_node(draft: dict) -> Node:
    return Node(
        id=draft["id"],
        name=draft["name"],
        target=Target(
            provider=draft["provider"],
            model=draft["model"],
            instruction=draft.get("target_instruction", ""),
            reasoning=draft.get("reasoning", ""),
        ),
        instruction=draft["instruction"],
        needs=draft["needs"],
        mode=draft["mode"],
        confirm=draft["confirm"],
        when=draft["when"],
        timeout=draft["timeout"],
        retries=draft["retries"],
    )


class BlueprintDialog(QDialog):
    """返回修改后的流程副本，不直接改动正在运行的任务。"""

    def __init__(
        self,
        blueprint: Blueprint,
        backends: dict[str, Backend],
        parent=None,
        allow_preset: bool = True,
    ):
        super().__init__(parent)
        self.backends = backends
        self.allow_preset = allow_preset
        self.blueprint: Blueprint | None = None
        self.drafts = [draft_of(node) for node in blueprint.nodes]
        self.current = -1
        self.form_owner = -1
        self.setWindowTitle(self.tr("Edit workflow"))
        self.resize(1020, 720)

        self.name = QLineEdit(blueprint.name)
        self.parallel = QSpinBox()
        self.parallel.setRange(1, MAX_PARALLEL)
        self.parallel.setValue(blueprint.parallel)
        top = QHBoxLayout()
        top.setContentsMargins(14, 12, 14, 6)
        top.setSpacing(8)
        top.addWidget(QLabel(self.tr("Workflow name")))
        top.addWidget(self.name, 1)
        top.addWidget(QLabel(self.tr("Parallel")))
        top.addWidget(self.parallel)

        self.list = QListWidget()
        self.list.setFixedWidth(190)
        self.list.currentRowChanged.connect(self._switch)
        add = QPushButton(self.tr("New"))
        theme.set_icon(add, "plus", theme.TEXT2, 15)
        add.clicked.connect(self._add)
        copy = QPushButton(self.tr("Duplicate"))
        theme.set_icon(copy, "copy", theme.TEXT2, 15)
        copy.clicked.connect(self._duplicate)
        remove = QPushButton(self.tr("Delete"))
        remove.setObjectName("Danger")
        theme.set_icon(remove, "trash", theme.RED, 15)
        remove.clicked.connect(self._delete)
        tools = QHBoxLayout()
        tools.setSpacing(6)
        tools.addWidget(add)
        tools.addWidget(copy)
        tools.addWidget(remove)
        left = QWidget()
        left_box = QVBoxLayout(left)
        left_box.setContentsMargins(14, 4, 6, 12)
        left_box.setSpacing(8)
        left_box.addWidget(self.list, 1)
        left_box.addLayout(tools)

        self.f_name = QLineEdit()
        self.f_provider = QComboBox()
        for key, backend in backends.items():
            self.f_provider.addItem(f"{backend.label} · {key}", key)
        self.f_model = ModelChoice()
        self.f_provider.currentIndexChanged.connect(
            lambda: self.f_model.configure(self.backends.get(self.f_provider.currentData()))
        )
        self.depth = DepthChoice()
        self.role = RoleChoice()
        self.f_provider.currentIndexChanged.connect(
            lambda: self.depth.configure(self.backends.get(self.f_provider.currentData()))
        )
        self.f_model.lineEdit().setPlaceholderText(
            self.tr("Leave empty for the service default model")
        )
        self.f_instruction = QPlainTextEdit()
        self.f_instruction.setMinimumHeight(96)
        self.f_mode = QComboBox()
        for label, value in MODES:
            self.f_mode.addItem(QCoreApplication.translate("labels", label), value)
        self.f_needs = QListWidget()
        self.f_needs.setFixedHeight(96)
        self.f_confirm = QCheckBox(self.tr("Pause when done and wait for confirmation"))
        self.f_when = QLineEdit()
        self.f_when.setPlaceholderText(
            self.tr(
                "Run only when upstream output contains this text; leave empty to always run"
            )
        )
        self.f_trigger = QComboBox()
        self.f_trigger.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.f_trigger.setMinimumContentsLength(10)
        self.f_trigger.currentIndexChanged.connect(
            lambda index: self.f_when.setVisible(index == 0)
        )
        self.f_timeout = QSpinBox()
        self.f_timeout.setRange(30, 7200)
        self.f_timeout.setSuffix(" s")
        self.f_retries = QSpinBox()
        self.f_retries.setRange(0, 3)
        self.f_mode.currentIndexChanged.connect(self._update_retries)

        form = QFormLayout()
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(8)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        form.addRow(self.tr("Name"), self.f_name)
        form.addRow(self.tr("Service"), self.f_provider)
        models = QHBoxLayout()
        models.addWidget(self.f_model, 3)
        models.addWidget(QLabel(self.tr("Reasoning effort")))
        models.addWidget(self.depth, 1)
        form.addRow(self.tr("Model"), models)
        form.addRow(self.tr("Role focus"), self.role)
        form.addRow(self.tr("Instruction"), self.f_instruction)
        form.addRow(self.tr("Permissions"), self.f_mode)
        form.addRow(self.tr("Dependencies"), self.f_needs)
        conditions = QHBoxLayout()
        conditions.addWidget(self.f_trigger)
        conditions.addWidget(self.f_when, 1)
        form.addRow(self.tr("Condition"), conditions)
        form.addRow(self.tr("Confirmation"), self.f_confirm)
        row = QHBoxLayout()
        row.addWidget(self.f_timeout)
        row.addWidget(QLabel(self.tr("Retries")))
        row.addWidget(self.f_retries)
        row.addStretch(1)
        form.addRow(self.tr("Timeout"), row)

        self.hint = QLabel(
            self.tr(
                "During analysis the agent works in the project with native read-only or "
                "plan mode. Execute nodes need approval each time and may modify the "
                "project and run commands. Actual permissions depend on the CLI."
            )
        )
        self.hint.setWordWrap(True)
        self.hint.setStyleSheet(f"color: {theme.DIM}; font-size: {theme.TINY}px;")

        right = QWidget()
        right_box = QVBoxLayout(right)
        right_box.setContentsMargins(6, 4, 14, 12)
        right_box.setSpacing(8)
        right_box.addLayout(form)
        right_box.addWidget(self.hint)
        right_box.addStretch(1)

        splitter = QSplitter()
        splitter.addWidget(left)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(right)
        splitter.addWidget(scroll)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)

        self.status = QLabel()
        self.status.setObjectName("Dim")
        self.status.setStyleSheet(f"font-size: {theme.SMALL}px;")
        import_button = QPushButton(self.tr("Import"))
        theme.set_icon(import_button, "folder-open", theme.TEXT2, 15)
        import_button.clicked.connect(self._import)
        export_button = QPushButton(self.tr("Export"))
        theme.set_icon(export_button, "download", theme.TEXT2, 15)
        export_button.clicked.connect(self._export)
        preset_button = QPushButton(self.tr("Save as template"))
        theme.set_icon(preset_button, "layout-template", theme.TEXT2, 15)
        preset_button.clicked.connect(self._preset)
        cancel = QPushButton(self.tr("Cancel"))
        theme.set_icon(cancel, "x", theme.MUTED, 15)
        cancel.clicked.connect(self.reject)
        confirm = QPushButton(self.tr("OK"))
        confirm.setObjectName("Primary")
        theme.set_icon(confirm, "check", "#ffffff", 15)
        confirm.clicked.connect(self._accept)
        foot = QHBoxLayout()
        foot.setContentsMargins(14, 0, 14, 12)
        foot.setSpacing(8)
        foot.addWidget(self.status, 1)
        foot.addWidget(import_button)
        foot.addWidget(export_button)
        if allow_preset:
            foot.addWidget(preset_button)
        foot.addWidget(cancel)
        foot.addWidget(confirm)

        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(4)
        box.addLayout(top)
        box.addWidget(splitter, 1)
        box.addLayout(foot)

        for draft in self.drafts:
            self.list.addItem(self._label(draft))
        if self.drafts:
            self.list.setCurrentRow(0)
        else:
            self._add()

    def _label(self, draft: dict) -> str:
        mark = {
            "read": self.tr("Analysis"),
            "native": self.tr("Execute"),
        }[draft["mode"]]
        suffix = self.tr(" · Confirm") if draft["confirm"] else ""
        return f"{draft['name']}   [{mark}]{suffix}"

    def _refresh_list(self):
        row = self.list.currentRow()
        self.list.blockSignals(True)
        self.list.clear()
        for draft in self.drafts:
            self.list.addItem(self._label(draft))
        self.list.setCurrentRow(min(row, len(self.drafts) - 1))
        self.list.blockSignals(False)

    def _commit(self):
        if not 0 <= self.form_owner < len(self.drafts):
            return
        draft = self.drafts[self.form_owner]
        draft["name"] = self.f_name.text().strip() or draft["id"]
        draft["reasoning"] = self.depth.currentData()
        draft["target_instruction"] = self.role.value()
        draft["provider"] = self.f_provider.currentData() or ""
        draft["model"] = self.f_model.text().strip()
        draft["instruction"] = self.f_instruction.toPlainText().strip()
        draft["mode"] = self.f_mode.currentData()
        draft["needs"] = [
            self.f_needs.item(i).data(Qt.ItemDataRole.UserRole)
            for i in range(self.f_needs.count())
            if self.f_needs.item(i).checkState() == Qt.CheckState.Checked
        ]
        draft["confirm"] = self.f_confirm.isChecked()
        trigger = self.f_trigger.currentData()
        draft["when"] = ReviewTrigger(review=trigger) if trigger else self.f_when.text().strip()
        draft["timeout"] = self.f_timeout.value()
        draft["retries"] = self.f_retries.value()

    def _update_retries(self):
        native = self.f_mode.currentData() == "native"
        self.f_retries.setEnabled(not native)
        self.f_retries.setToolTip(
            self.tr("Native execution needs a new approval after a failure")
            if native
            else self.tr("Automatic retries after an error")
        )
        if native:
            self.f_retries.setValue(0)

    def _load(self):
        self.form_owner = self.current
        draft = self.drafts[self.current]
        self.f_name.setText(draft["name"])
        index = self.f_provider.findData(draft["provider"])
        if index < 0 and draft["provider"]:
            self.f_provider.addItem(
                draft["provider"] + " · " + self.tr("Not configured"), draft["provider"]
            )
            index = self.f_provider.count() - 1
        self.f_provider.setCurrentIndex(max(0, index))
        self.f_model.configure(self.backends.get(self.f_provider.currentData()), draft["model"])
        self.depth.configure(self.backends.get(draft["provider"]), draft.get("reasoning", ""))
        self.role.set_value(draft.get("target_instruction", ""))
        self.f_instruction.setPlainText(draft["instruction"])
        self.f_mode.setCurrentIndex(max(0, self.f_mode.findData(draft["mode"])))
        self.f_needs.clear()
        for other in self.drafts:
            if other["id"] == draft["id"]:
                continue
            item = QListWidgetItem(other["name"] + f"  #{other['id']}")
            item.setData(Qt.ItemDataRole.UserRole, other["id"])
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(
                Qt.CheckState.Checked
                if other["id"] in draft["needs"]
                else Qt.CheckState.Unchecked
            )
            self.f_needs.addItem(item)
        self.f_confirm.setChecked(draft["confirm"])
        when = draft["when"]
        self.f_trigger.clear()
        self.f_trigger.addItem(self.tr("Text condition"), "")
        for other in self.drafts:
            if other["id"] != draft["id"]:
                self.f_trigger.addItem(
                    self.tr("Challenge response · ") + other["name"], other["id"]
                )
        self.f_when.setText(when if isinstance(when, str) else "")
        if isinstance(when, ReviewTrigger):
            if self.f_trigger.findData(when.review) < 0:
                self.f_trigger.addItem(self.tr("Missing review · ") + when.review, when.review)
            self.f_trigger.setCurrentIndex(self.f_trigger.findData(when.review))
        self.f_timeout.setValue(draft["timeout"])
        self.f_retries.setValue(draft["retries"])
        self._update_retries()

    def _switch(self, row: int):
        if row == self.form_owner:
            return
        self._commit()
        self.current = row
        self._refresh_list()
        if 0 <= row < len(self.drafts):
            self._load()

    def select_node(self, node_id: str):
        for index, draft in enumerate(self.drafts):
            if draft["id"] == node_id:
                self.list.setCurrentRow(index)
                return

    def _next_id(self) -> str:
        used = {draft["id"] for draft in self.drafts}
        number = 1
        while f"n{number}" in used:
            number += 1
        return f"n{number}"

    def _add(self):
        self._commit()
        if not self._room():
            return
        identifier = self._next_id()
        draft = blank_draft(identifier)
        if self.backends:
            draft["provider"] = next(iter(self.backends))
        self.drafts.append(draft)
        self.current = len(self.drafts) - 1
        self._refresh_list()
        self.list.setCurrentRow(self.current)
        self._load()

    def _room(self) -> bool:
        if len(self.drafts) >= MAX_NODES:
            QMessageBox.information(
                self,
                self.tr("Node limit reached"),
                self.tr("A run allows at most {} nodes; merge or remove some first.").format(
                    MAX_NODES
                ),
            )
            return False
        return True

    def _duplicate(self):
        if not 0 <= self.current < len(self.drafts):
            return
        self._commit()
        if not self._room():
            return
        source = self.drafts[self.current]
        draft = {**source, "needs": list(source["needs"])}
        draft["id"] = self._next_id()
        draft["name"] = draft["name"] + self.tr(" copy")
        self.drafts.insert(self.current + 1, draft)
        self.current += 1
        self._refresh_list()
        self.list.setCurrentRow(self.current)
        self._load()

    def _delete(self):
        if not 0 <= self.current < len(self.drafts) or len(self.drafts) == 1:
            return
        self.form_owner = -1
        removed = self.drafts.pop(self.current)
        for draft in self.drafts:
            draft["needs"] = [key for key in draft["needs"] if key != removed["id"]]
        self.current = min(self.current, len(self.drafts) - 1)
        self._refresh_list()
        self.list.setCurrentRow(self.current)
        self._load()

    def _import(self):
        path, _ = QFileDialog.getOpenFileName(
            self, self.tr("Import workflow"), "", self.tr("Workflow JSON (*.json)")
        )
        if not path:
            return
        try:
            blueprint = read_flow(Path(path))
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, self.tr("Import failed"), str(exc))
            return
        self.name.setText(blueprint.name)
        self.parallel.setValue(blueprint.parallel)
        self.form_owner = -1
        self.drafts = [draft_of(node) for node in blueprint.nodes]
        self.current = 0
        self._refresh_list()
        self.list.setCurrentRow(0)
        self._load()
        self.status.setText(self.tr("Imported {}").format(Path(path).name))

    def _export(self):
        blueprint = self._build(silent=True)
        if not blueprint:
            return
        path, _ = QFileDialog.getSaveFileName(
            self,
            self.tr("Export workflow"),
            blueprint.name + ".json",
            self.tr("Workflow JSON (*.json)"),
        )
        if not path:
            return
        try:
            Path(path).write_text(
                json.dumps(blueprint.model_dump(), ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except OSError as exc:
            QMessageBox.warning(self, self.tr("Export failed"), str(exc))
            return
        self.status.setText(self.tr("Exported ") + Path(path).name)

    def _preset(self):
        blueprint = self._build(silent=True)
        if not blueprint:
            return
        if save_template(self, blueprint):
            self.status.setText(self.tr("Saved template · {}").format(blueprint.name))

    def _build(self, silent: bool = False) -> Blueprint | None:
        self._commit()
        if not self.drafts:
            if not silent:
                QMessageBox.warning(
                    self, self.tr("Empty workflow"), self.tr("At least one node is required.")
                )
            return None
        try:
            nodes = [to_node(draft) for draft in self.drafts]
            blueprint = Blueprint(
                name=self.name.text().strip() or self.tr("Custom workflow"),
                nodes=nodes,
                parallel=self.parallel.value(),
            )
        except ValidationError as exc:
            if not silent:
                first = exc.errors()[0]
                QMessageBox.warning(
                    self,
                    self.tr("Incomplete workflow"),
                    "{}: {}".format(".".join(str(x) for x in first["loc"]), first["msg"]),
                )
            self.status.setText(self.tr("Complete the required fields before saving"))
            return None
        return blueprint

    def _accept(self):
        blueprint = self._build()
        if blueprint is None:
            return
        self.blueprint = blueprint
        self.accept()

    def result_blueprint(self) -> Blueprint | None:
        return self.blueprint
