"""会话只展示消息与当前步骤。节点拓扑、日志和完整请求留在工作流里。"""

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ...core.sessions.models import ChatLine, Run
from .. import theme
from ..widgets.motion import ActionButton
from .activity import StatusCard
from .plan import PlanCard
from .reading import LiveReply, Reply, ReplyTools, reply_title


class ThreadView(QScrollArea):
    compare_requested = Signal()
    delivery_requested = Signal()
    plan_edit = Signal()
    plan_start = Signal()
    node_requested = Signal(str)
    quote_requested = Signal(str)
    bookmark_requested = Signal(str, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.run = None
        self.page_size = 20
        self.busy = False
        self.jump = ActionButton(self.tr("Back to latest"), self.viewport())
        self.jump.setObjectName("Jump")
        theme.set_icon(self.jump, "chevron-down", theme.ACCENT, 16)
        self.jump.setToolTip(self.tr("Back to the latest message · Ctrl+End"))
        self.jump.clicked.connect(self.jump_latest)
        self.jump.hide()
        self.verticalScrollBar().valueChanged.connect(self._position_jump)
        self.verticalScrollBar().rangeChanged.connect(self._position_jump)
        self._reset()
        self.retranslate()
        from ... import i18n

        i18n.bind(self)

    def retranslate(self):
        self.jump.setText(self.tr("Back to latest"))
        self.jump.setToolTip(self.tr("Back to the latest message · Ctrl+End"))
        self.earlier.setText(self.tr("Load earlier messages"))
        if self.run is not None:
            expanded = bool(self.plan_card and self.plan_card.inspect.isChecked())
            self._footer(self.run)
            if self.plan_card and expanded:
                self.plan_card.inspect.setChecked(True)
            self.activity = self.result if self.run.status == "running" else None
            if self.result:
                self.result.refresh(self.run)

    def _position_jump(self):
        bar = self.verticalScrollBar()
        self.jump.setVisible(bar.maximum() - bar.value() > 150)
        self.jump.adjustSize()
        self.jump.move(
            (self.viewport().width() - self.jump.width()) // 2,
            self.viewport().height() - self.jump.height() - 8,
        )
        self.jump.raise_()

    def jump_latest(self):
        self.verticalScrollBar().setValue(self.verticalScrollBar().maximum())

    def include_line(self, index):
        self.page_size = max(self.page_size, len(self._visible_lines(self.run)) - index)
        self._reset()
        self.set_run(self.run)
        self.set_busy(self.busy)

    def searchable(self):
        if not self.run:
            return
        for index, line in enumerate(self._visible_lines(self.run)):
            yield index, line.text
        if self.result:
            for key, (_, _, text) in self.result.answers.outputs.items():
                yield key, text

    def reveal_entry(self, index: int | str):
        if isinstance(index, str):
            return self.result.answers.show_answer(index) if self.result else None
        if index < self.first_line:
            self.include_line(index)
        offset = index - self.first_line
        return self.entries[offset] if 0 <= offset < len(self.entries) else None

    def _reset(self):
        self.body = QWidget()
        self.box = QVBoxLayout(self.body)
        self.box.setSpacing(16)
        self.box.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.plan_card = self.result = self.activity = None
        self.dispatch_card = None
        self.entries = []
        self.shown = []
        self.first_line = 0
        self.footer_key = None
        self.earlier = ActionButton(self.tr("Load earlier messages"))
        self.earlier.setObjectName("Tool")
        self.earlier.clicked.connect(self._load_earlier)
        self.earlier.hide()
        self.box.addWidget(self.earlier, 0, Qt.AlignmentFlag.AlignHCenter)
        self.messages = QVBoxLayout()
        self.messages.setSpacing(16)
        self.box.addLayout(self.messages)
        self.live = None
        self.setWidget(self.body)
        self._center()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._center()
        self._position_jump()

    def _center(self):
        width = self.viewport().width()
        pad = max(16 if width < 650 else 32, (width - 780) // 2)
        self.box.setContentsMargins(pad, 24, pad, 20)

    def _load_earlier(self):
        bar = self.verticalScrollBar()
        bottom_distance = bar.maximum() - bar.value()
        self.page_size = len(self.shown) + 20
        self._reset()
        self.set_run(self.run)
        QTimer.singleShot(0, self, lambda: bar.setValue(bar.maximum() - bottom_distance))

    @staticmethod
    def _visible_lines(run):
        markers = (
            "失败",
            "未能",
            "不可用",
            "上限",
            "failed",
            "could not",
            "unavailable",
            "limit",
            "timed out",
            "error",
        )
        lines = [
            line
            for line in run.chat
            if line.role != "system" or any(word in line.text.casefold() for word in markers)
        ]
        if run.job.question and not any(line.role == "user" for line in lines):
            lines.insert(
                0, ChatLine(role="user", text=run.job.question[:8000], created=run.created)
            )
        return lines

    def set_run(self, run: Run | None):
        changed = not self.run or not run or self.run.id != run.id
        self.run = run
        if run is None:
            self._reset()
            return
        scroll = self.verticalScrollBar()
        y = scroll.value()
        stick = changed or y >= scroll.maximum() - 60
        lines = self._visible_lines(run)
        if changed:
            self.page_size = 20
        # 保留已排版的文档。新增消息时只创建新的控件，正文不随运行状态重排。
        start = self.first_line
        if changed or not self._same_messages(lines[start : start + len(self.shown)]):
            if self.footer_key is not None:
                self._reset()
        if not self.shown:
            self.first_line = max(0, len(lines) - self.page_size)
        visible = lines[self.first_line :]
        self.earlier.setVisible(self.first_line > 0)
        grew = len(visible) != len(self.shown)
        self._messages(visible[len(self.shown) :])
        self.shown = visible
        footer = (run.draft, run.plan_version if run.job.flow else None)
        if footer != self.footer_key:
            self.footer_key = footer
            grew = True
            self._footer(run)
        self.activity = self.result if run.status == "running" else None
        if self.result:
            had_answer = bool(self.result.answers.key)
            self.result.refresh(run)
            grew |= not had_answer and bool(self.result.answers.key)
        if grew:
            QTimer.singleShot(
                0, self, lambda: scroll.setValue(scroll.maximum() if stick else y)
            )

    def _same_messages(self, lines):
        # 乐观展示与入库时刻不同，只有屏幕上的内容变化才重新排版。
        return len(lines) == len(self.shown) and all(
            (a.role, a.text, a.actions, a.stopped) == (b.role, b.text, b.actions, b.stopped)
            for a, b in zip(lines, self.shown, strict=True)
        )

    def preview(self, text: str):
        if not text:
            if self.live:
                self.box.removeWidget(self.live_box)
                self.live_box.hide()
                self.live_box.deleteLater()
                self.live = None
            return
        bar = self.verticalScrollBar()
        stick = bar.maximum() - bar.value() < 60
        if self.live is None:
            self.live = LiveReply()
            self.live_box = QWidget()
            section = QVBoxLayout(self.live_box)
            section.setContentsMargins(0, 0, 0, 0)
            section.setSpacing(16)
            section.addWidget(reply_title())
            section.addWidget(self.live)
            self.box.insertWidget(2, self.live_box)
        elif self.live.source == text:
            return
        self.live.display(text)
        if stick:
            QTimer.singleShot(0, self.live, self.jump_latest)

    def _footer(self, run):
        old = self.plan_card or self.result
        if old:
            self.box.removeWidget(old)
            old.hide()
            old.deleteLater()
        self.plan_card = self.result = None
        if run.draft and run.job.flow:
            self.plan_card = PlanCard(run)
            self.plan_card.edit_requested.connect(self.plan_edit)
            self.plan_card.start_requested.connect(self.plan_start)
            self.plan_card.set_busy(self.busy)
            self.box.addWidget(self.plan_card)
        elif not run.draft:
            self.result = StatusCard()
            self.result.open_requested.connect(self.node_requested)
            self.result.compare_requested.connect(self.compare_requested)
            self.result.delivery_requested.connect(self.delivery_requested)
            self.box.addWidget(self.result)

    def set_busy(self, busy: bool):
        self.busy = busy
        if self.plan_card:
            self.plan_card.set_busy(busy)

    def _messages(self, lines):
        for line in lines:
            if line.role == "user":
                self.entries.append(self._user(line.text))
                if line.stopped:
                    self._note(
                        self.tr(
                            "Reply stopped; this message will not guide the lead agent further."
                        )
                    )
            elif line.role == "controller":
                reply = Reply(line.text)
                self.entries.append(reply)
                tools = ReplyTools(reply, line.text)
                tools.quote_requested.connect(self.quote_requested)
                tools.bookmark_requested.connect(self.bookmark_requested)
                self.messages.addWidget(tools)
                self.messages.addWidget(reply)
                if line.actions:
                    self._note(" · ".join(line.actions))
            else:
                self.entries.append(self._note(line.text))

    def _note(self, text):
        label = QLabel(text)
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setWordWrap(True)
        label.setObjectName("Muted")
        self.messages.addWidget(label)
        return label

    def _user(self, text):
        bubble = Reply(text, plain=True)
        bubble.setStyleSheet(
            f"background:{theme.USER_BG};color:{theme.USER_TEXT};border-radius:14px;"
        )
        bubble.document().setDocumentMargin(12)
        bubble.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        metrics = bubble.fontMetrics()
        width = max(metrics.horizontalAdvance(line) for line in text.split("\n"))
        bubble.setMaximumWidth(min(width + 38, 620))
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(bubble, 12)
        self.messages.addLayout(row)
        return bubble
