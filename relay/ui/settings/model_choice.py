"""节点编辑和联合评审共用可搜索的模型编号框。"""

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import QComboBox, QCompleter

from ...model_catalog import catalogue, valid_ids
from ..labels import catalog_source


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
        self.lineEdit().setPlaceholderText(self.tr("Default model or type an ID"))
        self.completer().setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        self.completer().setFilterMode(Qt.MatchFlag.MatchContains)
        self.completer().setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)

    def configure(self, backend, current=""):
        names, source = catalogue(backend)
        with QSignalBlocker(self):
            self.clear()
            self.addItem(self.tr("Default"), "")
            self.addItems(valid_ids([current, *names]))
            self.setCurrentIndex(0)
            self.setEditText(current)
        self.setToolTip(
            "{}\n{}".format(
                catalog_source(source),
                self.tr("Type an ID directly, or leave empty for the service default."),
            )
        )

    def text(self):
        name = self.currentText().strip()
        return "" if name == self.tr("Default") else name

    def setText(self, text):
        self.setEditText(text)
