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
        self.setWindowTitle("任务指派")
        self.resize(520, 350)
        box = QVBoxLayout(self)
        box.setContentsMargins(22, 20, 22, 18)
        box.setSpacing(12)
        title = QLabel("把任务交给哪个 CLI？")
        title.setObjectName("Title")
        box.addWidget(title)
        self.service = QComboBox()
        self.service.setAccessibleName("执行任务的 CLI")
        self.service.setPlaceholderText("选择一个本机 CLI")
        for key, backend in backends.items():
            self.service.addItem(backend.label, key)
        self.service.setCurrentIndex(0 if len(backends) == 1 else -1)
        box.addWidget(self.service)
        self.prompt = QPlainTextEdit()
        self.prompt.setAccessibleName("任务初稿")
        self.prompt.setPlaceholderText(
            "写下你希望它做的事，例如检查登录模块，找出可能导致超时的原因…"
        )
        self.prompt.setPlainText(text)
        box.addWidget(self.prompt, 1)
        box.addWidget(
            note(
                "先由总控补充上下文和验收条件。你还可以继续讨论，确认指派卡后才会调用所选 CLI。"
            )
        )
        actions = QHBoxLayout()
        self.count = note("")
        actions.addWidget(self.count, 1)
        cancel = ActionButton("取消")
        cancel.clicked.connect(self.reject)
        actions.addWidget(cancel)
        self.send = ActionButton("交给总控完善")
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
        self.author.service.setAccessibleName("CLI")
        self.author.model.setAccessibleName("模型")
        if edit.author.provider not in backends:
            with QSignalBlocker(self.author.service):
                self.author.service.setCurrentIndex(-1)
                self.author.service.setPlaceholderText("请替换不可用的 CLI")
        box.addWidget(note("执行 CLI、模型与思考强度"))
        box.addWidget(self.author)
        self.goal = QPlainTextEdit()
        self.goal.setAccessibleName("交给成员的提示词")
        self.goal.setPlainText(edit.spec.goal)
        self.goal.setFixedHeight(82)
        self.goal.setTabChangesFocus(True)
        box.addWidget(note("交给成员的提示词"))
        box.addWidget(self.goal)
        row = QHBoxLayout()
        self.permission = QComboBox()
        self.permission.setAccessibleName("执行权限")
        self.permission.addItem("只读分析", "read")
        self.permission.addItem("分支开发", "write")
        self.permission.setCurrentIndex(self.permission.findData(edit.spec.mode))
        row.addWidget(self.permission)
        self.acceptance = QLineEdit(edit.spec.acceptance)
        self.acceptance.setPlaceholderText("验收条件")
        self.acceptance.setAccessibleName("验收条件")
        row.addWidget(QLabel("验收"))
        row.addWidget(self.acceptance, 1)
        box.addLayout(row)
        self.paths = QLineEdit("，".join(edit.spec.paths))
        self.paths.setPlaceholderText("允许提交的相对路径，多个用逗号分隔")
        self.paths.setAccessibleName("分支允许提交的文件范围")
        limits = QHBoxLayout()
        limits.addWidget(self.paths, 1)
        self.review_cli = QComboBox()
        self.review_cli.setAccessibleName("只读评审 CLI")
        for name, backend in backends.items():
            self.review_cli.addItem("评审 · " + backend.label, name)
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
            (current or "未指定")
            + " "
            + (self.reviewer.model if current == self.reviewer.provider else "")
        )
        self.boundary.setText(
            f"授权在独立工作树改代码、运行测试。提交前检查范围，由 {reviewer.strip()} 只读复核，通过后合入集成分支。"
            if write
            else "只读调用，不修改文件。使用所选 CLI 的原生权限与额度。"
        )

    def value(self):
        mode = self.permission.currentData()
        paths = [
            s.strip() for s in self.paths.text().replace("，", ",").split(",") if s.strip()
        ]
        if mode == "write" and not paths:
            raise ValueError("请填写文件范围")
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
        title = QLabel("待确认指派")
        title.setObjectName("CardTitle")
        line.addWidget(title)
        self.choices = QComboBox()
        self.choices.setAccessibleName("待指派任务")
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
        self.skip = ActionButton("取消指派")
        self.skip.setObjectName("Tool")
        self.skip.clicked.connect(lambda: self.cancel.emit(self.number))
        buttons.addWidget(self.skip)
        self.discuss = ActionButton("继续讨论")
        self.discuss.setObjectName("Tool")
        self.discuss.clicked.connect(lambda: self.refine.emit(self.number))
        buttons.addWidget(self.discuss)
        buttons.addStretch()
        self.all = ActionButton(f"确认全部 · {len(items)}")
        self.all.setVisible(len(items) > 1)
        self.all.clicked.connect(lambda: self.submit(True))
        buttons.addWidget(self.all)
        self.start = ActionButton("确认指派")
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
            self.fail("请核对 CLI、模型、提示词、验收条件与文件范围。")
            return
        if batch:
            summary = []
            for number, edit in edits.items():
                target = edit.author
                access = "只读"
                if edit.spec.mode == "write":
                    access = (
                        f"写入 {', '.join(edit.spec.paths)} · 评审 {edit.reviewer.provider}"
                    )
                summary.append(
                    f"#{number} {edit.spec.title} · {target.provider} · "
                    f"{target.model or '默认模型'} · {target.reasoning or '默认深度'}\n{access}"
                )
            box = QMessageBox(self)
            box.setWindowTitle("确认全部指派")
            box.setTextFormat(Qt.TextFormat.PlainText)
            box.setText("\n\n".join(summary))
            box.setDetailedText(
                "\n\n".join(
                    f"#{n} {e.spec.goal}\n验收条件  {e.spec.acceptance}"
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
