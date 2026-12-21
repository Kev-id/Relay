"""对话里的任务进度。默认呈现当前动作，按需查看所有分支。"""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout

from ...core.progress import Progress
from ...core.results import outputs
from ...core.state import Run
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
        text = theme.STATE_LABELS[state]
        detail = step.source
        if state == "waiting":
            if step.reason == "原生执行确认":
                text, detail = "待授权", "请求在项目中执行"
            elif step.question:
                text, detail = "待回答", step.question
            else:
                text, detail = "待确认", step.report.summary or step.source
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
        self.compare = ActionButton("对照")
        self.compare.setObjectName("Tool")
        self.compare.setToolTip("并排阅读结果，也可导出报告")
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
        self.delivery = ActionButton("导出交付包")
        self.delivery.setObjectName("Tool")
        self.delivery.setToolTip("选择要导出的答案与文件快照")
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
        title = theme.RUN_LABELS.get(run.status, run.status)
        text = ""
        label = "查看详情"
        results = ()
        if run.status == "running":
            title = "正在执行" if p.running else "正在汇总进度"
            title += f"   {len(p.finished) + len(p.skipped)} / {len(p.order)}"
            if p.running:
                text = "、".join(run.steps[k].title for k in p.running)
                if len(p.running) == 1 and step.activity:
                    text += " · " + step.activity[:120]
        elif p.failed:
            title = step.title + "执行失败"
            text = step.error[:300]
            label = "查看并重试"
        elif p.waiting:
            title = step.title
            text = step.question or (
                "需要你授权在项目中执行"
                if step.reason == "原生执行确认"
                else "请检查这个节点的输出，再决定是否继续。"
            )
            label = "回答问题" if step.question else "查看并确认"
        elif run.status == "completed" and step:
            results = p.final_outputs if run.job.flow else ()
            if not results:
                text = step.report.summary or step.text
            elif len(results) == 1 and run.chat and run.chat[-1].role == "controller":
                # 总控已逐字转述时，避免在相邻位置排版相同长文。
                if run.chat[-1].text.strip() == step.text.strip():
                    results = ()
            label = "查看输出"
            if run.applied:
                title += f"   ·   已修改 {len({c.path for c in run.applied})} 个文件"
        if len(p.attention) > 1 or (p.attention and run.status == "running"):
            title += f"   ·   {len(p.attention)} 项待处理"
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
        self.toggle.setText("收起步骤" if expanded else f"查看步骤 · {len(keys)}")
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
            stats.append(f"{len(p.skipped)} 跳过或关闭")
        if self.run.tokens:
            stats.append(f"{self.run.tokens:,} tokens")
        self.stats.set_full("  ·  ".join(stats))

    def tick(self):
        for key in self.progress.running:
            if line := self.lines.get(key):
                line.stamp.setText(elapsed(self.run.steps[key].started, None))
