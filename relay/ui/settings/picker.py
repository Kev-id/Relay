"""模型选择：服务、具体模型与思考深度。

模型来自本机目录、服务列表和标注来源的候选项，也可手工输入。
未安装/未配置的服务也会列出，并说明缺什么，而不是从列表里消失。
"""

from PySide6.QtCore import QT_TRANSLATE_NOOP, QCoreApplication, Signal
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
from ...providers import Backend, Target
from .. import theme
from ..labels import catalog_source, unavailable
from ..widgets.common import ProgressRow

REASONING = [
    (QT_TRANSLATE_NOOP("labels", "Default"), ""),
    (QT_TRANSLATE_NOOP("labels", "Low"), "low"),
    (QT_TRANSLATE_NOOP("labels", "Medium"), "medium"),
    (QT_TRANSLATE_NOOP("labels", "High"), "high"),
]

KIND_HINTS = {
    "codex": QT_TRANSLATE_NOOP(
        "labels", "Type a model ID or leave empty for the default; supports reasoning effort."
    ),
    "claude": QT_TRANSLATE_NOOP(
        "labels", "Leave empty to follow the CLI default; optional reasoning effort."
    ),
    "gemini": QT_TRANSLATE_NOOP(
        "labels",
        "Type a model ID or leave empty for the default; reasoning effort is not sent.",
    ),
    "agy": QT_TRANSLATE_NOOP(
        "labels", "Leave empty to follow the CLI default; optional reasoning effort."
    ),
    "opencode": QT_TRANSLATE_NOOP(
        "labels", "Connect a service in OpenCode and refresh, or type provider/model."
    ),
}


class ModelPicker(QDialog):
    models_requested = Signal(object)
    manage_requested = Signal()
    cancel_requested = Signal()

    def __init__(self, backends: dict[str, Backend], target: Target | None = None, parent=None):
        super().__init__(parent)
        self.backends = backends
        self.managing = False
        self.setWindowTitle(self.tr("Model"))
        self.setMinimumWidth(480)
        self.service = QComboBox()
        self.service.setToolTip(self.tr("Choose which service runs the work"))
        for key, backend in backends.items():
            reason = unavailable(backend)
            label = backend.label + (self.tr(" · Not configured") if reason else "")
            self.service.addItem(label, key)
        self.service.currentIndexChanged.connect(self._fill_models)
        self.model = QComboBox()
        self.model.setEditable(True)
        self.model.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.model.setToolTip(
            self.tr("Leave empty for the service default, or type a model ID")
        )
        self.model.lineEdit().setPlaceholderText(
            self.tr("Empty = default model, or type a model ID")
        )
        self.refresh = QPushButton(self.tr("Fetch"))
        self.refresh.setObjectName("Ghost")
        self.refresh.setToolTip(self.tr("Read the available models from the service"))
        theme.set_icon(self.refresh, "refresh-cw", theme.TEXT2, 15)
        self.refresh.clicked.connect(self._refresh)
        model_row = QHBoxLayout()
        model_row.setSpacing(6)
        model_row.addWidget(self.model, 1)
        model_row.addWidget(self.refresh)
        self.reasoning = QComboBox()
        for label, value in REASONING:
            self.reasoning.addItem(QCoreApplication.translate("labels", label), value)
        self.reasoning.setToolTip(self.tr("Higher thinks longer and responds slower"))
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setStyleSheet(f"color: {theme.MUTED}; font-size: {theme.TINY}px;")
        self.progress = ProgressRow()
        self.progress.cancel.connect(self.cancel_requested.emit)

        form = QFormLayout()
        form.setSpacing(10)
        form.addRow(self.tr("Service"), self.service)
        form.addRow(self.tr("Model"), model_row)
        form.addRow(self.tr("Reasoning"), self.reasoning)
        form.addRow("", self.status)
        form.addRow("", self.progress)

        manage = QPushButton(self.tr("Manage services"))
        manage.setObjectName("Ghost")
        manage.setToolTip(self.tr("Configure local CLIs and default models"))
        theme.set_icon(manage, "settings", theme.TEXT2, 15)
        manage.clicked.connect(self._manage)
        cancel = QPushButton(self.tr("Cancel"))
        cancel.clicked.connect(self.reject)
        self.apply_button = apply = QPushButton(self.tr("Apply"))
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
            model="" if model == self.tr("Default") else model,
            reasoning=self.reasoning.currentData() or "",
        )

    def accept(self):
        if not self.managing:
            try:
                if not self.apply_button.isEnabled() or not self.target():
                    return
            except ValueError:
                self.status.setText(
                    self.tr("The model ID looks wrong; check spaces and special characters.")
                )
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
        self.model.addItem(self.tr("Default"), "")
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
                self.tr(
                    "This service is currently unavailable: {}. Configure it under "
                    "“Manage services” or pick another one."
                ).format(reason)
            )
            self.status.show()
            self.refresh.hide()
            return
        self.refresh.setVisible(backend.kind in REFRESHABLE)
        hint = QCoreApplication.translate("labels", KIND_HINTS.get(backend.kind, ""))
        self.status.setText(catalog_source(catalogue(backend)[1]) or hint)
        self.status.setVisible(bool(self.status.text()))

    def _refresh(self):
        key = self.service.currentData()
        backend = self.backends.get(key) if key else None
        if not backend:
            return
        self.status.setText("")
        self.progress.start(
            self.tr("Reading models…"), [(5, self.tr("Still waiting for the service…"))]
        )
        self.models_requested.emit(backend)

    def show_models(self, names: list[str]):
        self.progress.stop()
        current = self.model.currentText().strip()
        self.model.clear()
        self.model.addItem(self.tr("Default"), "")
        for name in names:
            self.model.addItem(name, name)
        if current:
            self.model.setCurrentText(current)
        self.status.setText(self.tr("Loaded {} models").format(len(names)))
        self.status.show()

    def show_models_error(self, message: str):
        self.progress.stop()
        self.status.setText(message)
        self.status.show()

    def _manage(self):
        self.managing = True
        self.accept()
