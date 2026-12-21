"""CLI 状态板。按当前运行的 CLI 和委派任务展示进度，无流程图依赖。"""

from PySide6.QtCore import QRectF, QSignalBlocker, QSize, Qt, QUrl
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
from shiboken6 import isValid

from ...core.team.git import Branches
from ...core.turn import Turn
from .. import theme
from ..files.diff import patch_html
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
        painter.drawText(
            row, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, item.status_label
        )
        width = row.width() - option.fontMetrics.horizontalAdvance(item.status_label) - 30
        style.setBold(True)
        painter.setFont(style)
        painter.setPen(QColor(theme.TEXT))
        name = self.parent().window().target_label(item.agent)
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
                "等待确认指派"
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
    def __init__(self, window):
        super().__init__()
        self.host = window
        self.key = ""
        self.items = []
        self.repo = None
        self.revision = -1
        box = QVBoxLayout(self)
        box.setContentsMargins(20, 20, 20, 16)
        box.setSpacing(12)
        bar = QHBoxLayout()
        self.heading = QLabel("团队")
        self.heading.setObjectName("Title")
        bar.addWidget(self.heading)
        bar.addStretch()
        self.dispatch = self._button(bar, "任务指派", window.delegate)
        self.copy = self._button(
            bar, "复制集成分支", lambda: QApplication.clipboard().setText(self.repo.branch())
        )
        self.open = self._button(bar, "打开集成目录", lambda: self._open(0))
        box.addLayout(bar)
        self.info = note("")
        box.addWidget(self.info)
        body = QHBoxLayout()
        self.list = QListWidget()
        self.list.setMinimumWidth(224)
        self.list.setObjectName("CLITasks")
        self.list.setItemDelegate(CliRow(self.list))
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.currentRowChanged.connect(self._show)
        body.addWidget(self.list, 3)
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setStyleSheet("QPlainTextEdit { padding: 12px; border-radius: 10px; }")
        body.addWidget(self.details, 4)
        box.addLayout(body, 1)
        self.status = note("")
        box.addWidget(self.status)
        buttons = QHBoxLayout()
        self.folder = self._button(buttons, "成员目录", self._folder)
        self.shelve = self._button(buttons, "搁置", lambda: self._act("shelve"))
        self.diff = self._button(buttons, "查看差异", self._diff)
        self.assign = self._button(buttons, "改派…", self._assign)
        buttons.addStretch()
        self.verify = self._button(buttons, "请总控验收", self._verify)
        self.pause = self._button(buttons, "暂停此项", lambda: self._act("pause"))
        self.review = self._button(buttons, "仅重审", lambda: self._act("review"))
        self.start = self._button(buttons, "授权开发", lambda: self._act("start"))
        self.confirm = self._button(buttons, "查看指派卡", self._proposed)
        self.confirm.setObjectName("Primary")
        box.addLayout(buttons)

    def _proposed(self):
        item = self.items[self.list.currentRow()]
        self.host.show_board(False)
        if self.host._draft().refine:
            self.host.dismiss_brief()
        card = self.host.thread.dispatch_card
        if card and item.number in card.numbers:
            card.choices.setCurrentIndex(card.numbers.index(item.number))
            self.host.thread.jump_latest()

    def _button(self, row, label, fn):
        button = ActionButton(label)
        button.clicked.connect(fn)
        button.setAutoDefault(False)
        row.addWidget(button)
        return button

    def _verify(self):
        head = self.host.run.team.head
        self.host.show_board(False)
        text = (
            f"请只读验收集成分支 {head[:10]}，检查从基线到当前提交的实际差异和跨模块调用。"
            "请用现有工具尝试运行相关测试，分开说明实测、成员自述、阻塞问题与剩余风险，不新增分工。"
        )

        self.host.enqueue(
            Turn(
                kind="team",
                text=text,
                selection=self.host.selection(),
                verify_head=head,
            )
        )

    def _assign(self):
        revision = self.revision
        item = self.items[self.list.currentRow()]
        menu = QMenu(self)
        author = menu.addAction("更换执行成员")
        reviewer = menu.addAction("更换 Reviewer")
        reviewer.setVisible(item.spec.mode == "write")
        action = menu.exec(self.assign.mapToGlobal(self.assign.rect().bottomLeft()))
        menu.deleteLater()
        if action not in (author, reviewer):
            return
        backends = self.host.usable_backends()
        if not backends:
            self.status.setText("请先添加可用的本机 Agent")
            return
        old = item.author if action == author else item.reviewer
        target = self.host._pick_target(backends, old, retry=True)
        if target:
            self.host.control_team(
                revision,
                "author" if action == author else "reviewer",
                [item.number],
                self,
                target,
            )

    def _diff(self):
        item = self.items[self.list.currentRow()]
        request = self.host.bridge.team_patch(self.key, item.number, item.commit)
        self.diff.setEnabled(False)

        def loaded(ok, text):
            if not isValid(self):
                return
            self.diff.setEnabled(True)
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

        self.host.requests[request] = loaded

    def _open(self, number):
        path = self.repo.folder(number)
        if not path.is_dir() or not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
            self.status.setText("暂时没有可打开的工作树")

    def _folder(self):
        if self.list.currentRow() >= 0:
            self._open(self.items[self.list.currentRow()].number)

    def refresh(self):
        run = self.host.run
        if not run or not run.team:
            return
        team = run.team
        pending = self.host.pending.get(run.id)
        stage = pending.stage if pending else ""
        current = (run.id, team.revision, stage, tuple(i.activity for i in team.work))
        if current == getattr(self, "last", None):
            return
        self.last = current
        row = self.list.currentRow() if self.key == run.id else -1
        self.key = run.id
        self.revision = team.revision
        self.repo = Branches(run.job.project, self.key) if run.job.project else None
        self.items = team.work
        busy = sum(w.active for w in self.items)
        waiting = sum(w.phase == "proposed" for w in self.items)
        self.heading.setText(f"{busy} 项执行中    {waiting} 项待确认")
        lead = self.host.target_label(run.job.controller)
        self.info.setText(f"总控   ·   {lead}     {stage or '等待你的指令'}")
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
                    f"{item.agent.provider} {item.spec.title} {item.status_label}",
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
        i = self.list.currentRow()
        item = self.items[i] if i >= 0 else None
        can_start = bool(item and item.attempt and not item.active and not item.closed)
        self.start.setVisible(can_start)
        self.shelve.setVisible(
            bool(item and not item.active and not item.closed and item.phase != "shelved")
        )
        self.assign.setVisible(can_start)
        self.folder.setVisible(bool(item and item.attempt and item.spec.mode == "write"))
        self.diff.setVisible(bool(item and item.commit))
        self.pause.setVisible(bool(item and item.phase in {"working", "reviewing"}))
        self.review.setVisible(
            bool(can_start and item.commit and item.phase in {"paused", "blocked"})
        )
        self.confirm.setVisible(bool(item and item.phase == "proposed"))
        if not item:
            self.details.setPlainText(
                "还没有委派任务。\n\n在对话里点名一个 CLI，或点上方「任务指派」写下需求。"
            )
            self.status.clear()
            return
        self.start.setText("授权返工" if item.phase == "changes" else "继续执行")
        write = item.spec.mode == "write"
        blocks = [
            f"#{item.number}  {item.spec.title}",
            f"执行    {identity(item.author)}    ·    " + ("分支开发" if write else "只读分析"),
            item.spec.goal,
            "验收条件\n" + item.spec.acceptance,
        ]
        if write:
            blocks.append("提交范围\n" + "\n".join(item.spec.paths))
            blocks.append("独立评审    " + identity(item.reviewer))
            if item.base and self.repo:
                blocks.append(f"{self.repo.branch(item.number)}   ·   基线 {item.base[:8]}")
        for label, value in (
            ("提交", item.commit),
            ("改动", item.stat),
            ("成员自述" if write else "交付结果", item.report),
        ):
            if value:
                blocks.append(label + "\n" + value)
        if item.handoffs:
            blocks.append("移交记录\n" + "\n".join(item.handoffs))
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
                "原分支保持不变，交付在独立集成分支上。"
                if item.phase == "done"
                else "可随时切回对话，其他任务会继续运行。"
            )
        )

    def _act(self, action):
        item = self.items[self.list.currentRow()]
        revision = self.revision
        if action == "start":
            info = (
                f"#{item.number} {item.spec.title}\n{identity(item.author)}\n{item.spec.goal}"
            )
            if item.spec.mode == "write":
                info += f"\n范围 · {', '.join(item.spec.paths)}\n允许修改独立工作树并运行测试，由 {identity(item.reviewer)} 评审后集成。"
            else:
                info += "\n只读分析，不修改文件。"
            if (
                QMessageBox.question(self, "确认继续执行", info)
                != QMessageBox.StandardButton.Yes
            ):
                return
        if self.key == self.host.run_id:
            self.host.control_team(revision, action, [item.number], self)
