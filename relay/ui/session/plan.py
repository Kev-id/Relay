"""开始工作流之前，先呈现分工，按需展开服务、材料和权限。"""

from PySide6.QtCore import QT_TRANSLATE_NOOP, QCoreApplication, Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ...core.sessions.models import MAX_PARALLEL, Run
from ...core.turn import Selection
from .. import theme
from ..labels import SUPERVISION_LABELS, unavailable
from ..settings.quick_picker import DEPTH_LABELS
from ..widgets.common import Elided, clear_layout
from ..widgets.motion import ActionButton

MODES = {
    "read": QT_TRANSLATE_NOOP("labels", "Analyze"),
    "native": QT_TRANSLATE_NOOP("labels", "Authorized execution"),
}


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
        summary = self.tr("Up to {} in parallel").format(min(flow.parallel, MAX_PARALLEL))
        if self.choice.target:
            summary += self.tr("   ·   Lead agent wakes · {}, limit {}").format(
                QCoreApplication.translate("labels", SUPERVISION_LABELS[self.job.supervision]),
                self.job.wake_limit,
            )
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
                checked[provider] = (
                    unavailable(backend) if backend else self.tr("Service not configured")
                )
            model = (
                target.model or (backend.model if backend else "") or self.tr("Default model")
            )
            detail = f"{backend.label if backend else provider} · {model}"
            if target.reasoning:
                label = QCoreApplication.translate(
                    "labels", DEPTH_LABELS.get(target.reasoning, target.reasoning)
                )
                detail += " · " + self.tr("Reasoning {}").format(label)
            row = rows.count() // 3
            rows.addWidget(_label(name, ""), row, 0)
            rows.addWidget(_label(detail), row, 1)
            rows.addWidget(_label(mode), row, 2)

        if self.choice.target:
            add(self.tr("Lead agent"), self.choice.target, self.tr("Coordinates and reports"))
        for layer in flow.layers():
            for node in layer:
                scope = QCoreApplication.translate("labels", MODES[node.mode])
                if node.confirm:
                    scope += self.tr(" · confirm when done")
                add(node.name, node.target, scope)
        problems = [f"{name} · {issue}" for name, issue in checked.items() if issue]
        required = any(n.mode != "read" for n in flow.nodes)
        if required and not self.choice.project:
            problems.append(self.tr("Choose a workspace before starting"))
        if problems:
            warning = _label("\n".join(problems))
            warning.setStyleSheet(f"color:{theme.AMBER}")
            self.box.addWidget(warning)
        if self.choice.project:
            self.box.addWidget(_label(self.tr("Workspace   {}").format(self.choice.project)))
        if self.choice.files:
            self.box.addWidget(
                _label(self.tr("Attachments   {}").format(", ".join(self.choice.files)))
            )
        detail = self.tr(
            "Model services may process the task, attachments and step results in the cloud."
        )
        if self.choice.project:
            detail += self.tr(
                " Agents run in the project folder and can consult it on their own; "
                "attachments only mark files to read first."
            )
        if required:
            detail += self.tr(
                " Execution nodes are authorized one by one; changes save directly."
            )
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
        self.edit = ActionButton(self.tr("Edit plan"))
        self.edit.setObjectName("Tool")
        theme.set_icon(self.edit, "pencil", theme.TEXT2, 15)
        self.edit.clicked.connect(self.edit_requested)
        self.inspect = ActionButton(self.tr("Pre-run check"))
        self.inspect.setObjectName("Tool")
        self.inspect.setCheckable(True)
        self.inspect.setToolTip(
            self.tr("See the task split, attachments, permissions and local service status")
        )
        theme.set_icon(self.inspect, "chevron-down", theme.MUTED, 15)
        header.addWidget(self.inspect)
        header.addWidget(self.edit)
        box.addLayout(header)
        services = list(dict.fromkeys(n.target.provider for n in flow.nodes))
        gates = sum(n.confirm for n in flow.nodes)
        details = [self.tr("{} nodes").format(len(flow.nodes)), " / ".join(services)]
        if gates:
            details.append(self.tr("{} confirmations").format(gates))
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
                    self.tr("{} · {} · {}").format(
                        n.name, n.target.provider, n.target.model or self.tr("Default")
                    )
                    for n in layer
                )
            )
            row.addWidget(label, 1)
            if len(layer) > 1:
                count = min(len(layer), flow.parallel, MAX_PARALLEL)
                label = (
                    self.tr("Sequential")
                    if count == 1
                    else self.tr("Up to {} in parallel").format(count)
                )
                parallel = QLabel(label)
                parallel.setObjectName("Muted")
                row.addWidget(parallel)
            elif layer[0].confirm or layer[0].mode == "native":
                gate = QLabel(
                    self.tr("Approval before run")
                    if layer[0].mode == "native"
                    else self.tr("Confirm when done")
                )
                gate.setStyleSheet(f"color:{theme.AMBER};font-size:13px;")
                row.addWidget(gate)
            box.addLayout(row)
        self.preview = RunPreview(run)
        self.inspect.toggled.connect(self.preview.expand)
        self.inspect.toggled.connect(self._inspect)
        box.addWidget(self.preview)
        modes = {n.mode for n in flow.nodes}
        note = (
            self.tr("Each execution step asks for approval; changes save directly")
            if "native" in modes
            else self.tr("Uses the CLI's read-only or plan mode")
        )
        info = QLabel(note)
        info.setWordWrap(True)
        info.setObjectName("Muted")
        self.start = ActionButton(self.tr("Run workflow"))
        self.start.setObjectName("Primary")
        theme.set_icon(self.start, "play", "#ffffff", 15)
        self.start.clicked.connect(self.start_requested)
        foot = QHBoxLayout()
        foot.addWidget(info, 1)
        foot.addWidget(self.start)
        box.addSpacing(4)
        box.addLayout(foot)

    def _inspect(self, on):
        self.inspect.setText(self.tr("Collapse check") if on else self.tr("Pre-run check"))
        theme.set_icon(self.inspect, "x" if on else "chevron-down", theme.MUTED, 15)

    def set_busy(self, busy):
        self.edit.setEnabled(not busy)
        self.start.setEnabled(not busy)
