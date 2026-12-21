"""评审与流程编辑器共用的角色、思考深度字段。"""

from PySide6.QtWidgets import QComboBox

from .quick_picker import DEPTH_LABELS, supports_depth

PERSPECTIVES = {
    "证据核查": "核查事实、数据与引用。区分已验证的信息、假设和仍需查证的结论。",
    "寻找反例": "优先找反例和边界条件，给出可复现的失败示例和最小修正。",
    "实施成本": "评估实现复杂度、耗时与维护成本，说明关键取舍和低成本替代方案。",
    "用户体验": "从初次使用和日常高频操作出发，检查认知负担、误操作与恢复路径。",
    "实验复现": "核对输入、方法和评价指标，设计可重复的实验并指出可能的偏差。",
    "独立审稿": "核对论证是否自洽、结论是否由证据支持，按影响列出修订建议。",
}


class DepthChoice(QComboBox):
    def __init__(self):
        super().__init__()
        self.setAccessibleName("思考深度")
        for key, label in DEPTH_LABELS.items():
            self.addItem(label, key)

    def configure(self, backend, current=""):
        enabled = supports_depth(backend)
        self.setEnabled(enabled)
        self.setToolTip("思考深度" if enabled else "该服务使用自身的默认思考设置")
        self.setCurrentIndex(max(0, self.findData(current)) if enabled else 0)


class RoleChoice(QComboBox):
    def __init__(self):
        super().__init__()
        self.setEditable(True)
        self.setAccessibleName("角色偏好")
        self.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.setMinimumContentsLength(6)
        self.addItem("自动分工", "")
        for label, role in PERSPECTIVES.items():
            self.addItem(label, role)
        self.lineEdit().setMaxLength(2000)
        self.lineEdit().setPlaceholderText("自定义角色要求")
        self.currentTextChanged.connect(self._describe)
        self._describe()

    def _describe(self):
        self.setToolTip(self.value() or "按流程自动分工，也可以直接输入角色要求")

    def set_value(self, text):
        index = self.findData(text)
        if index < 0:
            self.setEditText(text)
        else:
            self.setCurrentIndex(index)

    def value(self):
        value = self.currentText().strip()
        if value == "自动分工":
            return ""
        return PERSPECTIVES.get(value, value)
