"""运行偏好设置对话框。"""

from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
)

from ... import config
from ...core.sessions.models import MAX_WAKES
from ...providers import Backend
from .. import theme
from ..labels import SUPERVISION_LABELS, unavailable


class SettingsDialog(QDialog):
    """运行偏好。只影响之后新建的任务，不改变已保存的运行。"""

    def __init__(self, state: dict, backends: dict[str, Backend], parent=None):
        super().__init__(parent)
        self.setWindowTitle(self.tr("Settings"))
        self.resize(500, 420)
        title = QLabel(self.tr("Run preferences"))
        title.setObjectName("Title")
        self.reduce_motion = QCheckBox(self.tr("Reduce motion and stop the home carousel"))
        self.reduce_motion.setChecked(bool(state.get("reduce_motion")))
        self.checkpoint = QCheckBox(self.tr("Create a Git checkpoint before each run"))
        self.checkpoint.setChecked(bool(state.get("checkpoint")))
        hint = QLabel(
            self.tr(
                "Only applies when the project is a Git repo with existing commits; it only "
                "overwrites tracked files and never commits, moves HEAD or touches the "
                "staging area.\nCheckpoints exclude untracked new files. Sensitive or "
                "oversized files may be impossible to undo."
            )
        )
        hint.setWordWrap(True)
        hint.setStyleSheet(f"color: {theme.MUTED}; font-size: {theme.TINY}px;")
        self.controller = QComboBox()
        self.controller.setToolTip(
            self.tr(
                "The lead agent plans the workflow, supervises nodes and answers your interjections"
            )
        )
        for key, backend in backends.items():
            if key != "offline" and not unavailable(backend):
                self.controller.addItem(f"{backend.label} · {key}", key)
        index = self.controller.findData(str(state.get("controller", "")))
        if index < 0 and state.get("controller"):
            self.controller.addItem(
                f"{state['controller']} · " + self.tr("currently unavailable"),
                state["controller"],
            )
            index = self.controller.count() - 1
        if index >= 0:
            self.controller.setCurrentIndex(index)
        controller_row = QHBoxLayout()
        controller_row.setSpacing(8)
        controller_row.addWidget(QLabel(self.tr("Default lead agent")))
        controller_row.addWidget(self.controller, 1)
        self.supervision = QComboBox()
        for key, label in SUPERVISION_LABELS.items():
            self.supervision.addItem(QCoreApplication.translate("labels", label), key)
        self.supervision.setCurrentIndex(
            max(0, self.supervision.findData(state.get("supervision", "milestone")))
        )
        self.limit = QSpinBox()
        self.limit.setRange(1, MAX_WAKES)
        self.limit.setSuffix(" ×")
        limit = state.get("wake_limit")
        self.limit.setValue(limit if isinstance(limit, int) else MAX_WAKES)
        controls = QFormLayout()
        controls.addRow(self.tr("Wake the lead agent"), self.supervision)
        controls.addRow(self.tr("Most wake-ups per task"), self.limit)
        appearance = QLabel(self.tr("Appearance"))
        appearance.setObjectName("SectionTitle")
        self.font_scale = QComboBox()
        self.font_scale.setToolTip(self.tr("Scale the interface and body text everywhere"))
        for label, value in (
            (self.tr("Compact"), 0.9),
            (self.tr("Standard"), 1.0),
            (self.tr("Comfortable"), 1.1),
        ):
            self.font_scale.addItem(label, value)
        self.line_height = QComboBox()
        self.line_height.setToolTip(self.tr("Line spacing of model replies"))
        for label, value in (
            (self.tr("Compact"), 125),
            (self.tr("Standard"), 145),
            (self.tr("Relaxed"), 165),
        ):
            self.line_height.addItem(label, value)
        prefs = config.load_prefs()
        scale = float(prefs.get("font_scale", 1.0))
        index = self.font_scale.findData(scale)
        self.font_scale.setCurrentIndex(index if index >= 0 else 1)
        index = self.line_height.findData(int(prefs.get("line_height", 145)))
        self.line_height.setCurrentIndex(index if index >= 0 else 1)
        appearance_form = QFormLayout()
        appearance_form.addRow(self.tr("Interface font size"), self.font_scale)
        appearance_form.addRow(self.tr("Body line spacing"), self.line_height)
        language = QLabel(self.tr("Language"))
        language.setObjectName("SectionTitle")
        self.language = QComboBox()
        self.language.setToolTip(self.tr("Switch the interface language. Applies instantly."))
        self.language.setAccessibleName(self.tr("Interface language"))
        for label, code in (
            ("跟随系统 / System", "system"),
            ("简体中文", "zh"),
            ("English", "en"),
        ):
            self.language.addItem(label, code)
        index = self.language.findData(str(config.load_prefs().get("language", "system")))
        self.language.setCurrentIndex(index if index >= 0 else 0)
        language_form = QFormLayout()
        language_form.addRow(self.language)
        explanation = QLabel(
            self.tr(
                "Applies to new sessions. “Key milestones” runs ready steps first and "
                "reports when your input is needed, when everything finishes, or when you "
                "message. The cap counts lead-agent calls only; node calls are separate."
            )
        )
        explanation.setObjectName("Muted")
        explanation.setWordWrap(True)
        data = QLabel(self.tr("Data directory: {}").format(config.data_dir()))
        data.setWordWrap(True)
        data.setStyleSheet(f"color: {theme.DIM}; font-size: {theme.TINY}px;")
        cancel = QPushButton(self.tr("Cancel"))
        theme.set_icon(cancel, "x", theme.MUTED, 15)
        cancel.clicked.connect(self.reject)
        save = QPushButton(self.tr("Save"))
        save.setObjectName("Primary")
        theme.set_icon(save, "save", "#ffffff", 15)
        save.clicked.connect(self.accept)
        foot = QHBoxLayout()
        foot.addStretch(1)
        foot.addWidget(cancel)
        foot.addWidget(save)
        box = QVBoxLayout(self)
        box.setContentsMargins(18, 16, 18, 14)
        box.setSpacing(10)
        box.addWidget(title)
        box.addLayout(controller_row)
        box.addLayout(controls)
        box.addWidget(explanation)
        box.addSpacing(6)
        box.addWidget(language)
        box.addLayout(language_form)
        box.addSpacing(6)
        box.addWidget(appearance)
        box.addLayout(appearance_form)
        box.addSpacing(8)
        box.addWidget(self.reduce_motion)
        box.addWidget(self.checkpoint)
        box.addWidget(hint)
        box.addStretch(1)
        box.addWidget(data)
        box.addLayout(foot)

    def values(self) -> dict:
        return {
            "reduce_motion": self.reduce_motion.isChecked(),
            "checkpoint": self.checkpoint.isChecked(),
            "controller": self.controller.currentData() or "",
            "supervision": self.supervision.currentData(),
            "wake_limit": self.limit.value(),
        }

    def prefs(self) -> dict:
        return {
            "font_scale": self.font_scale.currentData(),
            "line_height": self.line_height.currentData(),
            "language": self.language.currentData(),
        }
