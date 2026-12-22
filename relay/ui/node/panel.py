"""节点摘要抽屉。摘要只给结论，完整内容进详情页。"""

from PySide6.QtCore import QCoreApplication, Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ...core.blueprint import Node
from ...core.recovery import omittable
from ...core.sessions.models import Run, Step
from .. import theme
from ..files import ChangeList
from ..widgets.common import Pill, divider, elapsed
from ..widgets.motion import ActionButton

BRIEF_LIMIT = 700


def brief(text: str, limit: int = BRIEF_LIMIT) -> str:
    body = " ".join(text.split())
    return body if len(body) <= limit else body[:limit].rstrip() + "…"


class NodePanel(QWidget):
    """右侧摘要：目标、状态、耗时、改了什么、要不要你拍板。"""

    action = Signal(str, str)
    open_change = Signal(object)
    detail_requested = Signal(str)
    edit_requested = Signal(str)
    retry_with_requested = Signal(str)
    close_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("NodePanel")
        self.setMinimumWidth(310)
        self.setMaximumWidth(380)
        self.run: Run | None = None
        self.node_id = ""
        self.key = None
        self.feedback_key = None
        self.notes = {}

        close = ActionButton()
        close.setObjectName("Ghost")
        close.setFixedSize(28, 28)
        close.setToolTip(self.tr("Close"))
        theme.set_icon(close, "x", theme.MUTED, 16)
        close.clicked.connect(self.close_requested)
        self.close_button = close
        top = QHBoxLayout()
        top.setContentsMargins(16, 12, 10, 0)
        top.addStretch(1)
        top.addWidget(close)

        self.title = QLabel()
        self.title.setStyleSheet(f"color: {theme.TEXT}; font-size: 21px; font-weight: 650;")
        self.title.setWordWrap(True)
        self.state = Pill("", theme.DIM)
        title_row = QHBoxLayout()
        title_row.setSpacing(8)
        title_row.addWidget(self.title, 1)
        title_row.addWidget(self.state, 0, Qt.AlignmentFlag.AlignTop)
        self.meta = QLabel()
        self.meta.setWordWrap(True)
        self.meta.setStyleSheet(f"color: {theme.MUTED}; font-size: {theme.TINY}px;")

        self.banner = QFrame()
        self.banner.setObjectName("Notice")
        self.banner.setStyleSheet(
            f"QFrame#Notice {{ background: {theme.ACCENT_BG}; border-radius: 9px; }}"
        )
        self.banner_text = QLabel()
        self.banner_text.setWordWrap(True)
        self.banner_text.setStyleSheet(
            f"color: {theme.ACCENT_DARK}; font-size: {theme.SMALL}px;"
        )
        banner_box = QVBoxLayout(self.banner)
        banner_box.setContentsMargins(10, 8, 10, 8)
        banner_box.addWidget(self.banner_text)
        self.banner.hide()

        self.summary = QLabel()
        for label in (self.title, self.meta, self.summary, self.banner_text):
            label.setTextFormat(Qt.TextFormat.PlainText)
        self.summary.setWordWrap(True)
        self.summary.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.summary.setStyleSheet(
            f"color: {theme.TEXT2}; font-size: {theme.SMALL + 1}px; line-height: 1.6;"
        )

        self.feedback = QPlainTextEdit()
        self.feedback.setPlaceholderText(
            self.tr("Add feedback, e.g. keep the API and change only the implementation…")
        )
        self.feedback.setFixedHeight(66)
        self.feedback.setFont(theme.font(theme.SMALL + 1))

        self.changes_title = QLabel(self.tr("Changes"))
        self.changes_title.setStyleSheet(f"color: {theme.MUTED}; font-size: {theme.TINY}px;")
        self.changes = ChangeList()
        self.changes.open_diff.connect(self.open_change)

        inner = QWidget()
        body = QVBoxLayout(inner)
        body.setContentsMargins(16, 10, 16, 8)
        body.setSpacing(9)
        body.addLayout(title_row)
        body.addWidget(self.meta)
        body.addWidget(divider())
        body.addWidget(self.banner)
        body.addWidget(self.summary)
        self.retry_with = ActionButton(self.tr("Retry with another model…"))
        self.retry_with.setToolTip(self.tr("Retry only this node and keep the other branches"))
        self.retry_with.clicked.connect(lambda: self.retry_with_requested.emit(self.node_id))
        body.addWidget(self.retry_with)
        self.omit = ActionButton(self.tr("Continue with the rest…"))
        self.omit.setToolTip(
            self.tr("Skip the failed read-only branch and keep existing results")
        )
        self.omit.clicked.connect(lambda: self.action.emit("omit", ""))
        body.addWidget(self.omit)
        body.addWidget(self.feedback)
        body.addWidget(self.changes_title)
        body.addWidget(self.changes)
        body.addStretch(1)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setWidget(inner)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        self.detail = ActionButton(self.tr("Details"))
        self.detail.setObjectName("Ghost")
        self.detail.setToolTip(self.tr("See the full output, log and request"))
        theme.set_icon(self.detail, "panel-right", theme.TEXT2, 15)
        self.detail.clicked.connect(lambda: self.detail_requested.emit(self.node_id))
        self.primary = ActionButton(self.tr("Confirm"))
        self.primary.setObjectName("Primary")
        self.primary.clicked.connect(self._primary)
        self.secondary = ActionButton(self.tr("Send back"))
        self.secondary.setToolTip(self.tr("Rerun the node with feedback"))
        theme.set_icon(self.secondary, "undo-2", theme.TEXT2, 15)
        self.secondary.clicked.connect(self._secondary)
        self.skip = ActionButton(self.tr("Skip"))
        self.skip.setObjectName("Ghost")
        theme.set_icon(self.skip, "skip-forward", theme.MUTED, 15)
        self.skip.clicked.connect(lambda: self.action.emit("skip", ""))
        self.remove = ActionButton(self.tr("Remove"))
        self.remove.setObjectName("Ghost")
        self.remove.setToolTip(self.tr("Remove a new node that has not run yet"))
        theme.set_icon(self.remove, "trash", theme.MUTED, 15)
        self.remove.clicked.connect(lambda: self.action.emit("remove", ""))
        self.edit = ActionButton(self.tr("Edit"))
        self.edit.setToolTip(self.tr("Edit this node"))
        theme.set_icon(self.edit, "pencil", theme.TEXT2, 15)
        self.edit.clicked.connect(lambda: self.edit_requested.emit(self.node_id))
        row = QHBoxLayout()
        row.setContentsMargins(16, 0, 16, 14)
        row.setSpacing(6)
        top.insertWidget(0, self.detail)
        row.addStretch(1)
        row.addWidget(self.remove)
        row.addWidget(self.skip)
        row.addWidget(self.secondary)
        row.addWidget(self.edit)
        row.addWidget(self.primary)

        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(6)
        box.addLayout(top)
        box.addWidget(self.scroll, 1)
        box.addLayout(row)
        self.retranslate()
        self.clear()
        from ... import i18n

        i18n.bind(self)

    def retranslate(self):
        self.close_button.setToolTip(self.tr("Close"))
        self.retry_with.setText(self.tr("Retry with another model…"))
        self.retry_with.setToolTip(self.tr("Retry only this node and keep the other branches"))
        self.omit.setText(self.tr("Continue with the rest…"))
        self.omit.setToolTip(
            self.tr("Skip the failed read-only branch and keep existing results")
        )
        self.detail.setText(self.tr("Details"))
        self.detail.setToolTip(self.tr("See the full output, log and request"))
        self.secondary.setText(self.tr("Send back"))
        self.secondary.setToolTip(self.tr("Rerun the node with feedback"))
        self.skip.setText(self.tr("Skip"))
        self.remove.setText(self.tr("Remove"))
        self.remove.setToolTip(self.tr("Remove a new node that has not run yet"))
        self.edit.setText(self.tr("Edit"))
        self.edit.setToolTip(self.tr("Edit this node"))
        self.changes_title.setText(self.tr("Changes"))
        self.changes.retranslate()
        if self.run is None:
            self.state.setText(self.tr("No selection"))
            return
        self.key = None
        self.set_run(self.run, self.node_id)

    # —— 状态 ——

    def _switch_note(self, key):
        if key == self.feedback_key:
            return
        if self.feedback_key and self.feedback.toPlainText():
            self.notes[self.feedback_key] = self.feedback.toPlainText()
            if len(self.notes) > 64:
                self.notes.pop(next(iter(self.notes)))
        self.feedback_key = key
        self.feedback.setPlainText(self.notes.pop(key, ""))

    def forget_session(self, owner):
        self.notes = {key: text for key, text in self.notes.items() if key[0] != owner}
        if self.feedback_key and self.feedback_key[0] == owner:
            self.feedback.clear()

    def clear(self):
        self._switch_note(None)
        self.run = None
        self.node_id = ""
        self.key = None
        self.title.setText("")
        self.state.setText(self.tr("No selection"))
        self.state.set_tone(theme.DIM)
        self.meta.setText("")
        self.summary.setText("")
        self.banner.hide()
        self.feedback.hide()
        self.changes.set_changes([])
        self.changes_title.setVisible(False)
        self.changes.setVisible(False)
        self._buttons(None, None)

    def set_run(self, run: Run | None, node_id: str = ""):
        if run is None:
            self.clear()
            return
        previous = (self.run.id, self.node_id) if self.run else None
        self.run = run
        node_id = node_id or self.node_id
        node = next(
            (
                item
                for item in (run.job.flow.nodes if run.job.flow else [])
                if item.id == node_id
            ),
            None,
        )
        if node is None:
            self.clear()
            return
        self.node_id = node_id
        step = run.steps.get(node_id)
        state = step.state if step else "idle"
        self._switch_note((run.id, node_id, state, step.started if step else None))
        if previous != (run.id, node_id) or not self.key or self.key[2] != state:
            self.scroll.verticalScrollBar().setValue(0)
        self.title.setText(node.name)
        if run.draft:
            self.state.setText(
                QCoreApplication.translate("labels", theme.STATE_LABELS["draft"])
            )
        else:
            self.state.setText(
                QCoreApplication.translate("labels", theme.STATE_LABELS.get(state, state))
            )
        self.state.set_tone(
            theme.GRAY if run.draft else theme.STATE_COLORS.get(state, theme.DIM)
        )
        self.meta.setText(self._meta(node, step))
        key = (
            run.id,
            node_id,
            state,
            run.draft,
            step.text if step else "",
            step.question if step else "",
            step.error if step else "",
            run.status,
            len(step.changes) if step else 0,
            step.activity if step else "",
            bool(run.spawned),
        )
        if key != self.key:
            self.key = key
            self.summary.setText(self._summary(node, step, run))
            self.changes.set_changes(step.changes if step else [])
            has_changes = bool(step and step.changes)
            self.changes_title.setVisible(has_changes)
            self.changes.setVisible(has_changes)
            self._banner(step, run)
            self._buttons(node, step)

    def _meta(self, node: Node, step: Step | None) -> str:
        service = node.target.model or node.target.provider
        mode = QCoreApplication.translate("labels", theme.MODE_LABELS[node.mode])
        parts = [service, mode]
        if step:
            parts.append(elapsed(step.started, step.finished))
            if step.tokens:
                parts.append(f"{step.tokens:,} tok")
        detail = [service, mode]
        if node.needs:
            detail.append(self.tr("Depends on ") + " ".join("#" + key for key in node.needs))
        if step:
            detail.append(self.tr("Attempt {}").format(step.attempt))
            if step.origin == "controller":
                detail.append(self.tr("Added by lead"))
        self.meta.setToolTip("  ·  ".join(detail))
        return "  ·  ".join(parts)

    def _summary(self, node: Node, step: Step | None, run: Run) -> str:
        if run.draft:
            return node.instruction
        if step is None:
            return ""
        if step.state == "running":
            return step.activity or self.tr("Working…")
        if step.state == "failed":
            return step.error or self.tr("Node failed")
        if step.state == "skipped":
            return step.reason or QCoreApplication.translate(
                "labels", theme.STATE_LABELS["skipped"]
            )
        if step.state == "closed":
            return step.reason or QCoreApplication.translate(
                "labels", theme.STATE_LABELS["closed"]
            )
        if step.state == "waiting":
            if step.question or step.reason == "原生执行确认":
                return node.instruction
            return brief(step.text or step.report.summary or node.instruction)
        report = step.report.summary if step.report else ""
        return brief(report or step.text) if (report or step.text) else self.tr("Done")

    def _banner(self, step: Step | None, run: Run):
        if run.draft or not step or step.state != "waiting":
            self.banner.hide()
            return
        self.banner.show()
        if run.status == "running":
            self.banner_text.setText(
                self.tr("Other steps are still running; you can act here once they finish.")
            )
        elif step.reason == "原生执行确认":
            self.banner_text.setText(
                self.tr(
                    "Allow {} to run this step in the project below?\n{}\n"
                    "It may modify files, use native tools or run commands; actual "
                    "permissions are decided by the CLI."
                ).format(step.source, run.job.project)
            )
        elif step.question:
            self.banner_text.setText(step.question)
        else:
            self.banner_text.setText(self.tr("Confirm to continue"))

    def _buttons(self, node: Node | None, step: Step | None):
        run = self.run
        draft = bool(run and run.draft)
        running = bool(run and run.status == "running")
        self.feedback.hide()
        self.secondary.hide()
        self.skip.hide()
        self.remove.hide()
        self.edit.hide()
        self.omit.setVisible(bool(run and node and omittable(run, node.id)))
        self.retry_with.setVisible(
            bool(
                run
                and run.status in {"failed", "cancelled"}
                and step
                and step.state in {"failed", "cancelled"}
            )
        )
        self.detail.setVisible(bool(node and not draft))
        self.primary.show()
        self.primary.setEnabled(False)
        if node is None or run is None:
            self.primary.setText(self.tr("No selection"))
            return
        if draft:
            self.primary.hide()
            self.edit.show()
            self.edit.setEnabled(True)
            return
        self.remove.setVisible(node.id in run.spawned and step is None and not running)
        if step and step.state == "waiting":
            self.skip.show()
            self.skip.setEnabled(not running)
            if step.reason == "原生执行确认":
                self.primary.setText(self.tr("Allow"))
                self.primary.setToolTip(self.tr("Allow direct execution in the workspace"))
                theme.set_icon(self.primary, "check", "#ffffff", 15)
                self.primary.setEnabled(not running)
            elif step.question:
                self.primary.setText(self.tr("Answer"))
                self.primary.setToolTip(self.tr("Submit the answer"))
                theme.set_icon(self.primary, "check", "#ffffff", 15)
                self.primary.setEnabled(not running)
                self.feedback.setPlaceholderText(self.tr("Answer"))
                self.feedback.show()
            else:
                self.primary.setText(self.tr("Confirm"))
                self.primary.setToolTip(self.tr("Approve and continue"))
                theme.set_icon(self.primary, "check", "#ffffff", 15)
                self.primary.setEnabled(not running)
                self.secondary.show()
                self.secondary.setEnabled(not running)
                self.feedback.setPlaceholderText(self.tr("Feedback to send back"))
                self.feedback.show()
        elif step and step.state == "failed":
            self.primary.setText(self.tr("Retry"))
            self.primary.setToolTip(self.tr("Retry this node"))
            theme.set_icon(self.primary, "rotate-ccw", "#ffffff", 15)
            self.primary.setEnabled(not running)
        elif step and step.state == "running":
            self.primary.setText(self.tr("Running"))
            self.primary.setToolTip(self.tr("This node is running"))
        elif step and step.state in {"completed", "cancelled", "skipped", "closed"}:
            self.primary.setText(self.tr("Rerun"))
            self.primary.setToolTip(self.tr("Rerun with feedback"))
            theme.set_icon(self.primary, "rotate-ccw", "#ffffff", 15)
            self.primary.setEnabled(not running)
            self.feedback.setPlaceholderText(self.tr("Add feedback"))
            self.feedback.show()
        else:
            self.primary.setText(self.tr("Not started"))

    def _primary(self):
        if not self.run or not self.node_id:
            return
        if self.run.draft:
            self.edit_requested.emit(self.node_id)
            return
        step = self.run.steps.get(self.node_id)
        state = step.state if step else "idle"
        text = self.feedback.toPlainText().strip()
        if state == "waiting" and step and step.question:
            if not text:
                self.banner_text.setText(self.tr("Write the answer first"))
                self.banner.show()
                return
            self.action.emit("revise", text)
        elif state == "waiting":
            self.action.emit("approve", "")
        elif state == "failed":
            self.action.emit("retry", "")
        elif text:
            self.action.emit("revise", text)
        else:
            self.banner.show()
            self.banner_text.setText(self.tr("Write feedback first"))

    def _secondary(self):
        if not self.run or not self.node_id:
            return
        text = self.feedback.toPlainText().strip()
        if not text:
            self.banner.show()
            self.banner_text.setText(self.tr("Write send-back feedback first"))
            return
        self.action.emit("revise", text)
