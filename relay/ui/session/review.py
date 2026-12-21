"""从已配置的模型中挑选 2 至 4 位成员。生成的计划仍可在普通编辑器中修改。"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QVBoxLayout,
    QWidget,
)

from ...core.review import review_flow
from ...core.state import MAX_NODES
from ...providers import Backend, Target
from .. import theme
from ..settings.model_choice import ModelChoice
from ..settings.role import DepthChoice, RoleChoice
from ..widgets.motion import ActionButton
from .presets import save_template


class Participant(QWidget):
    def __init__(self, backends: dict[str, Backend], target: Target):
        super().__init__()
        self.backends = backends
        self.service = QComboBox()
        self.model = ModelChoice()
        for key, backend in backends.items():
            self.service.addItem(backend.label, key)
        self.service.setCurrentIndex(max(0, self.service.findData(target.provider)))
        self.model.configure(backends.get(self.service.currentData()), target.model)
        self.depth = DepthChoice()
        self.depth.configure(backends.get(target.provider), target.reasoning)
        self.role = RoleChoice()
        self.role.set_value(target.instruction)
        self.service.currentIndexChanged.connect(
            lambda: self.model.configure(self.backends.get(self.service.currentData()))
        )
        self.service.currentIndexChanged.connect(
            lambda: self.depth.configure(self.backends.get(self.service.currentData()))
        )
        box = QHBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.addWidget(self.service, 2)
        box.addWidget(self.model, 3)
        box.addWidget(self.depth, 1)
        box.addWidget(self.role, 2)

    def target(self) -> Target:
        return Target(
            provider=self.service.currentData(),
            model=self.model.text().strip(),
            reasoning=self.depth.currentData(),
            instruction=self.role.value(),
        )


class ReviewDialog(QDialog):
    def __init__(self, backends: dict[str, Backend], chair: Target, parent=None):
        super().__init__(parent)
        self.setWindowTitle("联合评审")
        self.setMinimumWidth(770)
        self.chair = chair
        self.flow = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 20)
        layout.setSpacing(14)
        title = QLabel("让成员独立作答")
        title.setObjectName("Title")
        layout.addWidget(title)
        note = QLabel(
            "依次选择服务、模型、思考深度和角色。也可以直接输入模型 ID 或自定义分工。"
        )
        note.setObjectName("Muted")
        layout.addWidget(note)
        self.count = QComboBox()
        for i in range(2, 5):
            self.count.addItem(f"{i} 位", i)
        self.form = QFormLayout()
        self.form.setVerticalSpacing(10)
        self.form.addRow("参与人数", self.count)
        self.members = []
        keys = [chair.provider, *(key for key in backends if key != chair.provider)]
        for i in range(4):
            target = chair if not i else Target(provider=keys[i % len(keys)])
            row = Participant(backends, target)
            self.form.addRow(f"方案 {chr(65 + i)}", row)
            self.members.append(row)
        layout.addLayout(self.form)
        self.cross = QCheckBox("交叉复核　每位成员再审阅另一份方案")
        self.cross.setChecked(True)
        layout.addWidget(self.cross)
        self.respond = QCheckBox("回应质疑　有关键反例或证据缺口时，请原作者回应一轮")
        self.respond.setToolTip("适用于 2 或 3 位成员的交叉复核。每份原案最多额外调用一次。")
        layout.addWidget(self.respond)
        self.summary = QLabel()
        self.summary.setTextFormat(Qt.TextFormat.PlainText)
        self.summary.setWordWrap(True)
        self.summary.setStyleSheet(
            f"color:{theme.ACCENT_DARK};background:{theme.ACCENT_BG};padding:12px;border-radius:8px;"
        )
        layout.addWidget(self.summary)
        hint = QLabel("只读工作流。所选服务会收到任务与附件，并可按需查阅项目。")
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        remember = QHBoxLayout()
        self.remember = QCheckBox("保存为常用模板")
        self.name = QLineEdit()
        self.name.setMaxLength(64)
        self.name.setPlaceholderText("给这组分工起个名字，例如  产品方案评审")
        self.name.hide()
        self.remember.toggled.connect(self.name.setVisible)
        remember.addWidget(self.remember)
        remember.addWidget(self.name, 1)
        layout.addLayout(remember)
        foot = QHBoxLayout()
        cancel = ActionButton("取消")
        cancel.clicked.connect(self.reject)
        confirm = ActionButton("生成评审方案")
        confirm.setObjectName("Primary")
        confirm.setDefault(True)
        confirm.clicked.connect(self.accept)
        foot.addStretch()
        foot.addWidget(cancel)
        foot.addWidget(confirm)
        layout.addLayout(foot)
        self.count.currentIndexChanged.connect(self.refresh)
        self.cross.toggled.connect(self.refresh)
        self.respond.toggled.connect(self.refresh)
        self.chair_name = backends[chair.provider].label
        self.refresh()

    def refresh(self):
        n = self.count.currentData()
        for i, row in enumerate(self.members):
            self.form.setRowVisible(row, i < n)
        middle = f"  →  {n} 份复核" if self.cross.isChecked() else ""
        self.respond.setEnabled(self.cross.isChecked() and 3 * n + 1 <= MAX_NODES)
        if self.respond.isEnabled() and self.respond.isChecked():
            middle += f"  →  0 至 {n} 份回应"
        total = n * (2 if self.cross.isChecked() else 1) + 1
        self.summary.setText(
            f"{n} 份方案{middle}  →  {self.chair_name} 汇总"
            f"\n基础流程 {total} 次节点调用，另计可选回应、重试和总控汇报"
        )
        self.adjustSize()

    def accept(self):
        try:
            members = [row.target() for row in self.members[: self.count.currentData()]]
            self.flow = review_flow(
                members,
                self.chair,
                cross_check=self.cross.isChecked(),
                respond=self.respond.isEnabled() and self.respond.isChecked(),
            )
        except ValueError:
            self.summary.setText(
                "模型 ID 格式不正确。请检查空格和特殊字符，留空使用服务默认值。"
            )
            return
        if self.remember.isChecked():
            name = self.name.text().strip()
            if not name:
                self.summary.setText("请输入模板名称，方便下次复用")
                self.name.setFocus()
                return
            self.flow.name = name
            if not save_template(self, self.flow):
                return
        super().accept()
