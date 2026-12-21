"""节点编辑和联合评审共用可搜索的模型编号框。"""

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import QComboBox, QCompleter

from ...model_catalog import catalogue, valid_ids


class ModelChoice(QComboBox):
    def __init__(self):
        super().__init__()
        self.setEditable(True)
        self.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.setMinimumContentsLength(10)
        self.lineEdit().setMaxLength(128)
        self.lineEdit().setClearButtonEnabled(True)
        self.lineEdit().setPlaceholderText("默认模型或输入 ID")
        self.completer().setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        self.completer().setFilterMode(Qt.MatchFlag.MatchContains)
        self.completer().setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)

    def configure(self, backend, current=""):
        names, source = catalogue(backend)
        with QSignalBlocker(self):
            self.clear()
            self.addItem("默认", "")
            self.addItems(valid_ids([current, *names]))
            self.setCurrentIndex(0)
            self.setEditText(current)
        self.setToolTip(source + "。可直接输入 ID，留空使用服务默认值。")

    def text(self):
        name = self.currentText().strip()
        return "" if name == "默认" else name

    def setText(self, text):
        self.setEditText(text)
