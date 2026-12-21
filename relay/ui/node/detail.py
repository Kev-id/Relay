"""节点全屏详情：输出、汇报、日志、请求与改动。"""

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ...core.blueprint import Node
from ...core.state import Run, Step
from .. import theme
from ..files import ChangeList
from ..widgets.common import Pill, divider, elapsed
from ..widgets.markdown import Markdown


class NodeDetailPage(QWidget):
    """全屏详情：输出、汇报、日志、请求与改动。"""

    back_requested = Signal()
    open_change = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.run: Run | None = None
        self.node_id = ""
        self.key = None
        back = QPushButton()
        back.setObjectName("Ghost")
        back.setToolTip("返回会话")
        theme.set_icon(back, "arrow-left", theme.TEXT2, 16)
        back.clicked.connect(self.back_requested)
        self.title = QLabel("")
        self.title.setObjectName("Title")
        self.state = Pill("未选择", theme.DIM)
        self.meta = QLabel()
        self.meta.setStyleSheet(f"color: {theme.MUTED}; font-size: {theme.SMALL}px;")
        head = QHBoxLayout()
        head.setContentsMargins(20, 14, 20, 6)
        head.setSpacing(10)
        head.addWidget(back)
        head.addWidget(self.title)
        head.addWidget(self.state)
        head.addStretch(1)
        head.addWidget(self.meta)

        self.output = Markdown()
        self.report = Markdown()
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setFont(theme.mono_font(12))
        self.log.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.changes = ChangeList()
        self.changes.open_diff.connect(self.open_change)
        self.request = QPlainTextEdit()
        self.request.setReadOnly(True)
        self.request.setFont(theme.mono_font(12))
        self.request.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)

        self.tabs = QTabWidget()
        self.tabs.addTab(self.output, theme.icon("file-text", theme.MUTED, 15), "输出")
        self.tabs.addTab(self.report, theme.icon("list-checks", theme.MUTED, 15), "汇报")
        self.tabs.addTab(self.log, theme.icon("file-terminal", theme.MUTED, 15), "日志")
        self.tabs.addTab(self.changes, theme.icon("git-branch", theme.MUTED, 15), "改动")
        self.tabs.addTab(self.request, theme.icon("file-code", theme.MUTED, 15), "请求")
        self.tabs.setDocumentMode(True)
        self.copy = QPushButton("复制输出")
        self.copy.setObjectName("Ghost")
        theme.set_icon(self.copy, "copy", theme.TEXT2, 15)
        self.copy.clicked.connect(self._copy)
        self.tabs.setCornerWidget(self.copy, Qt.Corner.TopRightCorner)

        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        box.addLayout(head)
        box.addWidget(divider())
        box.addWidget(self.tabs, 1)
        self.clear()

    def clear(self):
        self.run = None
        self.node_id = ""
        self.key = None
        self.title.setText("")
        self.state.setText("未选择")
        self.state.set_tone(theme.DIM)
        self.meta.setText("")
        self.output.show_text("")
        self.report.show_text("")
        self.log.setPlainText("")
        self.request.setPlainText("")
        self.changes.set_changes([])

    def set_run(self, run: Run | None, node_id: str = ""):
        if run is None:
            self.clear()
            return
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
        self.run = run
        self.node_id = node_id
        step = run.steps.get(node_id)
        state = step.state if step else "idle"
        self.title.setText(node.name)
        self.state.setText(theme.STATE_LABELS.get(state, state))
        self.state.set_tone(theme.STATE_COLORS.get(state, theme.DIM))
        self.meta.setText(self._meta(node, step))
        key = (
            run.id,
            node_id,
            state,
            step.text if step else "",
            tuple(step.log) if step else (),
            step.activity if step else "",
            len(step.changes) if step else 0,
            step.attempt if step else 0,
        )
        if key == self.key:
            return
        self.key = key
        self.output.show_text(self._output(step))
        self.report.show_text(self._report(step))
        self.log.setPlainText("\n".join(step.log[-600:]) if step else "尚未运行")
        QTimer.singleShot(
            0,
            lambda: self.log.verticalScrollBar().setValue(
                self.log.verticalScrollBar().maximum()
            ),
        )
        self.changes.set_changes(step.changes if step else [])
        self.request.setPlainText(self._request(node, step))

    def _meta(self, node: Node, step: Step | None) -> str:
        service = node.target.provider
        if node.target.model and node.target.model != service:
            service += " · " + node.target.model
        parts = [service, theme.MODE_LABELS[node.mode]]
        if step:
            parts.append(f"第 {step.attempt} 次")
            parts.append(elapsed(step.started, step.finished))
            if step.tokens:
                parts.append(f"{step.tokens:,} tokens")
        return "  ·  ".join(parts)

    def _output(self, step: Step | None) -> str:
        if step is None:
            return ""
        if step.state == "failed":
            return f"**失败**\n\n{step.error}"
        if step.state == "running" and not step.text:
            return "**运行中**\n\n" + (step.activity or "处理中…")
        if step.state == "skipped":
            return step.reason or "已跳过"
        if step.state == "closed":
            return "已关闭" + (f"\n\n{step.reason}" if step.reason else "")
        body = step.text or ""
        if step.state == "waiting" and step.question:
            return f"**等待回答**\n\n{step.question}\n\n---\n\n{body}"
        return body

    def _report(self, step: Step | None) -> str:
        if step is None:
            return ""
        report = step.report
        if not report.model_dump(exclude_defaults=True):
            return ""
        parts = [report.summary or ""]
        for title, values in (
            ("核查记录 · Agent 提供", [check.describe() for check in report.checks]),
            ("关键决定", report.decisions),
            ("文件", report.files),
            ("风险", report.risks),
            ("建议", report.suggestions),
        ):
            if values:
                parts.append(
                    f"**{title}**\n" + "\n".join(f"- {value}" for value in values[:20])
                )
        return "\n\n".join(filter(None, parts))

    def _request(self, node: Node, step: Step | None) -> str:
        if step is None:
            return ""
        return (
            "系统提示\n"
            + "-" * 40
            + "\n"
            + step.prompt
            + "\n\n实际输入\n"
            + "-" * 40
            + "\n"
            + step.context
        )

    def _copy(self):
        if not self.run or not self.node_id:
            return
        step = self.run.steps.get(self.node_id)
        if step and step.text:
            QGuiApplication.clipboard().setText(step.text)
