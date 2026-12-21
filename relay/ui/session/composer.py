"""新会话和历史会话共用同一个输入框。输入的所有权始终属于当前会话。"""

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtGui import QKeyEvent, QPainter, QTextCursor
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QSizePolicy,
    QVBoxLayout,
)

from ...core.team.models import PHASES
from .. import theme
from ..widgets.common import ProgressRow
from ..widgets.motion import ActionButton
from .attachments import Attachments
from .queue_bar import QueueBar


class ComposerInput(QPlainTextEdit):
    submitted = Signal()
    commands = Signal()
    dropped = Signal(list)

    def __init__(self):
        super().__init__()
        self.setObjectName("Message")
        self.setFixedHeight(62)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.document().documentLayout().documentSizeChanged.connect(self._fit)
        self.history: list[str] = []
        self.history_index = 0
        self._recalled = False
        self.textChanged.connect(self._history_edit)

    def set_history(self, entries: list[str]):
        self.history = entries
        self.history_index = len(entries)

    def canInsertFromMimeData(self, source):
        if source.hasUrls():
            return all(url.isLocalFile() for url in source.urls())
        return super().canInsertFromMimeData(source)

    def insertFromMimeData(self, source):
        if source.hasUrls() and self.canInsertFromMimeData(source):
            self.dropped.emit([url.toLocalFile() for url in source.urls()])
        else:
            super().insertFromMimeData(source)

    def keyPressEvent(self, event: QKeyEvent):
        if self._history_key(event):
            return
        if event.text() == "/" and not self.toPlainText():
            self.commands.emit()
            event.accept()
            return
        if (
            event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
            and not event.modifiers() & Qt.KeyboardModifier.ShiftModifier
        ):
            self.submitted.emit()
            event.accept()
            return
        super().keyPressEvent(event)

    def _history_key(self, event: QKeyEvent) -> bool:
        """输入框为空时按 ↑ 调出上一条历史，↓ 向新方向回退。"""
        key = event.key()
        if key == Qt.Key.Key_Up and self.history:
            if not self._recalled and self.toPlainText():
                return False
            if self.history_index <= 0:
                return True
            self.history_index -= 1
            self.setPlainText(self.history[self.history_index])
            self._recalled = True
            self.moveCursor(QTextCursor.MoveOperation.End)
            return True
        if key == Qt.Key.Key_Down and self._recalled:
            self.history_index += 1
            if self.history_index >= len(self.history):
                self.history_index = len(self.history)
                self.setPlainText("")
                self._recalled = False
            else:
                self.setPlainText(self.history[self.history_index])
                self.moveCursor(QTextCursor.MoveOperation.End)
            return True
        return False

    def _history_edit(self):
        """手动改动文字后放弃历史回退状态，避免 ↓ 覆盖编辑内容。"""
        if not self._recalled:
            return
        if 0 <= self.history_index < len(self.history):
            if self.toPlainText() == self.history[self.history_index]:
                return
        self._recalled = False
        self.history_index = len(self.history)

    def _fit(self):
        # QPlainTextDocumentLayout 的高度是可视行数，不是像素。
        lines = self.document().size().height()
        self.setFixedHeight(
            int(max(62, min(158, lines * self.fontMetrics().lineSpacing() + 22)))
        )


class ChoiceButton(ActionButton):
    def paintEvent(self, event):
        super().paintEvent(event)
        if self.isEnabled() and self.text():
            painter = QPainter(self)
            theme.icon("chevron-down", theme.MUTED, 12).paint(
                painter, self.width() - 18, (self.height() - 12) // 2, 12, 12
            )
            painter.end()


def tool(text, name, tip, *, choice=False):
    button = ChoiceButton(text) if choice else ActionButton(text)
    if choice:
        button.setProperty("choice", True)
    button.setObjectName("Tool")
    button.setToolTip(tip)
    button.setAccessibleName(tip)
    theme.set_icon(button, name, theme.TEXT2, 16)
    return button


class ComposerBar(QFrame):
    send = Signal(str)
    plan_requested = Signal()
    attach_requested = Signal()
    model_requested = Signal()
    depth_requested = Signal()
    template_requested = Signal()
    cancel = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Composer")
        self.setAcceptDrops(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.mode = "idle"
        self.input = ComposerInput()
        self.input.installEventFilter(self)
        self.input.submitted.connect(self.submit)
        self.queue = QueueBar()
        self.attachments = Attachments()
        self.attachments.manage.connect(self.attach_requested)
        self.progress = ProgressRow()
        self.progress.setObjectName("Generation")
        self.progress.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.progress.layout().setContentsMargins(10, 4, 4, 4)
        self.progress.cancel_button.setText("停止")
        theme.set_icon(self.progress.cancel_button, "square", theme.ACCENT_DARK, 13)
        self.progress.label.setTextFormat(Qt.TextFormat.PlainText)
        self.progress.cancel.connect(self.cancel)
        self.project = tool("绑定工作区", "folder-open", "选择工作区")
        self.model = tool("模型", "cpu", "选择总控模型", choice=True)
        self.depth = tool("默认", "brain", "思考深度", choice=True)
        self.depth.clicked.connect(self.depth_requested)
        self.depth_supported = False
        self.attach = tool("", "paperclip", "选择优先查阅的项目文件，向 Agent 传递相对路径")
        self.attach.clicked.connect(self.attach_requested)
        self.model.clicked.connect(self.model_requested)
        self.template = tool("模板", "layout-template", "套用工作流模板")
        self.template.clicked.connect(self.template_requested)
        self.assign = tool("任务指派", "git-branch", "选择一个 CLI，先请总控完善提示词")
        self.assign.setObjectName("Plan")
        self.dismiss_brief = tool("", "x", "结束当前指派讨论")
        self.assign.hide()
        self.dismiss_brief.hide()
        self.team_progress = QLabel()
        self.team_progress.setObjectName("Muted")
        self.team_progress.setTextFormat(Qt.TextFormat.PlainText)
        self.team_progress.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        self.team_progress.hide()
        self.prompts = tool("提示词库", "save", "保存、搜索与插入常用提示词")
        self.prompts.clicked.connect(self._open_prompts)
        self.plan = tool("生成方案", "workflow", "用输入与对话生成可编辑的工作流")
        self.plan.setObjectName("Plan")
        self.plan.clicked.connect(self.plan_requested)
        self.send_button = ActionButton()
        self.send_button.setObjectName("Send")
        self.send_button.setFixedSize(34, 34)
        self.send_button.setAccessibleName("发送")
        self.send_button.setToolTip("Enter 发送，Shift+Enter 换行")
        theme.set_icon(self.send_button, "arrow-up", "#ffffff", 18)
        self.send_button.clicked.connect(self.submit)
        self.bottom = QHBoxLayout()
        self.bottom.setSpacing(3)
        for button in (
            self.project,
            self.model,
            self.depth,
            self.attach,
            self.template,
            self.prompts,
        ):
            self.bottom.addWidget(button)
        self.bottom.addStretch(1)
        self.bottom.addWidget(self.assign)
        self.bottom.addWidget(self.plan)
        self.bottom.addSpacing(5)
        self.bottom.addWidget(self.send_button)
        box = QVBoxLayout(self)
        box.setContentsMargins(13, 14, 13, 11)
        box.setSpacing(8)
        status_row = QHBoxLayout()
        status_row.addWidget(self.team_progress, 1)
        status_row.addWidget(self.dismiss_brief)
        box.addLayout(status_row)
        box.addWidget(self.progress)
        box.addWidget(self.queue)
        box.addWidget(self.attachments)
        box.addWidget(self.input)
        box.addLayout(self.bottom)
        self.model_label = "模型"
        self.model_short = ""
        self.project_label = "绑定工作区"
        self.has_plan = False
        self.draft_hint = "描述任务，或输入 / 查看快捷命令…"
        self.set_mode("idle")

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls() and self.input.canInsertFromMimeData(event.mimeData()):
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()

    def dropEvent(self, event):
        if event.mimeData().hasUrls() and self.input.canInsertFromMimeData(event.mimeData()):
            self.input.insertFromMimeData(event.mimeData())
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()

    def eventFilter(self, watched, event):
        if watched is self.input and event.type() in (
            QEvent.Type.FocusIn,
            QEvent.Type.FocusOut,
        ):
            self.setProperty("focused", event.type() == QEvent.Type.FocusIn)
            theme.repolish(self)
        return super().eventFilter(watched, event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._labels()

    def _labels(self):
        narrow = self.isVisible() and self.width() < 690
        tiny = narrow and self.width() < 525
        self.assign.setText("" if tiny else "任务指派")
        self.template.setText("" if narrow else "模板")
        self.prompts.setText("" if narrow else "提示词库")
        width = self.width() if self.isVisible() else 780
        model_width = (
            max(88, min(210, width - 636)) if not narrow else max(75, min(154, width - 519))
        )
        model = self.model_label
        if self.model_short and self.model.fontMetrics().horizontalAdvance(model) > model_width:
            model = self.model_short
        for button, label, limit in (
            (self.project, self.project_label, 68 if narrow else 112),
            (self.model, model, model_width),
        ):
            button.setText(
                ""
                if tiny
                else button.fontMetrics().elidedText(label, Qt.TextElideMode.ElideMiddle, limit)
            )
        self.plan.setText("" if tiny else ("重新规划" if self.has_plan else "生成方案"))

    def set_project(self, name: str, path: str):
        self.project_label = name or "绑定工作区"
        self.project.setToolTip(
            (path + "\n" if path else "") + "绑定后，Agent 可在该目录自主查阅项目文件"
        )
        self._labels()

    def _open_prompts(self):
        from .prompts import PromptLibrary

        dialog = PromptLibrary(self.input.toPlainText(), self.window())
        dialog.chosen.connect(self._insert_prompt)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        dialog.show()

    def _insert_prompt(self, text: str):
        edit = self.input
        edit.setFocus()
        edit.moveCursor(QTextCursor.MoveOperation.End)
        if edit.toPlainText().strip():
            text = " " + text
        edit.insertPlainText(text)
        edit.moveCursor(QTextCursor.MoveOperation.End)

    def set_mode(self, mode: str):
        self.mode = mode
        for widget in (self.plan, self.attach, self.template):
            widget.setVisible(mode == "draft")
        self.model.setVisible(mode != "idle")
        self.prompts.setVisible(mode != "idle")
        self.depth.setVisible(mode == "draft" and self.depth_supported)
        self.input.setPlaceholderText(
            {
                "idle": "当前会话只支持查看",
                "draft": "描述任务，或输入 / 查看快捷命令…",
                "running": "补充要求，或询问当前进度…",
                "done": "继续追问，或提出新的修改要求…",
            }[mode]
        )
        self._enable()

    def set_team(self, free, team):
        self.assign.setVisible(free)
        self.template.setVisible(not free and self.mode == "draft")
        self.plan.setVisible(not free and self.mode == "draft")
        brief = team.brief if team else None
        working = []
        if team:
            working = [
                f"#{w.number} {w.author.provider} · {PHASES[w.phase]}"
                for w in team.work
                if w.active
            ]
        if brief:
            working.insert(0, f"正在和总控完善交给 {brief.provider} 的任务")
        self.dismiss_brief.setVisible(bool(brief))
        self.team_progress.setVisible(bool(working))
        self.team_progress.setText("     ".join(working))
        self.team_progress.setToolTip("\n".join(working))
        if free:
            self.draft_hint = "直接和总控聊，或说「让另一个 CLI 帮我检查…」"
            if not self.busy():
                self.input.setPlaceholderText(self.draft_hint)
        self._labels()

    def set_plan(self, has_plan: bool):
        self.has_plan = has_plan
        self._labels()

    def describe_goal(self, flow):
        examples = {
            "联合评审": "输入想比较的问题或备选方案",
            "数模竞赛": "附上题目和数据，说明建模目标",
            "调研与写作": "说明主题、读者和交付格式",
            "开发与评审": "描述功能和验收条件",
            "直接处理": "写明要改的文件与预期结果",
            "深度评审": "描述需要审查的方案与约束",
        }
        self.draft_hint = (
            (examples.get(flow.name, "描述本次任务") + "，然后点「开始运行」")
            if flow
            else "描述任务，或输入 / 查看快捷命令…"
        )

    def set_model(self, text: str, short=""):
        self.model_short = short
        self.model_label = text or "选择模型"
        self.model.setToolTip(self.model_label)
        self._labels()

    def set_depth(self, label, supported):
        self.depth_supported = supported
        self.depth.setText(label)
        self.depth.setToolTip("思考深度 · " + label)
        self.depth.setVisible(self.mode == "draft" and supported)

    def set_files(self, files):
        self.attachments.show_files(files if self.mode == "draft" else ())
        self.attach.setText(str(len(files)) if files else "")
        self.attach.setToolTip("\n".join(files) or "添加文件，发送时将提供给所选模型")

    def set_busy(self, busy: bool, text: str = "", *, started=0.0):
        if busy:
            if self.busy() and started == self.progress.started:
                self.progress.stage(text)
            else:
                self.progress.start(text or "处理中", started=started)
        else:
            self.progress.stop()
        if self.mode == "draft":
            self.input.setPlaceholderText(
                "继续输入，回车加入队列…" if busy else self.draft_hint
            )
        self.send_button.setToolTip(
            "加入队列 · Enter" if busy else "Enter 发送，Shift+Enter 换行"
        )
        self.send_button.setAccessibleName("加入队列" if busy else "发送")
        self._enable()

    def _enable(self):
        active = self.mode != "idle"
        for widget in (self.input, self.send_button, self.plan, self.attach, self.template):
            widget.setEnabled(active)
        self.model.setEnabled(self.mode == "draft")

    def busy(self) -> bool:
        return self.progress.timer.isActive()

    def focus(self):
        self.input.setFocus()

    def set_text(self, text: str):
        self.input.setPlainText(text)

    def submit(self):
        text = self.input.toPlainText().strip()
        if text and self.mode != "idle":
            self.send.emit(text)
