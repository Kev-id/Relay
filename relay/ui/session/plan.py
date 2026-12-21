"""开始工作流之前，先呈现分工，按需展开服务、材料和权限。"""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ...core.state import MAX_PARALLEL, SUPERVISION_LABELS, Run
from ...core.turn import Selection
from ...providers import unavailable
from .. import theme
from ..settings.quick_picker import DEPTH_LABELS
from ..widgets.common import Elided, clear_layout
from ..widgets.motion import ActionButton

MODES = {"read": "分析", "native": "授权执行"}


def _label(text, style="Muted"):
    label = QLabel()
    label.setObjectName(style)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setText(text)
    label.setWordWrap(True)
    label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    return label


class RunPreview(QWidget):
    """只查本地配置，不调用模型或遍历项目文件。路径与附件取自下一次发送。"""

    def __init__(self, run):
        super().__init__()
        self.job = run.job
        self.choice = Selection.from_run(run)
        self.backends = {}
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(0, 4, 0, 6)
        self.box.setSpacing(8)
        self.hide()

    def configure(self, choice, backends):
        if choice == self.choice and backends == self.backends:
            return
        self.choice, self.backends = choice, backends
        if not self.isHidden():
            self.refresh()

    def expand(self, on):
        if on:
            self.refresh()
        self.setVisible(on)

    def refresh(self):
        clear_layout(self.box)
        flow = self.job.flow
        summary = f"最多 {min(flow.parallel, MAX_PARALLEL)} 项并行"
        if self.choice.target:
            summary += f"   ·   总控唤醒 · {SUPERVISION_LABELS[self.job.supervision]}，上限 {self.job.wake_limit} 次"
        self.box.addWidget(_label(summary, "CardTitle"))
        rows = QGridLayout()
        rows.setHorizontalSpacing(10)
        rows.setVerticalSpacing(7)
        rows.setColumnStretch(0, 4)
        rows.setColumnStretch(1, 6)
        rows.setColumnStretch(2, 3)
        self.box.addLayout(rows)
        checked = {}

        def add(name, target, mode):
            provider = target.provider
            backend = self.backends.get(provider)
            if provider not in checked:
                checked[provider] = unavailable(backend) if backend else "服务未配置"
            model = target.model or (backend.model if backend else "") or "默认模型"
            detail = f"{backend.label if backend else provider} · {model}"
            if target.reasoning:
                detail += f" · 深度{DEPTH_LABELS.get(target.reasoning, target.reasoning)}"
            row = rows.count() // 3
            rows.addWidget(_label(name, ""), row, 0)
            rows.addWidget(_label(detail), row, 1)
            rows.addWidget(_label(mode), row, 2)

        if self.choice.target:
            add("总控", self.choice.target, "调度与汇报")
        for layer in flow.layers():
            for node in layer:
                scope = MODES[node.mode] + (" · 完成后确认" if node.confirm else "")
                add(node.name, node.target, scope)
        problems = [f"{name} · {issue}" for name, issue in checked.items() if issue]
        required = any(n.mode != "read" for n in flow.nodes)
        if required and not self.choice.project:
            problems.append("开始时需先选择工作区")
        if problems:
            warning = _label("\n".join(problems))
            warning.setStyleSheet(f"color:{theme.AMBER}")
            self.box.addWidget(warning)
        if self.choice.project:
            self.box.addWidget(_label(f"工作区   {self.choice.project}"))
        if self.choice.files:
            self.box.addWidget(_label("附件   " + "、".join(self.choice.files)))
        detail = "模型服务可能在云端处理任务、附件和相关步骤的结果。"
        if self.choice.project:
            detail += "Agent 在项目目录运行，可自主查阅项目，附件仅标记优先阅读的文件。"
        if required:
            detail += "执行节点逐项授权，改动直接保存。"
        self.box.addWidget(_label(detail))


class PlanCard(QFrame):
    """默认只保留步骤、影响范围与启动入口。"""

    edit_requested = Signal()
    start_requested = Signal()

    def __init__(self, run: Run):
        super().__init__()
        flow = run.job.flow
        self.setObjectName("ThreadCard")
        box = QVBoxLayout(self)
        box.setContentsMargins(18, 16, 18, 16)
        box.setSpacing(10)
        title = Elided(flow.name)
        title.setObjectName("Title")
        header = QHBoxLayout()
        header.addWidget(title, 1)
        self.edit = ActionButton("编辑方案")
        self.edit.setObjectName("Tool")
        theme.set_icon(self.edit, "pencil", theme.TEXT2, 15)
        self.edit.clicked.connect(self.edit_requested)
        self.inspect = ActionButton("运行前检查")
        self.inspect.setObjectName("Tool")
        self.inspect.setCheckable(True)
        self.inspect.setToolTip("查看分工、附件、读写权限和本地服务状态")
        theme.set_icon(self.inspect, "chevron-down", theme.MUTED, 15)
        header.addWidget(self.inspect)
        header.addWidget(self.edit)
        box.addLayout(header)
        services = list(dict.fromkeys(n.target.provider for n in flow.nodes))
        gates = sum(n.confirm for n in flow.nodes)
        details = [f"{len(flow.nodes)} 个节点", " / ".join(services)]
        if gates:
            details.append(f"{gates} 处确认")
        subtitle = Elided("   ·   ".join(details))
        subtitle.setObjectName("Muted")
        box.addWidget(subtitle)
        box.addSpacing(4)
        layers = flow.layers()
        for number, layer in enumerate(layers, 1):
            row = QHBoxLayout()
            number_label = QLabel(f"{number:02d}")
            number_label.setObjectName("Dim")
            row.addWidget(number_label)
            label = Elided("  /  ".join(n.name for n in layer))
            label.setToolTip(
                "\n".join(
                    f"{n.name} · {n.target.provider} · {n.target.model or '默认'}"
                    for n in layer
                )
            )
            row.addWidget(label, 1)
            if len(layer) > 1:
                count = min(len(layer), flow.parallel, MAX_PARALLEL)
                label = "串行" if count == 1 else f"最多 {count} 项并行"
                parallel = QLabel(label)
                parallel.setObjectName("Muted")
                row.addWidget(parallel)
            elif layer[0].confirm or layer[0].mode == "native":
                gate = QLabel("执行前授权" if layer[0].mode == "native" else "完成后确认")
                gate.setStyleSheet(f"color:{theme.AMBER};font-size:13px;")
                row.addWidget(gate)
            box.addLayout(row)
        self.preview = RunPreview(run)
        self.inspect.toggled.connect(self.preview.expand)
        self.inspect.toggled.connect(self._inspect)
        box.addWidget(self.preview)
        modes = {n.mode for n in flow.nodes}
        note = (
            "执行前逐项授权，改动直接保存" if "native" in modes else "使用 CLI 的只读或计划模式"
        )
        info = QLabel(note)
        info.setWordWrap(True)
        info.setObjectName("Muted")
        self.start = ActionButton("开始运行")
        self.start.setObjectName("Primary")
        theme.set_icon(self.start, "play", "#ffffff", 15)
        self.start.clicked.connect(self.start_requested)
        foot = QHBoxLayout()
        foot.addWidget(info, 1)
        foot.addWidget(self.start)
        box.addSpacing(4)
        box.addLayout(foot)

    def _inspect(self, on):
        self.inspect.setText("收起检查" if on else "运行前检查")
        theme.set_icon(self.inspect, "x" if on else "chevron-down", theme.MUTED, 15)

    def set_busy(self, busy):
        self.edit.setEnabled(not busy)
        self.start.setEnabled(not busy)
