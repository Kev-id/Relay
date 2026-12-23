"""VS Code-inspired Changes / Worktree panel with inline colored diff preview."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QCoreApplication, QSignalBlocker, Qt, Signal
from PySide6.QtGui import QColor, QFont, QSyntaxHighlighter, QTextCharFormat
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QSplitter,
    QStackedWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...core.team.changes import ChangedFile, WorkspaceChanges, WorktreeEntry
from .. import theme
from ..labels import ANALYZING, PHASES
from ..widgets.common import Elided, Pill
from ..widgets.motion import ActionButton

_DATA_ROLE = Qt.ItemDataRole.UserRole

_STATUS_COLORS = {
    "M": theme.AMBER,
    "A": theme.GREEN,
    "?": theme.GREEN,
    "D": theme.RED,
    "R": theme.BLUE,
    "C": theme.BLUE,
    "U": theme.VIOLET,
}


class DiffHighlighter(QSyntaxHighlighter):
    """Syntax highlighter for unified diffs using Relay theme color tokens."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._added = self._make_format(theme.GREEN, theme.tint(theme.GREEN, 0.11))
        self._removed = self._make_format(theme.RED, theme.tint(theme.RED, 0.10))
        self._hunk = self._make_format(theme.BLUE, theme.tint(theme.BLUE, 0.08), bold=True)
        self._meta = self._make_format(theme.MUTED)
        self._header = self._make_format(theme.MUTED, bold=True)
        self._context = self._make_format(theme.TEXT2)

    @staticmethod
    def _make_format(fg: str, bg: str | None = None, *, bold: bool = False) -> QTextCharFormat:
        fmt = QTextCharFormat()
        fmt.setForeground(QColor(fg))
        if bg:
            fmt.setBackground(QColor(bg))
        if bold:
            fmt.setFontWeight(QFont.Weight.DemiBold)
        return fmt

    def highlightBlock(self, text: str) -> None:
        if not text:
            return
        if text.startswith("diff --git "):
            fmt = self._header
        elif text.startswith(
            ("+++ ", "--- ", "index ", "new file", "deleted file", "old mode", "new mode")
        ):
            fmt = self._meta
        elif text.startswith("@@"):
            fmt = self._hunk
        elif text.startswith("+"):
            fmt = self._added
        elif text.startswith("-"):
            fmt = self._removed
        else:
            fmt = self._context
        self.setFormat(0, len(text), fmt)


def _phase_label(entry: WorktreeEntry) -> str:
    if entry.mode == "read" and entry.phase == "working":
        return QCoreApplication.translate("labels", ANALYZING)
    source = PHASES.get(entry.phase, entry.phase)
    return QCoreApplication.translate("labels", source)


def _phase_color(entry: WorktreeEntry) -> str:
    if entry.active or entry.closed:
        return theme.ACCENT
    if entry.phase in {"blocked", "changes"}:
        return theme.RED
    if entry.phase == "proposed":
        return theme.AMBER
    return theme.MUTED


class ChangesView(QWidget):
    """Top-level view for Git working-tree changes, agent worktrees, and inline diffs."""

    refresh_requested = Signal()
    diff_requested = Signal(str, str, str)
    action_requested = Signal(int, str, list)
    open_board_requested = Signal()
    open_project_requested = Signal()
    open_file_requested = Signal(str)
    revert_file_requested = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._snapshot: WorkspaceChanges | None = None
        self._revision: int = -1
        self._applied_paths: set[str] = set()
        self._can_revert: bool = False
        self._has_team: bool = False
        self._selected_entry: WorktreeEntry | None = None
        self._selected_file: str = ""
        self._selected_is_working: bool = False
        self._loading: bool = False
        self._diff_state: str = "empty"  # empty | loading | content | error
        self._diff_text: str = ""

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        root.addWidget(self._build_header())

        self.error_bar = QLabel()
        self.error_bar.setTextFormat(Qt.TextFormat.PlainText)
        self.error_bar.setWordWrap(True)
        self.error_bar.setStyleSheet(
            f"color: {theme.RED}; padding: 6px 20px; font-size: {theme.TINY}px;"
        )
        self.error_bar.hide()
        root.addWidget(self.error_bar)

        self.body_stack = QStackedWidget()
        self.git_page = self._build_git_page()
        self.plain_page = self._build_plain_page()
        self.body_stack.addWidget(self.git_page)
        self.body_stack.addWidget(self.plain_page)
        root.addWidget(self.body_stack, 1)

        self.retranslate()
        from ... import i18n

        i18n.bind(self)

    def _build_header(self) -> QWidget:
        bar = QWidget()
        bar.setObjectName("ChangesHead")
        bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        bar.setStyleSheet(
            f"QWidget#ChangesHead {{ background: {theme.SURFACE2}; "
            f"border-bottom: 1px solid {theme.BORDER}; }}"
        )
        row = QHBoxLayout(bar)
        row.setContentsMargins(20, 10, 16, 10)
        row.setSpacing(10)

        self.folder_label = Elided("")
        self.folder_label.setStyleSheet(
            f"color: {theme.TEXT}; font-size: {theme.BASE}px; font-weight: 650;"
        )
        self.branch_pill = Pill("", theme.DIM)
        self.summary_label = QLabel("")
        self.summary_label.setObjectName("Dim")

        self.refresh_button = ActionButton()
        self.refresh_button.setObjectName("Ghost")
        theme.set_icon(self.refresh_button, "refresh-cw", theme.TEXT2, 15)
        self.refresh_button.clicked.connect(lambda _=False: self.refresh_requested.emit())

        row.addWidget(self.folder_label)
        row.addWidget(self.branch_pill)
        row.addWidget(self.summary_label, 1)
        row.addWidget(self.refresh_button)
        return bar

    def _build_git_page(self) -> QWidget:
        page = QWidget()
        outer = QVBoxLayout(page)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setHandleWidth(1)
        self.splitter.setChildrenCollapsible(False)

        # Left pane: working tree + agent worktrees
        left = QWidget()
        left.setMinimumWidth(230)
        left_box = QVBoxLayout(left)
        left_box.setContentsMargins(14, 12, 10, 12)
        left_box.setSpacing(8)

        self.working_heading = QLabel()
        self.working_heading.setObjectName("Section")
        left_box.addWidget(self.working_heading)

        self.working_empty = QLabel()
        self.working_empty.setObjectName("Dim")
        self.working_empty.setWordWrap(True)
        self.working_empty.setContentsMargins(4, 2, 4, 6)
        left_box.addWidget(self.working_empty)

        self.working_list = QListWidget()
        self.working_list.setObjectName("WorkingFiles")
        self.working_list.currentItemChanged.connect(self._on_working_selected)
        self.working_list.itemDoubleClicked.connect(self._on_working_double_clicked)
        left_box.addWidget(self.working_list, 1)

        self.worktree_heading = QLabel()
        self.worktree_heading.setObjectName("Section")
        self.worktree_heading.setContentsMargins(0, 6, 0, 0)
        left_box.addWidget(self.worktree_heading)

        self.worktree_empty = QLabel()
        self.worktree_empty.setObjectName("Dim")
        self.worktree_empty.setWordWrap(True)
        self.worktree_empty.setContentsMargins(4, 2, 4, 6)
        left_box.addWidget(self.worktree_empty)

        self.worktree_tree = QTreeWidget()
        self.worktree_tree.setObjectName("WorktreeTree")
        self.worktree_tree.setHeaderHidden(True)
        self.worktree_tree.setIndentation(16)
        self.worktree_tree.currentItemChanged.connect(self._on_worktree_selected)
        self.worktree_tree.itemDoubleClicked.connect(self._on_worktree_double_clicked)
        left_box.addWidget(self.worktree_tree, 1)

        # Right pane: diff header + context action bar + inline diff editor
        right = QWidget()
        right_box = QVBoxLayout(right)
        right_box.setContentsMargins(14, 12, 16, 12)
        right_box.setSpacing(8)

        diff_head = QHBoxLayout()
        diff_head.setContentsMargins(0, 0, 0, 0)
        diff_head.setSpacing(8)
        self.diff_title = Elided("")
        self.diff_title.setStyleSheet(
            f"color: {theme.TEXT}; font-size: {theme.MEDIUM}px; font-weight: 600;"
        )
        self.diff_meta = QLabel("")
        self.diff_meta.setObjectName("Dim")
        self.open_file_button = ActionButton()
        self.open_file_button.setObjectName("Ghost")
        theme.set_icon(self.open_file_button, "pencil", theme.TEXT2, 14)
        self.open_file_button.clicked.connect(self._open_selected_file)
        self.open_file_button.hide()

        self.revert_button = ActionButton()
        self.revert_button.setObjectName("Danger")
        theme.set_icon(self.revert_button, "undo-2", theme.RED, 14)
        self.revert_button.clicked.connect(self._revert_selected_file)
        self.revert_button.hide()

        diff_head.addWidget(self.diff_title, 1)
        diff_head.addWidget(self.diff_meta)
        diff_head.addWidget(self.open_file_button)
        diff_head.addWidget(self.revert_button)
        right_box.addLayout(diff_head)

        # Worktree context action bar
        self.action_bar = QFrame()
        self.action_bar.setObjectName("WorktreeActionBar")
        self.action_bar.setStyleSheet(
            f"QFrame#WorktreeActionBar {{ background: {theme.SURFACE2}; "
            f"border: 1px solid {theme.BORDER}; border-radius: 10px; }}"
        )
        act_row = QHBoxLayout(self.action_bar)
        act_row.setContentsMargins(10, 6, 10, 6)
        act_row.setSpacing(6)
        self.wt_phase_pill = Pill("", theme.DIM)
        self.wt_approved_pill = Pill("", theme.GREEN)
        self.wt_approved_pill.hide()
        act_row.addWidget(self.wt_phase_pill)
        act_row.addWidget(self.wt_approved_pill)
        act_row.addStretch(1)

        self.wt_review_button = ActionButton()
        self.wt_review_button.clicked.connect(
            lambda _=False: self._emit_worktree_action("review")
        )
        self.wt_resume_button = ActionButton()
        self.wt_resume_button.setObjectName("Primary")
        self.wt_resume_button.clicked.connect(
            lambda _=False: self._emit_worktree_action("start")
        )
        self.wt_pause_button = ActionButton()
        self.wt_pause_button.clicked.connect(
            lambda _=False: self._emit_worktree_action("pause")
        )
        self.wt_shelve_button = ActionButton()
        self.wt_shelve_button.setObjectName("Danger")
        self.wt_shelve_button.clicked.connect(
            lambda _=False: self._emit_worktree_action("shelve")
        )
        self.wt_board_button = ActionButton()
        self.wt_board_button.setObjectName("Ghost")
        theme.set_icon(self.wt_board_button, "layout-dashboard", theme.TEXT2, 14)
        self.wt_board_button.clicked.connect(lambda _=False: self.open_board_requested.emit())

        for btn in (
            self.wt_review_button,
            self.wt_resume_button,
            self.wt_pause_button,
            self.wt_shelve_button,
            self.wt_board_button,
        ):
            btn.setAutoDefault(False)
            act_row.addWidget(btn)
        self.action_bar.hide()
        right_box.addWidget(self.action_bar)

        self.diff_view = QPlainTextEdit()
        self.diff_view.setObjectName("DiffViewer")
        self.diff_view.setReadOnly(True)
        self.diff_view.setFont(theme.mono_font(theme.SMALL))
        self.diff_view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.diff_highlighter = DiffHighlighter(self.diff_view.document())
        right_box.addWidget(self.diff_view, 1)

        self.splitter.addWidget(left)
        self.splitter.addWidget(right)
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setSizes([310, 680])
        outer.addWidget(self.splitter, 1)
        return page

    def _build_plain_page(self) -> QWidget:
        page = QWidget()
        outer = QVBoxLayout(page)
        outer.setContentsMargins(24, 20, 24, 20)
        outer.setSpacing(14)

        self.guide_card = QFrame()
        self.guide_card.setObjectName("HomeCard")
        card_box = QVBoxLayout(self.guide_card)
        card_box.setContentsMargins(22, 18, 22, 18)
        card_box.setSpacing(8)

        self.guide_title = QLabel()
        self.guide_title.setObjectName("Title")
        self.guide_title.setWordWrap(True)
        self.guide_body = QLabel()
        self.guide_body.setObjectName("Muted")
        self.guide_body.setWordWrap(True)

        actions = QHBoxLayout()
        actions.setContentsMargins(0, 6, 0, 0)
        actions.setSpacing(8)
        self.choose_project_button = ActionButton()
        self.choose_project_button.setObjectName("Primary")
        theme.set_icon(self.choose_project_button, "folder-open", "#ffffff", 15)
        self.choose_project_button.clicked.connect(
            lambda _=False: self.open_project_requested.emit()
        )
        self.plain_refresh_button = ActionButton()
        theme.set_icon(self.plain_refresh_button, "refresh-cw", theme.TEXT2, 15)
        self.plain_refresh_button.clicked.connect(lambda _=False: self.refresh_requested.emit())
        actions.addWidget(self.choose_project_button)
        actions.addWidget(self.plain_refresh_button)
        actions.addStretch(1)

        card_box.addWidget(self.guide_title)
        card_box.addWidget(self.guide_body)
        card_box.addLayout(actions)
        outer.addWidget(self.guide_card)

        # Direct files section (shown when session has applied/output files in plain folder)
        self.direct_container = QWidget()
        direct_box = QVBoxLayout(self.direct_container)
        direct_box.setContentsMargins(0, 0, 0, 0)
        direct_box.setSpacing(8)

        self.direct_heading = QLabel()
        self.direct_heading.setObjectName("Section")
        direct_box.addWidget(self.direct_heading)

        self.direct_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.direct_splitter.setHandleWidth(1)
        self.direct_splitter.setChildrenCollapsible(False)

        self.direct_list = QListWidget()
        self.direct_list.setObjectName("DirectFiles")
        self.direct_list.setMinimumWidth(200)
        self.direct_list.currentItemChanged.connect(self._on_direct_selected)
        self.direct_list.itemDoubleClicked.connect(self._on_direct_double_clicked)

        preview_wrap = QWidget()
        preview_box = QVBoxLayout(preview_wrap)
        preview_box.setContentsMargins(10, 0, 0, 0)
        preview_box.setSpacing(6)
        self.direct_preview_title = Elided("")
        self.direct_preview_title.setStyleSheet(
            f"color: {theme.TEXT2}; font-size: {theme.SMALL}px; font-weight: 600;"
        )
        self.direct_preview = QPlainTextEdit()
        self.direct_preview.setReadOnly(True)
        self.direct_preview.setFont(theme.mono_font(theme.SMALL))
        self.direct_preview.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.direct_highlighter = DiffHighlighter(self.direct_preview.document())
        preview_box.addWidget(self.direct_preview_title)
        preview_box.addWidget(self.direct_preview, 1)

        self.direct_splitter.addWidget(self.direct_list)
        self.direct_splitter.addWidget(preview_wrap)
        self.direct_splitter.setStretchFactor(0, 0)
        self.direct_splitter.setStretchFactor(1, 1)
        self.direct_splitter.setSizes([260, 620])
        direct_box.addWidget(self.direct_splitter, 1)

        self.direct_container.hide()
        outer.addWidget(self.direct_container, 1)
        outer.addStretch(0)
        return page

    # —— Retranslation ——

    def retranslate(self) -> None:
        self.refresh_button.setText(self.tr("Refresh"))
        self.refresh_button.setToolTip(self.tr("Refresh workspace changes (F5)"))
        self.working_empty.setText(self.tr("No uncommitted changes"))
        self.worktree_empty.setText(self.tr("No agent branches in this session"))
        self.open_file_button.setText(self.tr("Open"))
        self.open_file_button.setToolTip(self.tr("Open file in editor"))
        self.revert_button.setText(self.tr("Revert file"))
        self.revert_button.setToolTip(self.tr("Restore this file to its pre-run state"))
        self.wt_review_button.setText(self.tr("Re-review"))
        self.wt_pause_button.setText(self.tr("Pause"))
        self.wt_shelve_button.setText(self.tr("Shelve"))
        self.wt_board_button.setText(self.tr("Agent Activity"))
        self.wt_approved_pill.setText(self.tr("Approved"))
        self.choose_project_button.setText(self.tr("Choose workspace…"))
        self.plain_refresh_button.setText(self.tr("Refresh"))
        self._render_header()
        self._render_sections()
        self._render_plain_guidance()
        self._sync_action_bar()
        self._render_diff_placeholder()

    # —— State Updates ——

    def clear(self) -> None:
        self._snapshot = None
        self._revision = -1
        self._applied_paths = set()
        self._can_revert = False
        self._has_team = False
        self._selected_entry = None
        self._selected_file = ""
        self._selected_is_working = False
        self._loading = False
        self._diff_state = "empty"
        self._diff_text = ""
        self.error_bar.hide()
        with QSignalBlocker(self.working_list):
            self.working_list.clear()
        with QSignalBlocker(self.worktree_tree):
            self.worktree_tree.clear()
        with QSignalBlocker(self.direct_list):
            self.direct_list.clear()
        self.diff_title.set_full("")
        self.diff_meta.setText("")
        self.open_file_button.hide()
        self.revert_button.hide()
        self.action_bar.hide()
        self.direct_preview_title.set_full("")
        self.direct_preview.clear()
        self.direct_container.hide()
        self._render_header()
        self._render_sections()
        self._render_plain_guidance()
        self._render_diff_placeholder()

    def set_loading(self, loading: bool) -> None:
        self._loading = loading
        self.refresh_button.setEnabled(not loading)
        self.plain_refresh_button.setEnabled(not loading)
        if loading:
            self.summary_label.setText(self.tr("Inspecting workspace…"))

    def set_error(self, message: str) -> None:
        self.set_loading(False)
        self.error_bar.setText(message)
        self.error_bar.show()

    def set_changes(
        self,
        snapshot: WorkspaceChanges,
        *,
        revision: int = -1,
        applied_paths: set[str] | None = None,
        can_revert: bool = False,
        has_team: bool = False,
    ) -> None:
        self._snapshot = snapshot
        self._revision = revision
        self._applied_paths = set(applied_paths or ())
        self._can_revert = can_revert
        self._has_team = has_team
        self._loading = False
        self.refresh_button.setEnabled(True)
        self.plain_refresh_button.setEnabled(True)
        self.error_bar.hide()

        self._render_header()
        if snapshot.is_git_repo:
            self.body_stack.setCurrentWidget(self.git_page)
            self._populate_git_lists(snapshot)
        else:
            self.body_stack.setCurrentWidget(self.plain_page)
            self._render_plain_guidance()
            self._populate_direct_files(snapshot)

    def set_diff_loading(self, file_path: str, commit: str) -> None:
        self._diff_state = "loading"
        self._diff_text = ""
        self._render_diff_placeholder()

    def set_diff(self, file_path: str, commit: str, text: str) -> None:
        self._diff_state = "content" if text.strip() else "empty"
        self._diff_text = text
        if self._snapshot and not self._snapshot.is_git_repo:
            self.direct_preview_title.set_full(file_path)
            if text.strip():
                self.direct_preview.setPlainText(text)
            else:
                self.direct_preview.setPlainText(self.tr("No preview available for this file"))
            return
        if text.strip():
            self.diff_view.setPlainText(text)
        else:
            self._render_diff_placeholder()

    def set_diff_error(self, message: str) -> None:
        self._diff_state = "error"
        self._diff_text = message
        if self._snapshot and not self._snapshot.is_git_repo:
            self.direct_preview.setPlainText(message)
            return
        self.diff_view.setPlainText(message)

    # —— Internal Rendering ——

    def _render_header(self) -> None:
        snap = self._snapshot
        if snap is None:
            self.folder_label.set_full(self.tr("Changes"))
            self.branch_pill.setText(self.tr("No workspace"))
            self.branch_pill.set_tone(theme.DIM)
            self.summary_label.setText("")
            return
        name = Path(snap.project).name if snap.project else self.tr("No workspace")
        self.folder_label.set_full(name)
        self.folder_label.setToolTip(snap.project)
        if snap.is_git_repo:
            badge = snap.branch or self.tr("Detached HEAD")
            if snap.head:
                badge = f"{badge} · {snap.head}"
            self.branch_pill.setText(badge)
            self.branch_pill.set_tone(theme.ACCENT)
            w_count = len(snap.working_files)
            wt_count = len(snap.worktrees)
            if w_count or wt_count:
                self.summary_label.setText(
                    self.tr("{} working · {} agent branch(es)").format(w_count, wt_count)
                )
            else:
                self.summary_label.setText(self.tr("Working tree clean"))
        elif not snap.project:
            self.branch_pill.setText(self.tr("No workspace"))
            self.branch_pill.set_tone(theme.DIM)
            self.summary_label.setText("")
        elif not snap.git_available:
            self.branch_pill.setText(self.tr("Git unavailable"))
            self.branch_pill.set_tone(theme.AMBER)
            self.summary_label.setText("")
        else:
            self.branch_pill.setText(self.tr("Plain folder"))
            self.branch_pill.set_tone(theme.MUTED)
            if snap.direct_files:
                self.summary_label.setText(
                    self.tr("{} recent file(s)").format(len(snap.direct_files))
                )
            else:
                self.summary_label.setText("")

    def _render_sections(self) -> None:
        snap = self._snapshot
        w_count = len(snap.working_files) if snap else 0
        wt_count = len(snap.worktrees) if snap else 0
        d_count = len(snap.direct_files) if snap else 0
        self.working_heading.setText(self.tr("Working tree ({})").format(w_count))
        self.worktree_heading.setText(self.tr("Agent branches ({})").format(wt_count))
        self.direct_heading.setText(self.tr("Recent session files ({})").format(d_count))
        # Refresh translated phase labels on existing worktree items without re-triggering diff.
        if (
            snap
            and snap.is_git_repo
            and self.worktree_tree.topLevelItemCount() == len(snap.worktrees)
        ):
            for idx, entry in enumerate(snap.worktrees):
                top = self.worktree_tree.topLevelItem(idx)
                if top is not None:
                    top.setText(0, self._format_worktree_label(entry))

    def _render_plain_guidance(self) -> None:
        snap = self._snapshot
        if snap is None or not snap.project:
            self.guide_title.setText(self.tr("Bind a workspace to inspect changes"))
            self.guide_body.setText(
                self.tr(
                    "Choose a local folder to view file outputs, or bind a Git repository "
                    "to unlock isolated agent worktrees, branch tracking, and inline diff review."
                )
            )
        elif not snap.git_available:
            self.guide_title.setText(self.tr("Git was not detected on this machine"))
            self.guide_body.setText(
                self.tr(
                    "Install Git to enable working-tree status, agent worktree isolation, "
                    "and inline commit diffs. Direct file outputs from this session remain "
                    "listed below."
                )
            )
        else:
            self.guide_title.setText(self.tr("This folder is not a Git repository"))
            self.guide_body.setText(
                self.tr(
                    "Initialize Git in this folder or switch to a Git repository to unlock "
                    "worktree isolation, per-branch reviews, and inline diffs. Recent files "
                    "written in this session appear below."
                )
            )

    def _render_diff_placeholder(self) -> None:
        if self._diff_state == "loading":
            self.diff_view.setPlainText(self.tr("Loading diff…"))
        elif self._diff_state == "empty":
            self.diff_view.setPlainText(
                self.tr("Select a modified file or agent branch to preview its diff.")
            )

    @staticmethod
    def _format_working_label(item: ChangedFile) -> str:
        counts = ""
        if item.added or item.removed:
            parts = []
            if item.added:
                parts.append(f"+{item.added}")
            if item.removed:
                parts.append(f"-{item.removed}")
            counts = f"  ({' '.join(parts)})"
        return f"[{item.status}]  {item.path}{counts}"

    @staticmethod
    def _format_worktree_label(entry: WorktreeEntry) -> str:
        parts = [f"#{entry.number}  {entry.title}", _phase_label(entry)]
        if entry.commit:
            parts.append(entry.commit[:7])
        return "  ·  ".join(parts)

    def _populate_git_lists(self, snapshot: WorkspaceChanges) -> None:
        prev_file = self._selected_file
        prev_is_working = self._selected_is_working
        prev_wt_num = self._selected_entry.number if self._selected_entry else None

        with QSignalBlocker(self.working_list):
            self.working_list.clear()
            for item in snapshot.working_files:
                row = QListWidgetItem(self._format_working_label(item))
                color = _STATUS_COLORS.get(item.status, theme.TEXT2)
                row.setIcon(theme.file_icon(item.path, color, 15))
                row.setForeground(QColor(color))
                row.setToolTip(item.path)
                row.setData(_DATA_ROLE, item)
                self.working_list.addItem(row)
        has_working = bool(snapshot.working_files)
        self.working_list.setVisible(has_working)
        self.working_empty.setVisible(not has_working)

        with QSignalBlocker(self.worktree_tree):
            self.worktree_tree.clear()
            for entry in snapshot.worktrees:
                top = QTreeWidgetItem([self._format_worktree_label(entry)])
                color = _phase_color(entry)
                top.setIcon(0, theme.icon("git-branch", color, 15))
                top.setForeground(0, QColor(theme.TEXT))
                top.setData(0, _DATA_ROLE, ("worktree", entry))
                for path in entry.files:
                    child = QTreeWidgetItem([path])
                    child.setIcon(0, theme.file_icon(path, theme.MUTED, 14))
                    child.setData(0, _DATA_ROLE, ("worktree_file", entry, path))
                    top.addChild(child)
                self.worktree_tree.addTopLevelItem(top)
                top.setExpanded(True)
        has_wt = bool(snapshot.worktrees)
        self.worktree_tree.setVisible(has_wt)
        self.worktree_empty.setVisible(not has_wt)

        self._render_sections()

        # Restore previous selection or auto-select the first meaningful entry.
        if prev_is_working and prev_file:
            for idx in range(self.working_list.count()):
                item = self.working_list.item(idx)
                if item.data(_DATA_ROLE).path == prev_file:
                    self.working_list.setCurrentRow(idx)
                    return
        if prev_wt_num is not None:
            for idx in range(self.worktree_tree.topLevelItemCount()):
                top = self.worktree_tree.topLevelItem(idx)
                _, entry = top.data(0, _DATA_ROLE)
                if entry.number == prev_wt_num:
                    self.worktree_tree.setCurrentItem(top)
                    return
        if self.working_list.count() > 0:
            self.working_list.setCurrentRow(0)
        elif self.worktree_tree.topLevelItemCount() > 0:
            self.worktree_tree.setCurrentItem(self.worktree_tree.topLevelItem(0))
        else:
            self._selected_entry = None
            self._selected_file = ""
            self._selected_is_working = False
            self.diff_title.set_full("")
            self.diff_meta.setText("")
            self.open_file_button.hide()
            self.revert_button.hide()
            self.action_bar.hide()
            self._diff_state = "empty"
            self._render_diff_placeholder()

    def _populate_direct_files(self, snapshot: WorkspaceChanges) -> None:
        self._render_sections()
        prev_file = self._selected_file
        with QSignalBlocker(self.direct_list):
            self.direct_list.clear()
            for path in snapshot.direct_files:
                row = QListWidgetItem(path)
                row.setIcon(theme.file_icon(path, theme.TEXT2, 15))
                row.setToolTip(path)
                row.setData(_DATA_ROLE, path)
                self.direct_list.addItem(row)
        has_direct = bool(snapshot.direct_files)
        self.direct_container.setVisible(has_direct)
        if not has_direct:
            self.direct_preview_title.set_full("")
            self.direct_preview.clear()
            return
        target_row = 0
        if prev_file and prev_file in snapshot.direct_files:
            target_row = snapshot.direct_files.index(prev_file)
        self.direct_list.setCurrentRow(target_row)

    # —— Selection Handlers ——

    def _on_working_selected(self, current: QListWidgetItem | None, _previous=None) -> None:
        if current is None:
            return
        with QSignalBlocker(self.worktree_tree):
            self.worktree_tree.clearSelection()
            self.worktree_tree.setCurrentItem(None)
        changed: ChangedFile = current.data(_DATA_ROLE)
        self._selected_entry = None
        self._selected_file = changed.path
        self._selected_is_working = True
        self.action_bar.hide()
        self.diff_title.set_full(changed.path)
        meta = f"[{changed.status}]"
        if changed.added or changed.removed:
            meta += f"  +{changed.added} -{changed.removed}"
        self.diff_meta.setText(meta)
        self.open_file_button.setVisible(changed.status != "D")
        self.revert_button.setVisible(self._can_revert and changed.path in self._applied_paths)
        self.diff_requested.emit(changed.path, "", "")

    def _on_working_double_clicked(self, item: QListWidgetItem) -> None:
        changed: ChangedFile = item.data(_DATA_ROLE)
        if changed and changed.status != "D":
            self.open_file_requested.emit(changed.path)

    def _on_worktree_selected(self, current: QTreeWidgetItem | None, _previous=None) -> None:
        if current is None:
            return
        with QSignalBlocker(self.working_list):
            self.working_list.clearSelection()
            self.working_list.setCurrentRow(-1)
        payload = current.data(0, _DATA_ROLE)
        if not payload:
            return
        kind = payload[0]
        entry: WorktreeEntry = payload[1]
        file_path = payload[2] if kind == "worktree_file" else ""
        self._selected_entry = entry
        self._selected_file = file_path
        self._selected_is_working = False
        self.revert_button.hide()
        self.open_file_button.setVisible(bool(file_path))

        if file_path:
            self.diff_title.set_full(f"#{entry.number}  {entry.title}  ·  {file_path}")
        else:
            self.diff_title.set_full(f"#{entry.number}  {entry.title}")
        if entry.base and entry.commit:
            self.diff_meta.setText(f"{entry.base[:7]} → {entry.commit[:7]}")
        elif entry.commit:
            self.diff_meta.setText(entry.commit[:7])
        else:
            self.diff_meta.setText(entry.stat or "")

        self._sync_action_bar()

        if entry.commit:
            self.diff_requested.emit(file_path, entry.commit, entry.base or "")
        elif file_path:
            self.diff_requested.emit(file_path, "", "")
        else:
            self._diff_state = "content"
            summary = entry.stat or self.tr("This agent branch has no commit yet.")
            self.diff_view.setPlainText(summary)

    def _on_worktree_double_clicked(self, item: QTreeWidgetItem) -> None:
        payload = item.data(0, _DATA_ROLE)
        if payload and payload[0] == "worktree_file":
            self.open_file_requested.emit(payload[2])

    def _on_direct_selected(self, current: QListWidgetItem | None, _previous=None) -> None:
        if current is None:
            return
        path: str = current.data(_DATA_ROLE)
        self._selected_file = path
        self._selected_entry = None
        self._selected_is_working = False
        self.direct_preview_title.set_full(path)
        self.direct_preview.setPlainText(self.tr("Loading preview…"))
        self.diff_requested.emit(path, "", "")

    def _on_direct_double_clicked(self, item: QListWidgetItem) -> None:
        path = item.data(_DATA_ROLE)
        if path:
            self.open_file_requested.emit(path)

    def _sync_action_bar(self) -> None:
        entry = self._selected_entry
        if entry is None:
            self.action_bar.hide()
            return
        self.action_bar.show()
        self.wt_phase_pill.setText(_phase_label(entry))
        self.wt_phase_pill.set_tone(_phase_color(entry))
        self.wt_approved_pill.setVisible(entry.approved)
        can_start = bool(entry.attempt and not entry.active and not entry.closed)
        self.wt_resume_button.setText(
            self.tr("Approve rework") if entry.phase == "changes" else self.tr("Resume")
        )
        self.wt_resume_button.setVisible(can_start)
        self.wt_review_button.setVisible(
            bool(can_start and entry.commit and entry.phase in {"paused", "blocked"})
        )
        self.wt_pause_button.setVisible(entry.phase in {"working", "reviewing"})
        self.wt_shelve_button.setVisible(
            bool(not entry.active and not entry.closed and entry.phase != "shelved")
        )
        self.wt_board_button.setVisible(self._has_team)

    def _emit_worktree_action(self, action: str) -> None:
        if self._selected_entry is None or self._revision < 0:
            return
        self.action_requested.emit(self._revision, action, [self._selected_entry.number])

    def _open_selected_file(self) -> None:
        if self._selected_file:
            self.open_file_requested.emit(self._selected_file)

    def _revert_selected_file(self) -> None:
        if self._selected_file and self._selected_is_working:
            self.revert_file_requested.emit(self._selected_file)
