"""聊天里的最终结果。只排版当前选择的终点，保留用户的选择与滚动位置。"""

from PySide6.QtCore import QSignalBlocker
from PySide6.QtWidgets import QComboBox, QVBoxLayout, QWidget

from ... import bookmarks
from .. import theme
from ..widgets.common import Elided
from .reading import Reply, ReplyTools


class FinalAnswers(QWidget):
    def __init__(self):
        super().__init__()
        self.outputs = {}
        self.reply = None
        self.tools = None
        self.picker = QComboBox()
        self.picker.setAccessibleName(self.tr("Choose the final result"))
        self.picker.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.picker.currentIndexChanged.connect(self._render)
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(1, 0, 1, 0)
        self.box.setSpacing(8)
        self.box.addWidget(self.picker)
        self.hide()

    @property
    def key(self):
        return self.picker.currentData()

    def refresh(self, run, keys):
        answers = {
            key: (run.steps[key].title, run.steps[key].source, run.steps[key].text)
            for key in keys
        }
        if answers == self.outputs:
            return
        previous = self.key
        self.outputs = answers
        with QSignalBlocker(self.picker):
            self.picker.clear()
            for key, (title, source, _) in answers.items():
                self.picker.addItem(f"{title} · {source}", key)
            if previous in answers:
                self.picker.setCurrentIndex(self.picker.findData(previous))
        self.setVisible(bool(answers))
        self.picker.setVisible(len(answers) > 1)
        self._render()

    def _render(self):
        for widget in (self.tools, self.reply):
            if widget:
                self.box.removeWidget(widget)
                widget.hide()
                widget.deleteLater()
        self.tools = self.reply = None
        if self.key is None:
            return
        title, source, text = self.outputs[self.key]
        label = Elided(
            f"{title} · {source}" if len(self.outputs) == 1 else self.tr("Final result")
        )
        label.setStyleSheet(f"color:{theme.ACCENT};font-weight:600;font-size:13px;")
        self.reply = Reply(text, limit=360)
        self.tools = ReplyTools(self.reply, text, title=label, quote=False)
        self.tools.bookmark_requested.connect(self._bookmark)
        self.box.addWidget(self.tools)
        self.box.addWidget(self.reply)

    def _bookmark(self, text, source):
        try:
            bookmarks.add(text, source)
        except OSError:
            pass

    def show_answer(self, key):
        if key not in self.outputs:
            return None
        self.picker.setCurrentIndex(self.picker.findData(key))
        return self.reply
