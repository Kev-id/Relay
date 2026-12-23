"""本机 CLI 配置。凭据和工具交由 Agent 自己管理。"""

import re

from pydantic import ValidationError
from PySide6.QtCore import QT_TRANSLATE_NOOP, QCoreApplication, Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ... import ROOT
from ...model_catalog import REFRESHABLE, catalogue
from ...providers import Backend
from .. import theme
from ..labels import catalog_source, unavailable
from ..widgets.common import ProgressRow, section

KINDS = [
    ("Codex CLI", "codex"),
    ("Claude Code", "claude"),
    ("Antigravity CLI", "agy"),
    ("OpenCode", "opencode"),
    ("Gemini CLI", "gemini"),
]

KIND_HINTS = {
    "codex": QT_TRANSLATE_NOOP(
        "ModelsDialog",
        "Analysis uses the read-only sandbox; approved execution uses workspace-write. "
        "Your local Codex configuration is kept.",
    ),
    "claude": QT_TRANSLATE_NOOP(
        "ModelsDialog",
        "Analysis uses plan mode; execution uses acceptEdits. Tools and extra permissions "
        "follow your Claude Code configuration.",
    ),
    "gemini": QT_TRANSLATE_NOOP(
        "ModelsDialog",
        "Analysis uses plan mode; execution uses auto_edit. Sign in to gemini in a terminal first.",
    ),
    "agy": QT_TRANSLATE_NOOP(
        "ModelsDialog",
        "Analysis uses plan mode; execution uses accept-edits. Sign-in and tools are managed by agy.",
    ),
    "opencode": QT_TRANSLATE_NOOP(
        "ModelsDialog",
        "Use /connect in OpenCode to reach DeepSeek, GLM and other services, then refresh. "
        "Models use the provider/model form. Analysis uses plan, execution uses build.",
    ),
}
FIELD_NAMES = {
    "label": QT_TRANSLATE_NOOP("ModelsDialog", "Display name"),
    "kind": QT_TRANSLATE_NOOP("ModelsDialog", "Agent"),
    "model": QT_TRANSLATE_NOOP("ModelsDialog", "Model ID"),
}


def quote(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def dump(backends: dict[str, Backend]) -> str:
    lines = [
        "# Local model configuration written by Relay UI. You may edit it manually and restart.",
        "# Login credentials are managed by each CLI.",
        "",
    ]
    for name, backend in backends.items():
        lines.append(f"[{name}]")
        lines.append(f"label = {quote(backend.label)}")
        lines.append(f"kind = {quote(backend.kind)}")
        if backend.model:
            lines.append(f"model = {quote(backend.model)}")
        lines.append("")
    return "\n".join(lines)


def describe_error(exc: Exception) -> str:
    """把 pydantic 的英文/URL 错误变成可读的字段说明。"""
    if isinstance(exc, ValidationError):
        parts = []
        for item in exc.errors():
            location = item.get("loc") or ()
            field = ".".join(str(part) for part in location if isinstance(part, str))
            name = QCoreApplication.translate("ModelsDialog", FIELD_NAMES.get(field, field))
            if not field:
                name = QCoreApplication.translate("ModelsDialog", "Configuration")
            message = QCoreApplication.translate("ModelsDialog", item.get("msg", "Invalid"))
            if item.get("type") == "string_pattern_mismatch":
                message = QCoreApplication.translate("ModelsDialog", "Wrong format")
            elif item.get("type") == "missing":
                message = QCoreApplication.translate("ModelsDialog", "Cannot be empty")
            parts.append(
                QCoreApplication.translate("ModelsDialog", "{}: {}").format(name, message)
            )
        return "; ".join(dict.fromkeys(parts)) or QCoreApplication.translate(
            "ModelsDialog", "Incomplete configuration"
        )
    text = str(exc).strip()
    return (
        text.splitlines()[-1]
        if text
        else QCoreApplication.translate("ModelsDialog", "Incomplete configuration")
    )


class ModelsDialog(QDialog):
    probe_requested = Signal(object)
    models_requested = Signal(object)
    cancel_requested = Signal()

    def __init__(self, backends: dict[str, Backend], parent=None):
        super().__init__(parent)
        self.rows = {name: item.model_dump() for name, item in backends.items()}
        self.backends = dict(backends)
        self.current = ""
        self.setWindowTitle(self.tr("Local agents"))
        self.resize(840, 490)

        self.list = QListWidget()
        self.list.currentRowChanged.connect(self._select_row)
        add_blank = QPushButton(self.tr("Add agent configuration"))
        theme.set_icon(add_blank, "plus", theme.TEXT2, 15)
        add_blank.clicked.connect(self._add)

        self.list_box = QVBoxLayout()
        self.list_box.setContentsMargins(14, 12, 6, 12)
        self.list_box.setSpacing(8)
        self.list_box.addWidget(section(self.tr("CLI agents")))
        self.list_box.addWidget(self.list, 1)
        self.list_box.addWidget(add_blank)
        self.remove = QPushButton(self.tr("Remove this configuration"))
        theme.set_icon(self.remove, "trash", theme.TEXT2, 15)
        self.remove.clicked.connect(self._remove)
        self.remove.hide()
        self.list_box.addWidget(self.remove)

        self.label = QLineEdit()
        self.kind = QComboBox()
        for text, value in KINDS:
            self.kind.addItem(text, value)
        self.kind.currentIndexChanged.connect(self._hint)
        self.model = QComboBox()
        self.model.setEditable(True)
        self.model.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.model.setMinimumWidth(200)
        self.fetch = QPushButton(self.tr("Fetch models"))
        theme.set_icon(self.fetch, "refresh-cw", theme.TEXT2, 15)
        self.fetch.setToolTip(self.tr("Read the model catalogue from the local CLI"))
        self.fetch.clicked.connect(self._fetch_models)
        model_row = QWidget()
        model_box = QHBoxLayout(model_row)
        model_box.setContentsMargins(0, 0, 0, 0)
        model_box.setSpacing(6)
        model_box.addWidget(self.model, 1)
        model_box.addWidget(self.fetch)
        self.hint = QLabel()
        self.hint.setWordWrap(True)
        self.hint.setStyleSheet(f"color: {theme.DIM}; font-size: {theme.TINY}px;")
        self.state = QLabel()
        self.state.setWordWrap(True)
        self.state.setStyleSheet(f"color: {theme.MUTED}; font-size: {theme.SMALL}px;")
        self.progress = ProgressRow()
        self.progress.cancel.connect(self.cancel_requested.emit)
        probe = QPushButton(self.tr("Test connection"))
        theme.set_icon(probe, "plug-zap", theme.TEXT2, 15)
        probe.clicked.connect(self._probe)
        probe.setEnabled(False)
        self.probe = probe
        self.probe.setToolTip(self.tr("Sends one real request and may incur cost"))

        form = QFormLayout()
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(9)
        form.addRow(self.tr("Display name"), self.label)
        form.addRow(self.tr("Executable"), self.kind)
        form.addRow(self.tr("Default model"), model_row)
        form.addRow("", self.hint)
        form.addRow(self.tr("Status"), self.state)
        form.addRow("", self.progress)
        form.addRow("", probe)

        right = QWidget()
        right_box = QVBoxLayout(right)
        right_box.setContentsMargins(8, 12, 14, 12)
        right_box.setSpacing(10)
        right_box.addWidget(section(self.tr("Agent settings")))
        right_box.addLayout(form)
        right_box.addStretch(1)

        self.note = QLabel(
            self.tr(
                "Sign-in is managed by each CLI. DeepSeek and GLM connect through OpenCode."
            )
        )
        self.note.setWordWrap(True)
        self.note.setStyleSheet(f"color: {theme.DIM}; font-size: {theme.TINY}px;")
        reset = QPushButton(self.tr("Reset agent configuration"))
        theme.set_icon(reset, "rotate-ccw", theme.TEXT2, 15)
        reset.clicked.connect(self._reset)
        close = QPushButton(self.tr("Close"))
        theme.set_icon(close, "x", theme.MUTED, 15)
        close.clicked.connect(self.reject)
        save = QPushButton(self.tr("Save"))
        theme.set_icon(save, "save", "#ffffff", 15)
        save.setObjectName("Primary")
        save.clicked.connect(self._save)
        foot = QHBoxLayout()
        foot.setContentsMargins(14, 0, 14, 12)
        foot.setSpacing(8)
        foot.addWidget(self.note, 1)
        foot.addWidget(reset)
        foot.addWidget(close)
        foot.addWidget(save)

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        body.addLayout(self.list_box)
        body.addWidget(right, 1)
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.addLayout(body, 1)
        box.addLayout(foot)

        for name in self.rows:
            self._add_item(name)
        if self.list.count():
            self.list.setCurrentRow(0)

    def _add_item(self, name):
        item = QListWidgetItem()
        item.setData(Qt.ItemDataRole.UserRole, name)
        self._decorate(item, self.rows[name])
        self.list.addItem(item)

    @staticmethod
    def _decorate(item, row):
        backend = Backend(label=row["label"], kind=row["kind"])
        reason = unavailable(backend)
        item.setIcon(
            theme.icon(
                "circle-question-mark" if reason else "circle-check",
                theme.DIM if reason else theme.ACCENT,
                16,
            )
        )
        suffix = (
            "  ·  " + QCoreApplication.translate("ModelsDialog", "Not found") if reason else ""
        )
        item.setText(backend.label + suffix)
        key = item.data(Qt.ItemDataRole.UserRole)
        item.setToolTip(
            "{} · {}".format(
                key,
                reason or QCoreApplication.translate("ModelsDialog", "CLI detected"),
            )
        )

    def _select_row(self, index):
        item = self.list.item(index)
        self._switch(item.data(Qt.ItemDataRole.UserRole) if item else "")

    def _remove(self):
        if not re.fullmatch(r"agent\d*", self.current):
            return
        name, self.current = self.current, ""
        self.rows.pop(name)
        self.list.takeItem(self.list.currentRow())
        if not self.list.count():
            self._switch("")

    def _hint(self):
        if self.progress.timer.isActive():
            self.cancel_requested.emit()
            self.progress.stop()
            self.probe.setEnabled(True)
        self.hint.setText(
            QCoreApplication.translate(
                "ModelsDialog", KIND_HINTS.get(self.kind.currentData(), "")
            )
        )
        self.fetch.setEnabled(self.kind.currentData() in REFRESHABLE)
        self.model.clear()
        kind = self.kind.currentData()
        if kind:
            backend = Backend(label=self.label.text() or kind, kind=kind)
            names, source = catalogue(backend)
            self.model.addItems(names)
            self.model.setCurrentText("")
            self.model.setToolTip(catalog_source(source))
            self._show_state(backend.model_dump())
            self.model.lineEdit().setPlaceholderText(
                self.tr("provider/model, or empty for the default")
                if kind == "opencode"
                else self.tr("Follow the CLI default model, or type a model ID")
            )

    def _form(self):
        return {
            "label": self.label.text().strip() or self.current,
            "kind": self.kind.currentData(),
            "model": self.model.currentText().strip(),
        }

    def _switch(self, name: str):
        if self.progress.timer.isActive():
            self.cancel_requested.emit()
        self._commit()
        self.progress.stop()
        self.current = name
        row = self.rows.get(name)
        self.remove.setVisible(bool(re.fullmatch(r"agent\d*", name)))
        self.probe.setEnabled(bool(name))
        self.model.clear()
        if not row:
            self._hint()
            return
        self.label.setText(row["label"])
        index = self.kind.findData(row["kind"])
        self.kind.blockSignals(True)
        self.kind.setCurrentIndex(max(0, index))
        self.kind.blockSignals(False)
        self._hint()
        self.model.setCurrentText(row["model"])
        self._show_state(row)

    def _show_state(self, row: dict):
        try:
            backend = Backend(**row)
        except ValueError as exc:
            self.state.setText(self.tr("Incomplete configuration · ") + describe_error(exc))
            return
        self.state.setText(
            unavailable(backend) or self.tr("CLI detected · sign-in status not verified yet")
        )

    def _unique(self, base: str) -> str:
        name = base
        number = 2
        while name in self.rows:
            name = f"{base}{number}"
            number += 1
        return name

    def _add(self):
        self._commit()
        name = self._unique("agent")
        self.rows[name] = Backend(label=name, kind="opencode").model_dump()
        self._add_item(name)
        self.list.setCurrentRow(self.list.count() - 1)
        self.label.setFocus()
        self.label.selectAll()

    def _commit(self):
        if self.current and self.current in self.rows:
            self.rows[self.current] = self._form()
            row = self.rows[self.current]
            self._show_state(row)
            for index in range(self.list.count()):
                item = self.list.item(index)
                if item.data(Qt.ItemDataRole.UserRole) == self.current:
                    self._decorate(item, row)
                    break

    def _backends(self) -> dict[str, Backend] | None:
        built = {}
        for name, row in self.rows.items():
            if not re.fullmatch(r"[a-zA-Z0-9_-]{1,48}", name):
                QMessageBox.warning(
                    self,
                    self.tr("Invalid configuration key"),
                    self.tr("Keys may only contain letters, digits, underscores and dashes."),
                )
                return None
            try:
                built[name] = Backend(**row)
            except ValueError as exc:
                QMessageBox.warning(
                    self, self.tr("Incomplete configuration"), f"{name} · {describe_error(exc)}"
                )
                return None
        return built

    def _save(self):
        self._commit()
        built = self._backends()
        if built is None:
            return
        try:
            path = ROOT / "agents.local.toml"
            temp = path.with_suffix(".tmp")
            temp.write_text(dump(built), encoding="utf-8")
            temp.replace(path)
        except OSError as exc:
            QMessageBox.warning(self, self.tr("Save failed"), str(exc))
            return
        self.backends = built
        self.accept()

    def _probe(self):
        self._commit()
        row = self.rows.get(self.current)
        if not row:
            return
        try:
            backend = Backend(**row)
        except ValueError as exc:
            self.state.setText(self.tr("Incomplete configuration · ") + describe_error(exc))
            return
        self.state.setText("")
        self.progress.start(
            self.tr("Connecting to {}…").format(row["label"]),
            [
                (3, self.tr("Request sent, waiting for the model to reply…")),
                (10, self.tr("The model is slow to respond; keep waiting or cancel")),
            ],
        )
        self.probe.setEnabled(False)
        self.probe_requested.emit(backend)

    def _fetch_models(self):
        self._commit()
        row = self.rows.get(self.current)
        if not row:
            return
        try:
            backend = Backend(**row)
        except ValueError as exc:
            self.state.setText(self.tr("Incomplete configuration · ") + describe_error(exc))
            return
        if backend.kind not in REFRESHABLE:
            self.state.setText(self.tr("This CLI supports aliases or typing a model ID."))
            return
        self.state.setText("")
        self.progress.start(
            self.tr("Reading the model list…"),
            [(5, self.tr("The service is slow to respond; keep waiting or cancel"))],
        )
        self.fetch.setEnabled(False)
        self.models_requested.emit(backend)

    def show_models(self, names: list[str]):
        self.progress.stop()
        self.fetch.setEnabled(self.kind.currentData() in REFRESHABLE)
        current = self.model.currentText().strip()
        self.model.clear()
        self.model.addItems(names)
        if current:
            self.model.setCurrentText(current)
        else:
            self.model.setCurrentText("")
        self.state.setText(
            self.tr("Loaded {} models; pick one from the list or type your own.").format(
                len(names)
            )
        )

    def show_models_error(self, message: str):
        self.progress.stop()
        self.fetch.setEnabled(self.kind.currentData() in REFRESHABLE)
        self.state.setText(message)

    def _reset(self):
        path = ROOT / "agents.local.toml"
        if not path.exists():
            self.note.setText(self.tr("There is no local override file."))
            return
        choice = QMessageBox.question(
            self,
            self.tr("Reset agent configuration"),
            self.tr(
                "This deletes agents.local.toml; the default agent list returns after a restart."
            ),
        )
        if choice != QMessageBox.StandardButton.Yes:
            return
        try:
            path.unlink()
        except OSError as exc:
            QMessageBox.warning(self, self.tr("Delete failed"), str(exc))
            return
        self.note.setText(self.tr("Local configuration deleted; it applies after a restart."))

    def show_probe(self, message: str):
        self.progress.stop()
        self.state.setText(message)
        self.probe.setEnabled(True)

    def result_backends(self) -> dict[str, Backend]:
        return self.backends
