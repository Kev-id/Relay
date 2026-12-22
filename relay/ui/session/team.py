"""CLI 状态板。按当前运行的 CLI 和委派任务展示进度，无流程图依赖。"""

from PySide6.QtCore import QRectF, QSignalBlocker, QSize, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QPainter
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QStyle,
    QStyledItemDelegate,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from ...core.team.git import Branches
from .. import theme
from ..files.diff import patch_html
from ..labels import work_label
from ..widgets.motion import ActionButton


def note(text):
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    label.setObjectName("Muted")
    return label


def identity(target):
    return " · ".join(filter(None, [target.provider, target.model, target.reasoning]))


class CliRow(QStyledItemDelegate):
    """每条委派只绘制当前执行者、任务和最新活动，不为日志逐行创建控件。"""

    def __init__(self, parent, label):
        super().__init__(parent)
        self.label = label

    def sizeHint(self, option, index):
        return QSize(210, option.fontMetrics.height() * 3 + 36)

    def paint(self, painter, option, index):
        item = index.data(Qt.ItemDataRole.UserRole)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        rect = option.rect.adjusted(0, 1, -3, -5)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#e2f3ef" if selected else "#f5f8fa"))
        painter.drawRoundedRect(QRectF(rect), 10, 10)
        color = (
            theme.ACCENT
            if item.active or item.closed
            else theme.RED
            if item.phase in {"blocked", "changes"}
            else theme.MUTED
        )
        painter.setBrush(QColor(color))
        painter.drawEllipse(rect.left() + 13, rect.top() + 16, 8, 8)
        style = option.font
        height = option.fontMetrics.height()
        row = rect.adjusted(13, 10, -12, 0)
        row.setHeight(height)
        painter.setPen(QColor(color))
        status = work_label(item)
        painter.drawText(
            row, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, status
        )
        width = row.width() - option.fontMetrics.horizontalAdvance(status) - 30
        style.setBold(True)
        painter.setFont(style)
        painter.setPen(QColor(theme.TEXT))
        name = self.label(item.agent)
        painter.drawText(
            row.adjusted(16, 0, 0, 0),
            Qt.AlignmentFlag.AlignVCenter,
            painter.fontMetrics().elidedText(name, Qt.TextElideMode.ElideRight, max(10, width)),
        )
        style.setBold(False)
        painter.setFont(style)
        info = (
            item.activity
            or item.error
            or (
                self.tr("Waiting for assignment confirmation")
                if item.phase == "proposed"
                else item.report or item.spec.acceptance
            )
        )
        for i, value in enumerate(
            [f"#{item.number}  {item.spec.title}", info.splitlines()[0] if info else ""], 1
        ):
            row.translate(0, height + 4)
            painter.setPen(QColor(theme.TEXT2 if i == 1 else theme.MUTED))
            painter.drawText(
                row,
                Qt.AlignmentFlag.AlignVCenter,
                painter.fontMetrics().elidedText(
                    value, Qt.TextElideMode.ElideRight, row.width()
                ),
            )
        painter.restore()


class TeamBoard(QWidget):
    dispatch_requested = Signal()
    proposal_requested = Signal(str, int)
    verification_requested = Signal(str, str, str)
    reassignment_requested = Signal(str, int, object, bool)
    patch_requested = Signal(str, object)
    patch_cancelled = Signal()
    action_requested = Signal(str, int, str, int)
    refresh_requested = Signal()

    def __init__(self, target_label):
        super().__init__()
        self.head = ""
        self.last = None
        self.key = ""
        self.items = []
        self.repo = None
        self.revision = -1
        self._patch_loading: tuple[str, int, str] | None = None
        box = QVBoxLayout(self)
        box.setContentsMargins(20, 20, 20, 16)
        box.setSpacing(12)
        bar = QHBoxLayout()
        self.heading = QLabel()
        self.heading.setObjectName("Title")
        bar.addWidget(self.heading)
        bar.addStretch()
        self.dispatch = self._button(bar, self.tr("Assign task"), self.dispatch_requested.emit)
        self.copy = self._button(
            bar,
            self.tr("Copy integration branch"),
            lambda: QApplication.clipboard().setText(self.repo.branch()),
        )
        self.open = self._button(bar, self.tr("Open integration folder"), lambda: self._open(0))
        box.addLayout(bar)
        self.info = note("")
        box.addWidget(self.info)
        body = QHBoxLayout()
        self.list = QListWidget()
        self.list.setMinimumWidth(224)
        self.list.setObjectName("CLITasks")
        self.list.setItemDelegate(CliRow(self.list, target_label))
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.currentRowChanged.connect(self._row_changed)
        body.addWidget(self.list, 3)
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setStyleSheet("QPlainTextEdit { padding: 12px; border-radius: 10px; }")
        body.addWidget(self.details, 4)
        box.addLayout(body, 1)
        self.status = note("")
        box.addWidget(self.status)
        buttons = QHBoxLayout()
        self.folder = self._button(buttons, self.tr("Member folders"), self._folder)
        self.shelve = self._button(buttons, self.tr("Shelve"), lambda: self._act("shelve"))
        self.diff = self._button(buttons, self.tr("View diff"), self._diff)
        self.assign = self._button(buttons, self.tr("Reassign…"), self._assign)
        buttons.addStretch()
        self.verify = self._button(
            buttons, self.tr("Ask the lead agent to verify"), self._verify
        )
        self.pause = self._button(
            buttons, self.tr("Pause this item"), lambda: self._act("pause")
        )
        self.review = self._button(
            buttons, self.tr("Re-review only"), lambda: self._act("review")
        )
        self.start = self._button(
            buttons, self.tr("Approve development"), lambda: self._act("start")
        )
        self.confirm = self._button(
            buttons, self.tr("Show the assignment card"), self._proposed
        )
        self.confirm.setObjectName("Primary")
        box.addLayout(buttons)
        self.retranslate()
        from ... import i18n

        i18n.bind(self)

    def retranslate(self):
        self.dispatch.setText(self.tr("Assign task"))
        self.copy.setText(self.tr("Copy integration branch"))
        self.open.setText(self.tr("Open integration folder"))
        self.folder.setText(self.tr("Member folders"))
        self.shelve.setText(self.tr("Shelve"))
        self.diff.setText(self.tr("View diff"))
        self.assign.setText(self.tr("Reassign…"))
        self.verify.setText(self.tr("Ask the lead agent to verify"))
        self.pause.setText(self.tr("Pause this item"))
        self.review.setText(self.tr("Re-review only"))
        self.start.setText(self.tr("Approve development"))
        self.confirm.setText(self.tr("Show the assignment card"))
        self.heading.setText(self.tr("Team"))
        self.last = None
        if self.isVisible():
            self.refresh_requested.emit()

    def _proposed(self):
        item = self.items[self.list.currentRow()]
        self.proposal_requested.emit(self.key, item.number)

    def _button(self, row, label, fn):
        button = ActionButton(label)
        button.clicked.connect(fn)
        button.setAutoDefault(False)
        row.addWidget(button)
        return button

    def _verify(self):
        head = self.head
        if not head:
            return
        text = self.tr(
            "Verify the integration branch {} read-only: check the actual diff from the "
            "baseline to the current commit and the cross-module calls. Try running the "
            "relevant tests with the available tools, and report measured results, member "
            "self-reports, blockers and remaining risks separately. Do not add new "
            "assignments."
        ).format(head[:10])

        self.verification_requested.emit(self.key, head, text)

    def _assign(self):
        owner = self.key
        revision = self.revision
        item = self.items[self.list.currentRow()]
        menu = QMenu(self)
        author = menu.addAction(self.tr("Change the executing member"))
        reviewer = menu.addAction(self.tr("Change the reviewer"))
        reviewer.setVisible(item.spec.mode == "write")
        action = menu.exec(self.assign.mapToGlobal(self.assign.rect().bottomLeft()))
        menu.deleteLater()
        if action not in (author, reviewer):
            return
        self.reassignment_requested.emit(owner, revision, item, action == author)

    def current_item(self):
        row = self.list.currentRow()
        return self.items[row] if 0 <= row < len(self.items) else None

    def selected_patch(self) -> tuple[str, int, str] | None:
        item = self.current_item()
        if not self.isVisible() or not self.key or not item or not item.commit:
            return None
        return (self.key, item.number, item.commit)

    def set_patch_loading(self, target: tuple[str, int, str] | None) -> None:
        self._patch_loading = target
        self._sync_diff_button()

    def _sync_diff_button(self) -> None:
        item = self.current_item()
        has_commit = bool(item and item.commit)
        self.diff.setVisible(has_commit)
        loading = has_commit and self._patch_loading == (self.key, item.number, item.commit)
        self.diff.setEnabled(has_commit and not loading)

    def _row_changed(self):
        self._show()
        if self._patch_loading and self.selected_patch() != self._patch_loading:
            self.patch_cancelled.emit()

    def hideEvent(self, event):
        super().hideEvent(event)
        if not event.spontaneous():
            self.patch_cancelled.emit()

    def _diff(self):
        item = self.current_item()
        if not item or not item.commit:
            return
        self.patch_requested.emit(self.key, item)

    def show_patch(self, item, ok, text):
        if not self.isVisible():
            return
        if not ok:
            self.status.setText(str(text))
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(
            f"#{item.number}  {item.spec.title}  ·  {item.base[:8]} → {item.commit[:8]}"
        )
        dialog.resize(860, 580)
        view = QTextBrowser()
        view.setHtml(patch_html(text))
        QVBoxLayout(dialog).addWidget(view)
        dialog.exec()
        dialog.deleteLater()

    def _open(self, number):
        path = self.repo.folder(number)
        if not path.is_dir() or not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
            self.status.setText(self.tr("No work tree to open right now"))

    def _folder(self):
        if self.list.currentRow() >= 0:
            self._open(self.items[self.list.currentRow()].number)

    def set_run(self, run, lead: str, stage: str):
        team = run.team
        current = (
            run.id,
            team.revision,
            lead,
            stage,
            tuple((i.number, i.commit, i.phase, i.activity) for i in team.work),
        )
        if current == getattr(self, "last", None):
            return
        self.last = current
        row = self.list.currentRow() if self.key == run.id else -1
        if row >= len(team.work):
            row = -1
        self.key = run.id
        self.head = team.head
        self.revision = team.revision
        self.repo = Branches(run.job.project, self.key) if run.job.project else None
        self.items = team.work
        busy = sum(w.active for w in self.items)
        waiting = sum(w.phase == "proposed" for w in self.items)
        self.heading.setText(
            self.tr("{} running    {} awaiting confirmation").format(busy, waiting)
        )
        self.info.setText(
            self.tr("Lead agent   ·   {}     {}").format(
                lead, stage or self.tr("Waiting for your instruction")
            )
        )
        self.copy.setVisible(bool(team.head))
        self.open.setVisible(bool(team.head))
        self.verify.setVisible(bool(team.head and team.head != team.base and not team.busy))
        with QSignalBlocker(self.list):
            while self.list.count() > len(self.items):
                self.list.takeItem(self.list.count() - 1)
            for i, item in enumerate(self.items):
                entry = self.list.item(i) or QListWidgetItem(self.list)
                entry.setData(Qt.ItemDataRole.UserRole, item)
                entry.setData(
                    Qt.ItemDataRole.AccessibleTextRole,
                    f"{item.agent.provider} {item.spec.title} {work_label(item)}",
                )
                entry.setToolTip(item.activity or item.spec.goal)
            if row < 0:
                row = next(
                    (i for i, w in enumerate(self.items) if w.active or w.phase == "proposed"),
                    0,
                )
            self.list.setCurrentRow(row)
        self._show()

    def _show(self):
        item = self.current_item()
        can_start = bool(item and item.attempt and not item.active and not item.closed)
        self.start.setVisible(can_start)
        self.shelve.setVisible(
            bool(item and not item.active and not item.closed and item.phase != "shelved")
        )
        self.assign.setVisible(can_start)
        self.folder.setVisible(bool(item and item.attempt and item.spec.mode == "write"))
        self._sync_diff_button()
        self.pause.setVisible(bool(item and item.phase in {"working", "reviewing"}))
        self.review.setVisible(
            bool(can_start and item.commit and item.phase in {"paused", "blocked"})
        )
        self.confirm.setVisible(bool(item and item.phase == "proposed"))
        if not item:
            self.details.setPlainText(
                self.tr(
                    "No delegated tasks yet.\n\nName a CLI in the chat, or click "
                    "Assign task above and describe the work."
                )
            )
            self.status.clear()
            return
        self.start.setText(
            self.tr("Approve rework") if item.phase == "changes" else self.tr("Resume")
        )
        write = item.spec.mode == "write"
        blocks = [
            f"#{item.number}  {item.spec.title}",
            self.tr("Executor    {}    ·    {}").format(
                identity(item.author),
                self.tr("Branch development") if write else self.tr("Read-only"),
            ),
            item.spec.goal,
            self.tr("Acceptance criteria") + "\n" + item.spec.acceptance,
        ]
        if write:
            blocks.append(self.tr("Commit scope") + "\n" + "\n".join(item.spec.paths))
            blocks.append(self.tr("Independent review    {}").format(identity(item.reviewer)))
            if item.base and self.repo:
                blocks.append(
                    self.tr("{}   ·   base {}").format(
                        self.repo.branch(item.number), item.base[:8]
                    )
                )
        for label, value in (
            (self.tr("Commit"), item.commit),
            (self.tr("Changes"), item.stat),
            (self.tr("Member's report") if write else self.tr("Delivered result"), item.report),
        ):
            if value:
                blocks.append(label + "\n" + value)
        if item.handoffs:
            blocks.append(self.tr("Handoffs") + "\n" + "\n".join(item.handoffs))
        for review in item.reviews:
            blocks.append(
                f"Reviewer · {review.commit[:8]} · {review.decision}\n{review.evidence}"
            )
        if item.error:
            blocks.append(item.error)
        content = "\n\n".join(blocks)
        if self.details.toPlainText() != content:
            self.details.setPlainText(content)
        self.status.setText(
            item.activity
            or (
                self.tr(
                    "The original branch is untouched; delivery lands on a separate "
                    "integration branch."
                )
                if item.phase == "done"
                else self.tr("Switch back to the chat anytime; other tasks keep running.")
            )
        )

    def _act(self, action):
        item = self.current_item()
        if not item:
            return
        owner = self.key
        revision = self.revision
        if action == "start":
            info = (
                f"#{item.number} {item.spec.title}\n{identity(item.author)}\n{item.spec.goal}"
            )
            if item.spec.mode == "write":
                info += self.tr(
                    "\nScope · {paths}\nMay edit a separate work tree and run tests; "
                    "{reviewer} reviews before it is integrated."
                ).format(paths=", ".join(item.spec.paths), reviewer=identity(item.reviewer))
            else:
                info += self.tr("\nRead-only analysis; no files are modified.")
            if (
                QMessageBox.question(self, self.tr("Confirm to continue"), info)
                != QMessageBox.StandardButton.Yes
            ):
                return
            if (
                self.key != owner
                or self.revision != revision
                or self.current_item() is not item
            ):
                return
        self.action_requested.emit(owner, revision, action, item.number)
