"""评审与流程编辑器共用的角色、思考深度字段。"""

from PySide6.QtCore import QT_TRANSLATE_NOOP, QCoreApplication
from PySide6.QtWidgets import QComboBox

from .quick_picker import DEPTH_LABELS, supports_depth

PERSPECTIVES = {
    QT_TRANSLATE_NOOP(
        "labels", "Fact checking"
    ): "Verify facts, data and citations. Distinguish verified information from assumptions and claims that still need checking.",
    QT_TRANSLATE_NOOP(
        "labels", "Counterexamples"
    ): "Look for counterexamples and boundary conditions first; give reproducible failure cases and minimal fixes.",
    QT_TRANSLATE_NOOP(
        "labels", "Cost of implementation"
    ): "Assess implementation complexity, time and maintenance cost; explain key trade-offs and cheaper alternatives.",
    QT_TRANSLATE_NOOP(
        "labels", "User experience"
    ): "Start from first-time and everyday use; check cognitive load, misuse and recovery paths.",
    QT_TRANSLATE_NOOP(
        "labels", "Experiment reproducibility"
    ): "Check inputs, methods and metrics; design repeatable experiments and point out possible bias.",
    QT_TRANSLATE_NOOP(
        "labels", "Independent review"
    ): "Check whether the argument is self-consistent and conclusions are supported by evidence; list revisions by impact.",
}


class DepthChoice(QComboBox):
    def __init__(self):
        super().__init__()
        self.setAccessibleName(self.tr("Reasoning effort"))
        for key, label in DEPTH_LABELS.items():
            self.addItem(QCoreApplication.translate("labels", label), key)

    def configure(self, backend, current=""):
        enabled = supports_depth(backend)
        self.setEnabled(enabled)
        self.setToolTip(
            self.tr("Reasoning effort")
            if enabled
            else self.tr("This service uses its own default reasoning settings")
        )
        self.setCurrentIndex(max(0, self.findData(current)) if enabled else 0)


class RoleChoice(QComboBox):
    def __init__(self):
        super().__init__()
        self.setEditable(True)
        self.setAccessibleName(self.tr("Role focus"))
        self.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.setMinimumContentsLength(6)
        self.addItem(self.tr("Auto assign"), "")
        for label, role in PERSPECTIVES.items():
            self.addItem(QCoreApplication.translate("labels", label), role)
        self.lineEdit().setMaxLength(2000)
        self.lineEdit().setPlaceholderText(self.tr("Custom role instructions"))
        self.currentTextChanged.connect(self._describe)
        self._describe()

    def _describe(self):
        self.setToolTip(
            self.value() or self.tr("Assign roles automatically, or type your own instructions")
        )

    def set_value(self, text):
        index = self.findData(text)
        if index < 0:
            self.setEditText(text)
        else:
            self.setCurrentIndex(index)

    def value(self):
        text = self.currentText().strip()
        if text == self.tr("Auto assign"):
            return ""
        for key, role in PERSPECTIVES.items():
            if text == key or text == QCoreApplication.translate("labels", key):
                return role
        return text
