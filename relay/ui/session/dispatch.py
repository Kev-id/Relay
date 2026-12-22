"""两条入口最终使用同一张授权卡。生成建议与启动成员是两次独立动作。"""

from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ...core.team.models import Approval, Assignment, Brief
from ...providers import Target
from .. import theme
from ..widgets.motion import ActionButton
from .review import Participant


def note(text):
    label = QLabel(text)
    label.setObjectName("Muted")
    label.setWordWrap(True)
    label.setTextFormat(Qt.TextFormat.PlainText)
    return label


class BriefDialog(QDialog):
    def __init__(self, backends, text, parent):
        super().__init__(parent)
        self.setWindowTitle(self.tr("Assign task"))
        self.resize(520, 350)
        box = QVBoxLayout(self)
        box.setContentsMargins(22, 20, 22, 18)
        box.setSpacing(12)
        title = QLabel(self.tr("Which CLI should handle this task?"))
        title.setObjectName("Title")
        box.addWidget(title)
        self.service = QComboBox()
        self.service.setAccessibleName(self.tr("CLI that runs the task"))
        self.service.setPlaceholderText(self.tr("Pick a local CLI"))
        for key, backend in backends.items():
            self.service.addItem(backend.label, key)
        self.service.setCurrentIndex(0 if len(backends) == 1 else -1)
        box.addWidget(self.service)
        self.prompt = QPlainTextEdit()
        self.prompt.setAccessibleName(self.tr("Task draft"))
        self.prompt.setPlaceholderText(
            self.tr(
                "Describe what it should do — for example review the login module "
                "and find why it might time out…"
            )
        )
        self.prompt.setPlainText(text)
        box.addWidget(self.prompt, 1)
        box.addWidget(
            note(
                self.tr(
                    "The lead agent adds context and acceptance criteria first. You can keep "
                    "discussing; the CLI is only called after you confirm the assignment card."
                )
            )
        )
        actions = QHBoxLayout()
        self.count = note("")
        actions.addWidget(self.count, 1)
        cancel = ActionButton(self.tr("Cancel"))
        cancel.clicked.connect(self.reject)
        actions.addWidget(cancel)
        self.send = ActionButton(self.tr("Let the lead agent refine it"))
        self.send.setObjectName("Primary")
        self.send.clicked.connect(self.accept)
        actions.addWidget(self.send)
        box.addLayout(actions)
        self.service.currentIndexChanged.connect(self.update_ready)
        self.prompt.textChanged.connect(self.update_ready)
        self.update_ready()
        self.prompt.setFocus()

    def update_ready(self):
        length = len(self.prompt.toPlainText().strip())
        self.count.setText(f"{length} / 7900")
        self.send.setEnabled(bool(self.service.currentData() and 0 < length <= 7900))

    def brief(self):
        return Brief(
            provider=self.service.currentData(), text=self.prompt.toPlainText().strip()
        )


class DispatchEditor(QWidget):
    def __init__(self, item, backends, edit=None):
        super().__init__()
        self.item = item
        edit = edit or Approval(spec=item.spec, author=item.author, reviewer=item.reviewer)
        self.reviewer = edit.reviewer
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(7)
        self.author = Participant(backends, edit.author)
        self.author.role.hide()
        self.author.service.setAccessibleName(self.tr("CLI"))
        self.author.model.setAccessibleName(self.tr("Model"))
        if edit.author.provider not in backends:
            with QSignalBlocker(self.author.service):
                self.author.service.setCurrentIndex(-1)
                self.author.service.setPlaceholderText(self.tr("Replace the unavailable CLI"))
        box.addWidget(note(self.tr("Executing CLI, model and reasoning effort")))
        box.addWidget(self.author)
        self.goal = QPlainTextEdit()
        self.goal.setAccessibleName(self.tr("Prompt for the member"))
        self.goal.setPlainText(edit.spec.goal)
        self.goal.setFixedHeight(82)
        self.goal.setTabChangesFocus(True)
        box.addWidget(note(self.tr("Prompt for the member")))
        box.addWidget(self.goal)
        row = QHBoxLayout()
        self.permission = QComboBox()
        self.permission.setAccessibleName(self.tr("Execution permission"))
        self.permission.addItem(self.tr("Read-only"), "read")
        self.permission.addItem(self.tr("Branch development"), "write")
        self.permission.setCurrentIndex(self.permission.findData(edit.spec.mode))
        row.addWidget(self.permission)
        self.acceptance = QLineEdit(edit.spec.acceptance)
        self.acceptance.setPlaceholderText(self.tr("Acceptance criteria"))
        self.acceptance.setAccessibleName(self.tr("Acceptance criteria"))
        row.addWidget(QLabel(self.tr("Acceptance")))
        row.addWidget(self.acceptance, 1)
        box.addLayout(row)
        self.paths = QLineEdit(", ".join(edit.spec.paths))
        self.paths.setPlaceholderText(
            self.tr("Relative paths allowed to commit, comma-separated")
        )
        self.paths.setAccessibleName(self.tr("File scope the branch may commit"))
        limits = QHBoxLayout()
        limits.addWidget(self.paths, 1)
        self.review_cli = QComboBox()
        self.review_cli.setAccessibleName(self.tr("Read-only reviewer CLI"))
        for name, backend in backends.items():
            self.review_cli.addItem(self.tr("Reviewer · {}").format(backend.label), name)
        self.review_cli.setCurrentIndex(self.review_cli.findData(self.reviewer.provider))
        self.review_cli.currentIndexChanged.connect(self._permission)
        limits.addWidget(self.review_cli)
        box.addLayout(limits)
        self.boundary = note("")
        box.addWidget(self.boundary)
        self.permission.currentIndexChanged.connect(self._permission)
        self._permission()

    def _permission(self):
        write = self.permission.currentData() == "write"
        self.paths.setVisible(write)
        self.review_cli.setVisible(write)
        current = self.review_cli.currentData()
        reviewer = (
            (current or self.tr("Unassigned"))
            + " "
            + (self.reviewer.model if current == self.reviewer.provider else "")
        )
        if write:
            self.boundary.setText(
                self.tr(
                    "Allowed to edit code and run tests in a separate work tree. The scope is "
                    "checked before commit; {} reviews it read-only, then it merges into the "
                    "integration branch."
                ).format(reviewer.strip())
            )
        else:
            self.boundary.setText(
                self.tr(
                    "Read-only calls; no files are modified. Uses the selected CLI's native "
                    "permissions and quota."
                )
            )

    def value(self):
        mode = self.permission.currentData()
        paths = [
            s.strip() for s in self.paths.text().replace("，", ",").split(",") if s.strip()
        ]
        if mode == "write" and not paths:
            raise ValueError("File scope is required")
        spec = Assignment(
            title=self.item.spec.title,
            goal=self.goal.toPlainText(),
            mode=mode,
            paths=paths if mode == "write" else [],
            acceptance=self.acceptance.text(),
        )
        reviewer = self.reviewer
        if mode == "write" and self.review_cli.currentData() != reviewer.provider:
            reviewer = Target(provider=self.review_cli.currentData())
        return Approval(spec=spec, author=self.author.target(), reviewer=reviewer)


class DispatchCard(QFrame):
    approve = Signal(object)
    cancel = Signal(int)
    refine = Signal(int)

    def __init__(self, items, backends, saved):
        super().__init__()
        self.setObjectName("Dispatch")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        self.numbers = [w.number for w in items]
        box = QVBoxLayout(self)
        box.setContentsMargins(16, 13, 16, 13)
        box.setSpacing(9)
        line = QHBoxLayout()
        title = QLabel(self.tr("Assignments to confirm"))
        title.setObjectName("CardTitle")
        line.addWidget(title)
        self.choices = QComboBox()
        self.choices.setAccessibleName(self.tr("Tasks to assign"))
        self.choices.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        line.addWidget(self.choices, 1)
        box.addLayout(line)
        self.editors = QStackedWidget()
        for item in items:
            self.choices.addItem(f"#{item.number}   {item.spec.title}")
            self.editors.addWidget(DispatchEditor(item, backends, saved.get(item.number)))
        self.choices.currentIndexChanged.connect(self.editors.setCurrentIndex)
        box.addWidget(self.editors)
        self.error = note("")
        self.error.setStyleSheet(f"color:{theme.RED}")
        self.error.hide()
        box.addWidget(self.error)
        buttons = QHBoxLayout()
        self.skip = ActionButton(self.tr("Cancel assignment"))
        self.skip.setObjectName("Tool")
        self.skip.clicked.connect(lambda: self.cancel.emit(self.number))
        buttons.addWidget(self.skip)
        self.discuss = ActionButton(self.tr("Discuss further"))
        self.discuss.setObjectName("Tool")
        self.discuss.clicked.connect(lambda: self.refine.emit(self.number))
        buttons.addWidget(self.discuss)
        buttons.addStretch()
        self.all = ActionButton(self.tr("Confirm all · {}").format(len(items)))
        self.all.setVisible(len(items) > 1)
        self.all.clicked.connect(lambda: self.submit(True))
        buttons.addWidget(self.all)
        self.start = ActionButton(self.tr("Confirm assignment"))
        self.start.setObjectName("Primary")
        self.start.clicked.connect(lambda: self.submit(False))
        buttons.addWidget(self.start)
        box.addLayout(buttons)

    @property
    def number(self):
        return self.numbers[self.choices.currentIndex()]

    def values(self):
        return {n: self.editors.widget(i).value() for i, n in enumerate(self.numbers)}

    def submit(self, batch):
        try:
            edits = (
                self.values() if batch else {self.number: self.editors.currentWidget().value()}
            )
        except ValueError:
            self.fail(
                self.tr("Check the CLI, model, prompt, acceptance criteria and file scope.")
            )
            return
        if batch:
            summary = []
            for number, edit in edits.items():
                target = edit.author
                access = self.tr("Read-only")
                if edit.spec.mode == "write":
                    access = self.tr("Write {} · review {}").format(
                        ", ".join(edit.spec.paths), edit.reviewer.provider
                    )
                summary.append(
                    self.tr(
                        "#{number} {title} · {provider} · {model} · {reasoning}\n{access}"
                    ).format(
                        number=number,
                        title=edit.spec.title,
                        provider=target.provider,
                        model=target.model or self.tr("Default model"),
                        reasoning=target.reasoning or self.tr("Default effort"),
                        access=access,
                    )
                )
            box = QMessageBox(self)
            box.setWindowTitle(self.tr("Confirm all assignments"))
            box.setTextFormat(Qt.TextFormat.PlainText)
            box.setText("\n\n".join(summary))
            box.setDetailedText(
                "\n\n".join(
                    self.tr("#{n} {goal}\nAcceptance criteria  {acceptance}").format(
                        n=n, goal=e.spec.goal, acceptance=e.spec.acceptance
                    )
                    for n, e in edits.items()
                )
            )
            box.setStandardButtons(
                QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel
            )
            box.setDefaultButton(QMessageBox.StandardButton.Cancel)
            if box.exec() != QMessageBox.StandardButton.Ok:
                return
        self.approve.emit(edits)

    def fail(self, text):
        self.setEnabled(True)
        self.error.setText(text)
        self.error.show()
