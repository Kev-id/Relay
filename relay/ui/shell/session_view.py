"""会话页：头栏、错误条、对话/看板栈与底部输入。"""

from pathlib import Path

from PySide6.QtCore import QCoreApplication, Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QHBoxLayout,
    QLabel,
    QMenu,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .. import theme
from ..board import Board
from ..labels import SUPERVISION_LABELS
from ..session import ComposerBar, ThreadView
from ..session.reading import ConversationFind
from ..session.scenarios import ScenarioCarousel
from ..session.welcome import DelegateGuide, Welcome
from ..widgets.common import Elided, Pill, human_time
from ..widgets.motion import ActionButton


class SessionView(QWidget):
    """会话页的骨架；运行状态由 `set_run` 统一刷新。"""

    send = Signal(str)
    plan_requested = Signal()
    attach_requested = Signal()
    model_requested = Signal()
    cancel_requested = Signal()
    start_requested = Signal()
    edit_requested = Signal()
    node_requested = Signal(str)
    output_requested = Signal(str)
    undo_requested = Signal()
    retry_requested = Signal()
    template_requested = Signal()
    stop_requested = Signal()
    mode_changed = Signal(bool)
    view_changed = Signal(int)
    more_menu_requested = Signal()
    workspace_menu_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.run = None
        self.changes_view: QWidget | None = None
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        self.composer = ComposerBar()
        self.layout_box = box
        box.addWidget(self._head())

        self.error_bar = QLabel()
        self.error_bar.setTextFormat(Qt.TextFormat.PlainText)
        self.error_bar.setWordWrap(True)
        self.error_bar.setStyleSheet(
            f"color: {theme.RED}; padding: 6px 20px; font-size: {theme.TINY}px;"
        )
        self.error_bar.hide()
        box.addWidget(self.error_bar)

        self.thread = ThreadView()
        self.finder = ConversationFind(self.thread)
        box.addWidget(self.finder)
        self.welcome = Welcome()
        box.addStretch(4)
        self.top_space = box.count() - 1
        box.addWidget(self.welcome)
        self.view_stack = QStackedWidget()
        self.thread.plan_start.connect(self.start_requested.emit)
        self.thread.plan_edit.connect(self.edit_requested.emit)
        self.thread.node_requested.connect(self._open_step)
        self.view_stack.addWidget(self.thread)

        self.board = Board()
        self.board.node_selected.connect(self.node_requested.emit)
        self.board.node_detail_requested.connect(self.output_requested.emit)
        self.view_stack.addWidget(self.board)
        box.addWidget(self.view_stack, 1)

        self.composer.template_requested.connect(self.template_requested)
        self.composer.send.connect(self.send.emit)
        self.composer.plan_requested.connect(self.plan_requested.emit)
        self.composer.attach_requested.connect(self.attach_requested.emit)
        self.composer.model_requested.connect(self.model_requested.emit)
        self.composer.cancel.connect(self.cancel_requested.emit)
        self.composer_holder = ComposerHost(self.composer)
        box.addWidget(self.composer_holder)
        self.guide = DelegateGuide()
        box.addWidget(self.guide)
        self.scenarios = ScenarioCarousel(self.composer.input)
        self.scene_host = ComposerHost(self.scenarios)
        box.addWidget(self.scene_host)
        self.hint = QLabel(
            self.tr(
                "Enter to send     ·     Shift + Enter for a new line     ·     "
                "Drop project files to attach"
            )
        )
        self.hint.setObjectName("Dim")
        self.hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        box.addWidget(self.hint)
        box.addStretch(6)
        self.bottom_space = box.count() - 1
        self.retranslate()
        from ... import i18n

        i18n.bind(self)

    def retranslate(self):
        self.chat_mode.setText(self.tr("Chat"))
        self.chat_mode.setToolTip(self.tr("Chat"))
        self.stop_button.setText(self.tr("Stop"))
        self.stop_button.setToolTip(self.tr("Stop this run"))
        self.retry_button.setText(self.tr("Retry"))
        self.retry_button.setToolTip(self.tr("Retry failed nodes"))
        self.undo_button.setToolTip(self.tr("Revert files written by this run"))
        self.more_button.setToolTip(self.tr("More"))
        self.hint.setText(
            self.tr(
                "Enter to send     ·     Shift + Enter for a new line     ·     "
                "Drop project files to attach"
            )
        )
        self._board_label()
        self._changes_label()

    def attach_changes(self, widget: QWidget):
        self.changes_view = widget
        self.view_stack.addWidget(widget)

    def _is_empty(self) -> bool:
        run = self.run
        return not run or (
            run.draft and not run.job.flow and not any(c.role != "system" for c in run.chat)
        )

    def _open_step(self, key: str):
        if self.run and self.run.status == "completed":
            self.output_requested.emit(key)
        else:
            self.node_requested.emit(key)

    def _head(self) -> QWidget:
        head = QWidget()
        head.setObjectName("RunHead")
        head.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        head_box = QHBoxLayout(head)
        head_box.setContentsMargins(20, 8, 14, 8)
        head_box.setSpacing(8)
        self.workspace_button = self.composer.project
        menu = QMenu(self.workspace_button)
        menu.aboutToShow.connect(self.workspace_menu_requested.emit)
        self.workspace_button.setMenu(menu)
        self.workspace_menu = menu
        self.pill = Pill("", theme.DIM)
        self.title = Elided("")
        self.title.setStyleSheet(
            f"color: {theme.TEXT}; font-size: {theme.TITLE}px; font-weight: 650;"
        )
        head_box.addWidget(self.pill)
        head_box.addWidget(self.title, 1)

        self.mode_bar = QWidget()
        self.mode_bar.setObjectName("Segments")
        self.mode_bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        mode_row = QHBoxLayout(self.mode_bar)
        mode_row.setContentsMargins(3, 3, 3, 3)
        mode_row.setSpacing(2)
        self.chat_mode = ActionButton(self.tr("Chat"))
        self.chat_mode.setObjectName("Segment")
        self.chat_mode.setCheckable(True)
        self.chat_mode.setChecked(True)
        theme.set_icon(self.chat_mode, "message-circle", theme.MUTED, 14)
        self.board_mode = ActionButton(self.tr("Workflows"))
        self.board_mode.setObjectName("Segment")
        self.board_mode.setCheckable(True)
        theme.set_icon(self.board_mode, "layout-dashboard", theme.MUTED, 14)
        self.changes_mode = ActionButton(self.tr("Changes"))
        self.changes_mode.setObjectName("Segment")
        self.changes_mode.setCheckable(True)
        theme.set_icon(self.changes_mode, "git-branch", theme.MUTED, 14)
        self.mode_group = QButtonGroup(self)
        self.mode_group.setExclusive(True)
        self.mode_group.addButton(self.chat_mode, 0)
        self.mode_group.addButton(self.board_mode, 1)
        self.mode_group.addButton(self.changes_mode, 2)
        self.mode_group.idClicked.connect(self._on_mode_clicked)
        mode_row.addWidget(self.chat_mode)
        mode_row.addWidget(self.board_mode)
        mode_row.addWidget(self.changes_mode)
        head_box.addWidget(self.mode_bar)

        self.stop_button = ActionButton(self.tr("Stop"))
        self.stop_button.setObjectName("Danger")
        self.stop_button.setToolTip(self.tr("Stop this run"))
        theme.set_icon(self.stop_button, "square", theme.RED, 14)
        self.stop_button.clicked.connect(lambda _=False: self.stop_requested.emit())
        self.retry_button = ActionButton(self.tr("Retry"))
        self.retry_button.setToolTip(self.tr("Retry failed nodes"))
        theme.set_icon(self.retry_button, "rotate-ccw", theme.TEXT2, 14)
        self.retry_button.clicked.connect(lambda _=False: self.retry_requested.emit())
        self.undo_button = ActionButton(self.tr("Undo"))
        self.undo_button.setToolTip(self.tr("Revert files written by this run"))
        theme.set_icon(self.undo_button, "undo-2", theme.TEXT2, 14)
        self.undo_button.clicked.connect(lambda _=False: self.undo_requested.emit())
        self.more_button = ActionButton()
        self.more_button.setObjectName("Ghost")
        self.more_button.setFixedSize(32, 32)
        self.more_button.setToolTip(self.tr("More"))
        theme.set_icon(self.more_button, "ellipsis", theme.TEXT2, 17)
        more = QMenu(self.more_button)
        more.aboutToShow.connect(self.more_menu_requested.emit)
        self.more_button.setMenu(more)
        self.more_menu = more
        head_box.addWidget(self.stop_button)
        head_box.addWidget(self.retry_button)
        head_box.addWidget(self.undo_button)
        head_box.addWidget(self.more_button)
        self.run_head = head
        return head

    def _on_mode_clicked(self, value: int):
        self.view_changed.emit(value)
        if value in {0, 1}:
            self.mode_changed.emit(value == 1)

    # —— 状态 ——

    def set_run(self, run, model_label: str):
        self.run = run
        empty = self._is_empty()
        in_changes = self.changes_mode.isChecked() and self.changes_view is not None
        self.run_head.setVisible(True)
        self.welcome.setVisible(empty and not in_changes)
        self.hint.setVisible(empty and not in_changes)
        self.scene_host.setVisible(empty and not in_changes)
        self.view_stack.setVisible((not empty) or in_changes)
        self.layout_box.setStretch(self.top_space, 4 if (empty and not in_changes) else 0)
        self.layout_box.setStretch(self.bottom_space, 6 if (empty and not in_changes) else 0)
        self.composer_holder.setVisible(not self.board_mode.isChecked() and not in_changes)
        self.composer.set_model(model_label)
        self.composer.set_plan(bool(run and run.job.flow))
        self.composer.describe_goal(
            run.job.flow if run and run.draft and not run.job.question else None
        )
        self.error_bar.hide()
        narrow = self.width() < 630
        if run is None:
            self.pill.setText("")
            self.pill.setVisible(False)
            self.title.set_full("")
            self.title.setVisible(False)
            self.mode_bar.setVisible(True)
            self.board_mode.setVisible(False)
            self.board_mode.setEnabled(False)
            self.stop_button.setVisible(False)
            self.retry_button.setVisible(False)
            self.undo_button.setVisible(False)
            self.more_button.setVisible(False)
            self.composer.set_mode("draft")
            if not in_changes:
                self.show_board(False)
            return
        self.pill.setVisible(not empty and not narrow)
        self.title.setVisible(not empty and self.width() >= 440)
        self.more_button.setVisible(not empty)
        state = run.status
        label = (
            self.tr("Plan")
            if run.draft and run.job.flow
            else QCoreApplication.translate("labels", theme.RUN_LABELS.get(state, state))
        )
        self.pill.setText(label)
        self.pill.set_tone(theme.STATE_COLORS.get(state, theme.DIM))
        first = run.job.question.strip().splitlines()
        self.title.set_full(
            first[0] if first else (run.job.flow.name if run.job.flow else self.tr("New chat"))
        )
        flow = run.job.flow
        details = [human_time(run.created)]
        if run.job.project:
            details.append(Path(run.job.project).name)
        if flow:
            details.append(self.tr("{} nodes").format(len(flow.nodes)))
            details.append(self.tr("Plan v{}").format(run.plan_version))
        tokens = run.tokens
        if tokens:
            details.append(f"{tokens:,} tokens")
        if run.job.controller:
            details.append(
                self.tr("Lead agent {}/{} · {}").format(
                    run.wakes,
                    run.job.wake_limit,
                    QCoreApplication.translate(
                        "labels", SUPERVISION_LABELS[run.job.supervision]
                    ),
                )
            )
        if run.checkpoint:
            details.append("Git " + run.checkpoint[:7])
        self.title.setToolTip("  ·  ".join(details))
        if run.draft:
            self.composer.set_mode("draft")
            self.composer.set_plan(bool(flow))
        elif state in {"running", "waiting"}:
            self.composer.set_mode("running")
        elif flow:
            self.composer.set_mode("done")
        else:
            self.composer.set_mode("idle")
        has_flow = bool(flow or run.team)
        self._board_label()
        self._changes_label()
        self.mode_bar.setVisible(True)
        self.board_mode.setVisible(has_flow)
        self.board_mode.setEnabled(has_flow)
        if not has_flow and self.board_mode.isChecked():
            self.show_board(False)
        self.stop_button.setVisible(not empty and state in {"running", "waiting"})
        self.retry_button.setVisible(not empty and state in {"failed", "cancelled"})
        applied = len(run.applied)
        self.undo_button.setVisible(
            not empty and applied > 0 and state not in {"running", "waiting"}
        )
        self.undo_button.setText(self.tr("Undo · {} change(s)").format(applied))
        if run.error and state in {"failed", "cancelled"}:
            self.set_error(run.error)
        else:
            self.error_bar.hide()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        narrow = self.width() < 630
        empty = self._is_empty()
        self.chat_mode.setText("" if narrow else self.tr("Chat"))
        self._board_label()
        self._changes_label()
        self.chat_mode.setToolTip(self.tr("Chat"))
        self.pill.setHidden(narrow or empty)
        self.title.setHidden(self.width() < 440 or empty)

    def _board_label(self):
        name = self.tr("Agent Activity") if self.run and self.run.team else self.tr("Workflows")
        self.board_mode.setText("" if self.width() < 630 else name)
        self.board_mode.setToolTip(name)
        self.board_mode.setAccessibleName(name)

    def _changes_label(self):
        name = self.tr("Changes")
        self.changes_mode.setText("" if self.width() < 630 else name)
        self.changes_mode.setToolTip(self.tr("Workspace changes and agent worktrees (Ctrl+3)"))
        self.changes_mode.setAccessibleName(name)

    def show_board(self, on: bool):
        if on:
            self.finder.dismiss()
            self.view_stack.setCurrentIndex(2 if self.run and self.run.team else 1)
            self.chat_mode.setChecked(False)
            self.board_mode.setChecked(True)
            self.changes_mode.setChecked(False)
            self.view_stack.setVisible(True)
            self.composer_holder.setVisible(False)
            return
        empty = self._is_empty()
        self.view_stack.setCurrentIndex(0)
        self.chat_mode.setChecked(True)
        self.board_mode.setChecked(False)
        self.changes_mode.setChecked(False)
        self.welcome.setVisible(empty)
        self.view_stack.setVisible(not empty)
        self.layout_box.setStretch(self.top_space, 4 if empty else 0)
        self.layout_box.setStretch(self.bottom_space, 6 if empty else 0)
        self.composer_holder.setVisible(True)

    def show_changes(self, on: bool):
        if not on or self.changes_view is None:
            self.show_board(False)
            return
        self.finder.dismiss()
        self.view_stack.setCurrentWidget(self.changes_view)
        self.chat_mode.setChecked(False)
        self.board_mode.setChecked(False)
        self.changes_mode.setChecked(True)
        self.welcome.setVisible(False)
        self.hint.setVisible(False)
        self.scene_host.setVisible(False)
        self.guide.setVisible(False)
        self.view_stack.setVisible(True)
        self.layout_box.setStretch(self.top_space, 0)
        self.layout_box.setStretch(self.bottom_space, 0)
        self.composer_holder.setVisible(False)

    def set_error(self, text: str):
        self.error_bar.setText(text)
        self.error_bar.show()


class ComposerHost(QWidget):
    """把输入条限制在与对话列相近的宽度内并居中。"""

    def __init__(self, composer, parent=None):
        super().__init__(parent)
        self.composer = composer
        box = QHBoxLayout(self)
        box.setContentsMargins(24, 8, 24, 14)
        composer.setMaximumWidth(780)
        box.addStretch(1)
        box.addWidget(composer, 1000)
        box.addStretch(1)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.layout().setContentsMargins(
            14 if self.width() < 650 else 32, 12, 14 if self.width() < 650 else 32, 20
        )
