"""模型选择：服务、具体模型与思考深度。

模型来自本机目录、服务列表和标注来源的候选项，也可手工输入。
未安装/未配置的服务也会列出，并说明缺什么，而不是从列表里消失。
"""

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
)

from ...model_catalog import REFRESHABLE, catalogue
from ...providers import Backend, Target, unavailable
from .. import theme
from ..widgets.common import ProgressRow

REASONING = [("默认", ""), ("低", "low"), ("中", "medium"), ("高", "high")]

KIND_HINTS = {
    "codex": "可手动输入模型 ID，留空用默认；支持思考深度。",
    "claude": "留空跟随 CLI 默认，可选思考深度。",
    "gemini": "可手动输入模型 ID，留空用默认；此服务不传思考深度。",
    "agy": "留空跟随 CLI 默认，可选思考深度。",
    "opencode": "在 OpenCode 中连接服务后刷新，可输入 provider/model。",
}


class ModelPicker(QDialog):
    models_requested = Signal(object)
    manage_requested = Signal()
    cancel_requested = Signal()

    def __init__(self, backends: dict[str, Backend], target: Target | None = None, parent=None):
        super().__init__(parent)
        self.backends = backends
        self.managing = False
        self.setWindowTitle("模型")
        self.setMinimumWidth(480)
        self.service = QComboBox()
        self.service.setToolTip("选择由哪个服务执行")
        for key, backend in backends.items():
            reason = unavailable(backend)
            label = backend.label + (" · 未配置" if reason else "")
            self.service.addItem(label, key)
        self.service.currentIndexChanged.connect(self._fill_models)
        self.model = QComboBox()
        self.model.setEditable(True)
        self.model.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.model.setToolTip("留空使用服务默认模型，也可以直接输入模型 ID")
        self.model.lineEdit().setPlaceholderText("留空 = 默认模型，或输入模型 ID")
        self.refresh = QPushButton("拉取")
        self.refresh.setObjectName("Ghost")
        self.refresh.setToolTip("从服务读取可用模型")
        theme.set_icon(self.refresh, "refresh-cw", theme.TEXT2, 15)
        self.refresh.clicked.connect(self._refresh)
        model_row = QHBoxLayout()
        model_row.setSpacing(6)
        model_row.addWidget(self.model, 1)
        model_row.addWidget(self.refresh)
        self.reasoning = QComboBox()
        for label, value in REASONING:
            self.reasoning.addItem(label, value)
        self.reasoning.setToolTip("更高会思考更久，也更慢")
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setStyleSheet(f"color: {theme.MUTED}; font-size: {theme.TINY}px;")
        self.progress = ProgressRow()
        self.progress.cancel.connect(self.cancel_requested.emit)

        form = QFormLayout()
        form.setSpacing(10)
        form.addRow("服务", self.service)
        form.addRow("模型", model_row)
        form.addRow("思考", self.reasoning)
        form.addRow("", self.status)
        form.addRow("", self.progress)

        manage = QPushButton("管理服务")
        manage.setObjectName("Ghost")
        manage.setToolTip("配置本机 CLI 和默认模型")
        theme.set_icon(manage, "settings", theme.TEXT2, 15)
        manage.clicked.connect(self._manage)
        cancel = QPushButton("取消")
        cancel.clicked.connect(self.reject)
        self.apply_button = apply = QPushButton("应用")
        apply.setObjectName("Primary")
        theme.set_icon(apply, "check", "#ffffff", 15)
        apply.clicked.connect(self.accept)
        foot = QHBoxLayout()
        foot.setSpacing(6)
        foot.addWidget(manage)
        foot.addStretch(1)
        foot.addWidget(cancel)
        foot.addWidget(apply)
        box = QVBoxLayout(self)
        box.setContentsMargins(18, 16, 18, 14)
        box.setSpacing(12)
        box.addLayout(form)
        box.addLayout(foot)

        if target is not None:
            self.set_target(target)
        elif self.service.count():
            self._fill_models()

    def set_target(self, target: Target):
        index = self.service.findData(target.provider)
        if index >= 0:
            self.service.setCurrentIndex(index)
        self._fill_models()
        if target.model:
            self.model.setCurrentText(target.model)
        index = self.reasoning.findData(target.reasoning)
        if index >= 0 and self.reasoning.isEnabled():
            self.reasoning.setCurrentIndex(index)

    def target(self) -> Target | None:
        provider = self.service.currentData()
        if not provider:
            return None
        model = self.model.currentText().strip()
        return Target(
            provider=provider,
            model="" if model == "默认" else model,
            reasoning=self.reasoning.currentData() or "",
        )

    def accept(self):
        if not self.managing:
            try:
                if not self.apply_button.isEnabled() or not self.target():
                    return
            except ValueError:
                self.status.setText("模型 ID 格式有误，请检查空格和特殊字符。")
                self.status.show()
                return
        super().accept()

    def _fill_models(self):
        if self.progress.timer.isActive():
            self.cancel_requested.emit()
        key = self.service.currentData()
        backend = self.backends.get(key) if key else None
        self.reasoning.setCurrentIndex(0)
        self.model.blockSignals(True)
        self.model.clear()
        self.model.addItem("默认", "")
        for name in catalogue(backend)[0]:
            self.model.addItem(name, name)
        self.model.setCurrentIndex(0)
        self.model.blockSignals(False)
        self._sync_state(backend)

    def _sync_state(self, backend: Backend | None = None):
        key = self.service.currentData()
        backend = backend or (self.backends.get(key) if key else None)
        if backend is None:
            self.refresh.hide()
            self.status.setText("")
            self.status.hide()
            return
        reason = unavailable(backend)
        self.apply_button.setEnabled(not reason)
        self.reasoning.setEnabled(backend.kind != "gemini")
        if not self.reasoning.isEnabled():
            self.reasoning.setCurrentIndex(0)
        if reason:
            self.status.setText(
                f"这个服务暂不可用：{reason}。先点「管理服务」配置，或换一个服务。"
            )
            self.status.show()
            self.refresh.hide()
            return
        self.refresh.setVisible(backend.kind in REFRESHABLE)
        self.status.setText(catalogue(backend)[1] or KIND_HINTS.get(backend.kind, ""))
        self.status.setVisible(bool(self.status.text()))

    def _refresh(self):
        key = self.service.currentData()
        backend = self.backends.get(key) if key else None
        if not backend:
            return
        self.status.setText("")
        self.progress.start("读取模型…", [(5, "仍在等待服务响应…")])
        self.models_requested.emit(backend)

    def show_models(self, names: list[str]):
        self.progress.stop()
        current = self.model.currentText().strip()
        self.model.clear()
        self.model.addItem("默认", "")
        for name in names:
            self.model.addItem(name, name)
        if current:
            self.model.setCurrentText(current)
        self.status.setText(f"读取到 {len(names)} 个模型")
        self.status.show()

    def show_models_error(self, message: str):
        self.progress.stop()
        self.status.setText(message)
        self.status.show()

    def _manage(self):
        self.managing = True
        self.accept()
