"""附在下一次请求上的文件。仅展示两项，避免挤占正文。"""

from pathlib import PurePosixPath

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QWidget

from .. import theme
from ..widgets.motion import ActionButton


class Attachments(QWidget):
    removed = Signal(str)
    manage = Signal()

    def __init__(self):
        super().__init__()
        self.files = ()
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        self.chips = []
        for index in range(2):
            chip = ActionButton()
            chip.setObjectName("Attachment")
            chip.clicked.connect(lambda _=False, i=index: self._remove(i))
            theme.set_icon(chip, "x", theme.MUTED, 13)
            row.addWidget(chip)
            self.chips.append(chip)
        self.more = ActionButton()
        self.more.setObjectName("Attachment")
        self.more.clicked.connect(self.manage)
        row.addWidget(self.more)
        row.addStretch()
        self.hide()

    def _remove(self, index):
        if index < len(self.files):
            self.removed.emit(self.files[index])

    def show_files(self, files):
        if tuple(files) == self.files:
            return
        self.files = tuple(files)
        for i, chip in enumerate(self.chips):
            chip.setVisible(i < len(files))
            if i < len(files):
                name = PurePosixPath(files[i]).name
                label = chip.fontMetrics().elidedText(name, Qt.TextElideMode.ElideMiddle, 99)
                chip.setText(label.replace("&", "&&"))
                chip.setToolTip(self.tr("Remove attachment · {}").format(files[i]))
                chip.setAccessibleName(chip.toolTip())
        self.more.setVisible(len(files) > 2)
        self.more.setText(f"+{len(files) - 2}")
        self.more.setToolTip("\n".join(files[2:]))
        self.setVisible(bool(files))
