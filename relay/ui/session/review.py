"""从已配置的模型中挑选 2 至 4 位成员。生成的计划仍可在普通编辑器中修改。"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QVBoxLayout,
    QWidget,
)

from ...core.review import review_flow
from ...core.sessions.models import MAX_NODES
from ...providers import Backend, Target
from .. import theme
from ..settings.model_choice import ModelChoice
from ..settings.role import DepthChoice, RoleChoice
from ..widgets.motion import ActionButton
from .presets import save_template


class Participant(QWidget):
    def __init__(self, backends: dict[str, Backend], target: Target):
        super().__init__()
        self.backends = backends
        self.service = QComboBox()
        self.model = ModelChoice()
        for key, backend in backends.items():
            self.service.addItem(backend.label, key)
        self.service.setCurrentIndex(max(0, self.service.findData(target.provider)))
        self.model.configure(backends.get(self.service.currentData()), target.model)
        self.depth = DepthChoice()
        self.depth.configure(backends.get(target.provider), target.reasoning)
        self.role = RoleChoice()
        self.role.set_value(target.instruction)
        self.service.currentIndexChanged.connect(
            lambda: self.model.configure(self.backends.get(self.service.currentData()))
        )
        self.service.currentIndexChanged.connect(
            lambda: self.depth.configure(self.backends.get(self.service.currentData()))
        )
        box = QHBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.addWidget(self.service, 2)
        box.addWidget(self.model, 3)
        box.addWidget(self.depth, 1)
        box.addWidget(self.role, 2)

    def target(self) -> Target:
        return Target(
            provider=self.service.currentData(),
            model=self.model.text().strip(),
            reasoning=self.depth.currentData(),
            instruction=self.role.value(),
        )


class ReviewDialog(QDialog):
    def __init__(self, backends: dict[str, Backend], chair: Target, parent=None):
        super().__init__(parent)
        self.setWindowTitle(self.tr("Collaborative review"))
        self.setMinimumWidth(770)
        self.chair = chair
        self.flow = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 20)
        layout.setSpacing(14)
        title = QLabel(self.tr("Let members answer independently"))
        title.setObjectName("Title")
        layout.addWidget(title)
        note = QLabel(
            self.tr(
                "Pick a service, model, reasoning effort and role for each member. You can also "
                "type a model ID or assign custom roles."
            )
        )
        note.setObjectName("Muted")
        layout.addWidget(note)
        self.count = QComboBox()
        for i in range(2, 5):
            self.count.addItem(self.tr("{} members").format(i), i)
        self.form = QFormLayout()
        self.form.setVerticalSpacing(10)
        self.form.addRow(self.tr("Participants"), self.count)
        self.members = []
        keys = [chair.provider, *(key for key in backends if key != chair.provider)]
        for i in range(4):
            target = chair if not i else Target(provider=keys[i % len(keys)])
            row = Participant(backends, target)
            self.form.addRow(self.tr("Plan {}").format(chr(65 + i)), row)
            self.members.append(row)
        layout.addLayout(self.form)
        self.cross = QCheckBox(self.tr("Cross-check　each member also reviews another plan"))
        self.cross.setChecked(True)
        layout.addWidget(self.cross)
        self.respond = QCheckBox(
            self.tr(
                "Respond to objections　the original author answers once on key "
                "counterexamples or evidence gaps"
            )
        )
        self.respond.setToolTip(
            self.tr(
                "For cross-checks with 2 or 3 members. Each original plan gets at most "
                "one extra call."
            )
        )
        layout.addWidget(self.respond)
        self.summary = QLabel()
        self.summary.setTextFormat(Qt.TextFormat.PlainText)
        self.summary.setWordWrap(True)
        self.summary.setStyleSheet(
            f"color:{theme.ACCENT_DARK};background:{theme.ACCENT_BG};padding:12px;border-radius:8px;"
        )
        layout.addWidget(self.summary)
        hint = QLabel(
            self.tr(
                "Read-only workflow. The selected services receive the task and attachments "
                "and may consult the project as needed."
            )
        )
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        remember = QHBoxLayout()
        self.remember = QCheckBox(self.tr("Save as a template"))
        self.name = QLineEdit()
        self.name.setMaxLength(64)
        self.name.setPlaceholderText(self.tr("Name this split, e.g.  product plan review"))
        self.name.hide()
        self.remember.toggled.connect(self.name.setVisible)
        remember.addWidget(self.remember)
        remember.addWidget(self.name, 1)
        layout.addLayout(remember)
        foot = QHBoxLayout()
        cancel = ActionButton(self.tr("Cancel"))
        cancel.clicked.connect(self.reject)
        confirm = ActionButton(self.tr("Generate review plan"))
        confirm.setObjectName("Primary")
        confirm.setDefault(True)
        confirm.clicked.connect(self.accept)
        foot.addStretch()
        foot.addWidget(cancel)
        foot.addWidget(confirm)
        layout.addLayout(foot)
        self.count.currentIndexChanged.connect(self.refresh)
        self.cross.toggled.connect(self.refresh)
        self.respond.toggled.connect(self.refresh)
        self.chair_name = backends[chair.provider].label
        self.refresh()

    def refresh(self):
        n = self.count.currentData()
        for i, row in enumerate(self.members):
            self.form.setRowVisible(row, i < n)
        middle = self.tr("  →  {} cross-checks").format(n) if self.cross.isChecked() else ""
        self.respond.setEnabled(self.cross.isChecked() and 3 * n + 1 <= MAX_NODES)
        if self.respond.isEnabled() and self.respond.isChecked():
            middle += self.tr("  →  0–{} responses").format(n)
        total = n * (2 if self.cross.isChecked() else 1) + 1
        self.summary.setText(
            self.tr("{} plans{}  →  {} summarizes").format(n, middle, self.chair_name)
            + "\n"
            + self.tr(
                "Base flow: {} node calls, plus optional responses, retries and the lead "
                "agent's report"
            ).format(total)
        )
        self.adjustSize()

    def accept(self):
        try:
            members = [row.target() for row in self.members[: self.count.currentData()]]
            self.flow = review_flow(
                members,
                self.chair,
                cross_check=self.cross.isChecked(),
                respond=self.respond.isEnabled() and self.respond.isChecked(),
            )
        except ValueError:
            self.summary.setText(
                self.tr(
                    "Invalid model ID. Check for spaces or special characters; leave empty "
                    "to use the service default."
                )
            )
            return
        if self.remember.isChecked():
            name = self.name.text().strip()
            if not name:
                self.summary.setText(self.tr("Enter a template name so you can reuse it"))
                self.name.setFocus()
                return
            self.flow.name = name
            if not save_template(self, self.flow):
                return
        super().accept()
