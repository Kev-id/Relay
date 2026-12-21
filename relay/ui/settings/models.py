"""本机 CLI 配置。凭据和工具交由 Agent 自己管理。"""

import re

from pydantic import ValidationError
from PySide6.QtCore import Qt, Signal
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
from ...providers import Backend, unavailable
from .. import theme
from ..widgets.common import ProgressRow, section

KINDS = [
    ("Codex CLI", "codex"),
    ("Claude Code", "claude"),
    ("Antigravity CLI", "agy"),
    ("OpenCode", "opencode"),
    ("Gemini CLI", "gemini"),
]

KIND_HINTS = {
    "codex": "分析使用 read-only 沙箱，授权执行使用 workspace-write。保留 Codex 本机配置。",
    "claude": "分析使用 plan 模式，执行使用 acceptEdits。工具与额外权限遵循 Claude Code 配置。",
    "gemini": "分析使用 plan 模式，执行使用 auto_edit。请先在终端登录 gemini。",
    "agy": "分析使用 plan 模式，执行使用 accept-edits。登录和工具由 agy 管理。",
    "opencode": "在 OpenCode 里用 /connect 连接 DeepSeek、GLM 等服务，再刷新列表。模型格式为 provider/model。分析用 plan，执行用 build。",
}
FIELD_NAMES = {"label": "显示名称", "kind": "Agent", "model": "模型 ID"}


def quote(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def dump(backends: dict[str, Backend]) -> str:
    lines = [
        "# 由 Relay 界面写入的本地模型配置，可手工编辑后重启。",
        "# 登录凭据由各 CLI 管理。",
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
            name = FIELD_NAMES.get(field, field or "配置")
            message = str(item.get("msg", "无效"))
            if item.get("type") == "string_pattern_mismatch":
                message = "格式不正确"
            elif item.get("type") == "missing":
                message = "不能为空"
            parts.append(f"{name}：{message}")
        return "；".join(dict.fromkeys(parts)) or "配置不完整"
    text = str(exc).strip()
    return text.splitlines()[-1] if text else "配置不完整"


class ModelsDialog(QDialog):
    probe_requested = Signal(object)
    models_requested = Signal(object)
    cancel_requested = Signal()

    def __init__(self, backends: dict[str, Backend], parent=None):
        super().__init__(parent)
        self.rows = {name: item.model_dump() for name, item in backends.items()}
        self.backends = dict(backends)
        self.current = ""
        self.setWindowTitle("本机 Agent")
        self.resize(840, 490)

        self.list = QListWidget()
        self.list.currentRowChanged.connect(self._select_row)
        add_blank = QPushButton("添加 Agent 配置")
        theme.set_icon(add_blank, "plus", theme.TEXT2, 15)
        add_blank.clicked.connect(self._add)

        self.list_box = QVBoxLayout()
        self.list_box.setContentsMargins(14, 12, 6, 12)
        self.list_box.setSpacing(8)
        self.list_box.addWidget(section("CLI Agent"))
        self.list_box.addWidget(self.list, 1)
        self.list_box.addWidget(add_blank)
        self.remove = QPushButton("移除此配置")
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
        self.fetch = QPushButton("拉取模型")
        theme.set_icon(self.fetch, "refresh-cw", theme.TEXT2, 15)
        self.fetch.setToolTip("读取本机 CLI 的模型目录")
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
        probe = QPushButton("测试连接")
        theme.set_icon(probe, "plug-zap", theme.TEXT2, 15)
        probe.clicked.connect(self._probe)
        probe.setEnabled(False)
        self.probe = probe
        self.probe.setToolTip("发起一次真实请求，可能产生费用")

        form = QFormLayout()
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(9)
        form.addRow("显示名称", self.label)
        form.addRow("执行程序", self.kind)
        form.addRow("默认模型", model_row)
        form.addRow("", self.hint)
        form.addRow("状态", self.state)
        form.addRow("", self.progress)
        form.addRow("", probe)

        right = QWidget()
        right_box = QVBoxLayout(right)
        right_box.setContentsMargins(8, 12, 14, 12)
        right_box.setSpacing(10)
        right_box.addWidget(section("Agent 设置"))
        right_box.addLayout(form)
        right_box.addStretch(1)

        self.note = QLabel("登录由各 CLI 管理。DeepSeek 和 GLM 可通过 OpenCode 接入。")
        self.note.setWordWrap(True)
        self.note.setStyleSheet(f"color: {theme.DIM}; font-size: {theme.TINY}px;")
        reset = QPushButton("重置 Agent 配置")
        theme.set_icon(reset, "rotate-ccw", theme.TEXT2, 15)
        reset.clicked.connect(self._reset)
        close = QPushButton("关闭")
        theme.set_icon(close, "x", theme.MUTED, 15)
        close.clicked.connect(self.reject)
        save = QPushButton("保存")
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
        item.setText(backend.label + ("  ·  未找到" if reason else ""))
        key = item.data(Qt.ItemDataRole.UserRole)
        item.setToolTip(f"{key} · {reason or '已检测到 CLI'}")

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
        self.hint.setText(KIND_HINTS.get(self.kind.currentData(), ""))
        self.fetch.setEnabled(self.kind.currentData() in REFRESHABLE)
        self.model.clear()
        kind = self.kind.currentData()
        if kind:
            backend = Backend(label=self.label.text() or kind, kind=kind)
            names, source = catalogue(backend)
            self.model.addItems(names)
            self.model.setCurrentText("")
            self.model.setToolTip(source)
            self._show_state(backend.model_dump())
            self.model.lineEdit().setPlaceholderText(
                "provider/model 或留空使用默认"
                if kind == "opencode"
                else "跟随 CLI 默认模型，或输入模型 ID"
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
            self.state.setText("配置不完整 · " + describe_error(exc))
            return
        self.state.setText(unavailable(backend) or "已检测到 CLI · 登录状态待验证")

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
                    self, "配置键不合法", "配置键只能包含字母、数字、下划线和短横线。"
                )
                return None
            try:
                built[name] = Backend(**row)
            except ValueError as exc:
                QMessageBox.warning(self, "配置不完整", f"{name} · {describe_error(exc)}")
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
            QMessageBox.warning(self, "保存失败", str(exc))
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
            self.state.setText("配置不完整 · " + describe_error(exc))
            return
        self.state.setText("")
        self.progress.start(
            f"正在连接 {row['label']}…",
            [
                (3, "已发送请求，等待模型回复…"),
                (10, "模型响应较慢，可以继续等待或取消"),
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
            self.state.setText("配置不完整 · " + describe_error(exc))
            return
        if backend.kind not in REFRESHABLE:
            self.state.setText("该 CLI 支持使用别名或输入模型 ID。")
            return
        self.state.setText("")
        self.progress.start(
            "正在读取模型列表…",
            [(5, "服务响应较慢，可以继续等待或取消")],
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
        self.state.setText(f"读取到 {len(names)} 个模型，可在下拉里选择或手工填写。")

    def show_models_error(self, message: str):
        self.progress.stop()
        self.fetch.setEnabled(self.kind.currentData() in REFRESHABLE)
        self.state.setText(message)

    def _reset(self):
        path = ROOT / "agents.local.toml"
        if not path.exists():
            self.note.setText("没有本地覆盖文件。")
            return
        choice = QMessageBox.question(
            self,
            "重置 Agent 配置",
            "将删除 agents.local.toml，重启后恢复默认 Agent 列表。",
        )
        if choice != QMessageBox.StandardButton.Yes:
            return
        try:
            path.unlink()
        except OSError as exc:
            QMessageBox.warning(self, "删除失败", str(exc))
            return
        self.note.setText("已删除本地配置，重启应用后生效。")

    def show_probe(self, message: str):
        self.progress.stop()
        self.state.setText(message)
        self.probe.setEnabled(True)

    def result_backends(self) -> dict[str, Backend]:
        return self.backends
