"""对话里的任务进度。默认呈现当前动作，按需查看所有分支。"""

from PySide6.QtCore import QCoreApplication, Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout

from ...core.progress import Progress
from ...core.results import outputs
from ...core.sessions.models import Run
from .. import theme
from ..widgets.common import Dot, Elided, elapsed
from ..widgets.motion import ActionButton
from .answers import FinalAnswers


class StepLine(ActionButton):
    def __init__(self, key):
        super().__init__()
        self.key = key
        self.setObjectName("StepLine")
        self.setMinimumHeight(34)
        row = QHBoxLayout(self)
        row.setContentsMargins(6, 3, 9, 3)
        row.setSpacing(6)
        self.state = QLabel()
        self.state.setObjectName("Muted")
        self.title = Elided()
        self.title.setObjectName("StepName")
        self.detail = Elided()
        self.detail.setObjectName("Muted")
        self.stamp = QLabel()
        self.stamp.setObjectName("Dim")
        for widget, stretch in (
            (self.state, 0),
            (self.title, 4),
            (self.detail, 6),
            (self.stamp, 0),
        ):
            widget.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            row.addWidget(widget, stretch)

    def refresh(self, step):
        state = step.state
        text = QCoreApplication.translate("labels", theme.STATE_LABELS[state])
        detail = step.source
        if state == "waiting":
            if step.reason == "原生执行确认":
                text = self.tr("Awaiting approval")
                detail = self.tr("Requests to run in the project")
            elif step.question:
                text, detail = self.tr("Awaiting an answer"), step.question
            else:
                text, detail = (
                    self.tr("Awaiting confirmation"),
                    (step.report.summary or step.source),
                )
        elif step.error:
            detail = step.error
        elif state == "running":
            detail = step.activity or step.source
        elif step.report.summary:
            detail = step.report.summary
        self.state.setText(text)
        color = theme.STATE_COLORS.get(state, theme.MUTED)
        self.state.setStyleSheet(f"color:{color};font-size:12px;")
        self.title.set_full(step.title)
        self.detail.set_full(" ".join(detail.split())[:180])
        self.stamp.setText(elapsed(step.started, step.finished))
        self.setAccessibleName(f"{step.title} · {text}")
        self.setToolTip(f"{step.title} · {step.source}\n{detail[:400]}")


class StatusCard(QFrame):
    open_requested = Signal(str)
    compare_requested = Signal()
    delivery_requested = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("ThreadCard")
        self.dot = Dot()
        self.title = Elided()
        self.title.setObjectName("CardTitle")
        self.message = QLabel()
        self.message.setWordWrap(True)
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setObjectName("Muted")
        self.key = ""
        self.button = ActionButton()
        self.compare = ActionButton(self.tr("Compare"))
        self.compare.setObjectName("Tool")
        self.compare.setToolTip(self.tr("Read the results side by side; export a report here"))
        self.compare.clicked.connect(self.compare_requested)
        self.answers = FinalAnswers()
        self.button.clicked.connect(
            lambda: self.open_requested.emit(self.answers.key or self.key)
        )
        row = QHBoxLayout()
        row.setSpacing(6)
        for widget in (self.dot, self.title, self.compare, self.button):
            row.addWidget(widget, 1 if widget is self.title else 0)
        box = QVBoxLayout(self)
        box.setContentsMargins(12, 10, 14, 12)
        box.setSpacing(6)
        box.addLayout(row)
        box.addWidget(self.message)
        box.addWidget(self.answers)
        self.rows = QVBoxLayout()
        self.rows.setSpacing(2)
        box.addLayout(self.rows)
        foot = QHBoxLayout()
        foot.setSpacing(4)
        self.toggle = ActionButton()
        self.toggle.setObjectName("Tool")
        self.toggle.setCheckable(True)
        self.toggle.toggled.connect(self._list)
        self.stats = Elided()
        self.stats.setObjectName("Dim")
        self.delivery = ActionButton(self.tr("Export deliverables"))
        self.delivery.setObjectName("Tool")
        self.delivery.setToolTip(self.tr("Choose which answers and file snapshots to export"))
        theme.set_icon(self.delivery, "download", theme.ACCENT, 15)
        self.delivery.clicked.connect(self.delivery_requested)
        foot.addWidget(self.toggle)
        foot.addWidget(self.stats, 1)
        foot.addWidget(self.delivery)
        box.addLayout(foot)
        self.lines = {}
        self.run = None

    def refresh(self, run: Run):
        self.run = run
        p = self.progress = Progress.of(run)
        self.key = p.focus(run)
        step = run.steps.get(self.key)
        self.dot.set_state(run.status)
        title = QCoreApplication.translate(
            "labels", theme.RUN_LABELS.get(run.status, run.status)
        )
        text = ""
        label = self.tr("View details")
        results = ()
        if run.status == "running":
            title = self.tr("Running") if p.running else self.tr("Wrapping up")
            title += f"   {len(p.finished) + len(p.skipped)} / {len(p.order)}"
            if p.running:
                text = ", ".join(run.steps[k].title for k in p.running)
                if len(p.running) == 1 and step.activity:
                    text += " · " + step.activity[:120]
        elif p.failed:
            title = self.tr("{} failed").format(step.title)
            text = step.error[:300]
            label = self.tr("Review and retry")
        elif p.waiting:
            title = step.title
            text = step.question or (
                self.tr("Approve running in your project")
                if step.reason == "原生执行确认"
                else self.tr("Review this node's output, then decide whether to continue.")
            )
            label = (
                self.tr("Answer the question")
                if step.question
                else self.tr("Review and confirm")
            )
        elif run.status == "completed" and step:
            results = p.final_outputs if run.job.flow else ()
            if not results:
                text = step.report.summary or step.text
            elif len(results) == 1 and run.chat and run.chat[-1].role == "controller":
                # 总控已逐字转述时，避免在相邻位置排版相同长文。
                if run.chat[-1].text.strip() == step.text.strip():
                    results = ()
            label = self.tr("View output")
            if run.applied:
                title += self.tr("   ·   {} files modified").format(
                    len({c.path for c in run.applied})
                )
        if len(p.attention) > 1 or (p.attention and run.status == "running"):
            title += self.tr("   ·   {} items need attention").format(len(p.attention))
        style = "Primary" if p.attention and run.status != "running" else "Tool"
        if self.button.objectName() != style:
            self.button.setObjectName(style)
            theme.repolish(self.button)
        self.button.setVisible(bool(self.key and run.job.flow))
        self.compare.setVisible(run.status != "running" and len(outputs(run)) >= 2)
        self.button.setText(label)
        self.title.set_full(title)
        self.answers.refresh(run, results)
        self.message.setText(text[:360] + ("…" if len(text) > 360 else ""))
        self.message.setVisible(bool(text))
        self.delivery.setVisible(
            run.status == "completed"
            and bool(run.applied or p.final_outputs)
            and bool(run.job.flow)
        )
        self._list()

    def _list(self):
        p = self.progress
        expanded = self.toggle.isChecked()
        keys = tuple(k for k in p.order if k in self.run.steps)
        self.toggle.setVisible(bool(keys and self.run.job.flow))
        self.toggle.setText(
            self.tr("Collapse steps")
            if expanded
            else self.tr("View steps · {}").format(len(keys))
        )
        # 保留正在操作的控件，刷新日志不会把鼠标下的按钮替换掉。
        if expanded:
            visible = keys
        elif self.run.status == "running":
            visible = p.attention + (p.running if len(p.running) > 1 else ())
        else:
            visible = p.attention[1:]
        if not self.run.job.flow:
            visible = ()
        for key in tuple(self.lines):
            if key not in visible:
                line = self.lines.pop(key)
                self.rows.removeWidget(line)
                line.hide()
                line.deleteLater()
        for i, key in enumerate(visible):
            if key not in self.lines:
                line = StepLine(key)
                line.clicked.connect(lambda _=False, node=key: self.open_requested.emit(node))
                self.lines[key] = line
            line = self.lines[key]
            if self.rows.indexOf(line) != i:
                self.rows.insertWidget(i, line)
            line.refresh(self.run.steps[key])
        stats = []
        if p.skipped:
            stats.append(self.tr("{} skipped or closed").format(len(p.skipped)))
        if self.run.tokens:
            stats.append(f"{self.run.tokens:,} tokens")
        self.stats.set_full("  ·  ".join(stats))

    def tick(self):
        for key in self.progress.running:
            if line := self.lines.get(key):
                line.stamp.setText(elapsed(self.run.steps[key].started, None))
