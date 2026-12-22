"""只修改队列的副本。打开编辑器不影响在途请求，保存前不改真实队列。"""

from PySide6.QtCore import QCoreApplication, QSignalBlocker, Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QPlainTextEdit,
    QVBoxLayout,
)

from ...core.turn import Turn
from ..labels import turn_label
from ..settings.quick_picker import DEPTH_LABELS
from ..widgets.motion import ActionButton


def _button(name, slot, style="Tool"):
    button = ActionButton(name)
    button.setAutoDefault(False)
    button.setObjectName(style)
    button.clicked.connect(slot)
    return button


def _label(style):
    label = QLabel()
    label.setWordWrap(True)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setObjectName(style)
    return label


class QueueEditor(QDialog):
    def __init__(self, queue: list[Turn], parent=None, *, backends=None):
        super().__init__(parent)
        self.setWindowTitle(self.tr("Edit the send queue"))
        self.resize(780, 448)
        self.turns = list(queue)
        self.backends = backends or {}
        self.resume = False
        self.list = QListWidget()
        self.list.setAccessibleName(self.tr("Messages to send"))
        self.list.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.currentRowChanged.connect(self._select)
        self.up = _button(self.tr("Move up"), lambda: self.move_turn(-1))
        self.down = _button(self.tr("Move down"), lambda: self.move_turn(1))
        self.remove = _button(self.tr("Remove"), self.remove_turn)
        controls = QHBoxLayout()
        for button in (self.up, self.down, self.remove):
            controls.addWidget(button)
        controls.addStretch()
        left = QVBoxLayout()
        left.addWidget(self.list, 1)
        left.addLayout(controls)

        self.meta = _label("CardTitle")
        self.files = _label("Muted")
        self.editor = QPlainTextEdit()
        self.editor.setAccessibleName(self.tr("Edit the message text"))
        self.editor.textChanged.connect(self._changed)
        self.count = _label("Muted")
        right = QVBoxLayout()
        right.addWidget(self.meta)
        right.addWidget(self.files)
        right.addWidget(self.editor, 1)
        right.addWidget(self.count)
        body = QHBoxLayout()
        body.setSpacing(18)
        body.addLayout(left, 2)
        body.addLayout(right, 3)

        hint = _label("Muted")
        hint.setText(
            self.tr(
                "Editing pauses auto-send; the reply in flight continues. It stays paused "
                "after closing unless you choose to resume."
            )
        )
        self.save = _button(self.tr("Save and pause"), self.accept, "Secondary")
        self.proceed = _button(self.tr("Save and resume"), self._proceed, "Primary")
        self.status = _label("Muted")
        foot = QHBoxLayout()
        foot.addWidget(self.status, 1)
        foot.addWidget(_button(self.tr("Cancel"), self.reject))
        foot.addWidget(self.save)
        foot.addWidget(self.proceed)
        box = QVBoxLayout(self)
        box.setContentsMargins(18, 16, 18, 16)
        box.setSpacing(14)
        box.addWidget(hint)
        box.addLayout(body, 1)
        box.addLayout(foot)
        QShortcut(QKeySequence("Ctrl+Up"), self, activated=lambda: self.move_turn(-1))
        QShortcut(QKeySequence("Ctrl+Down"), self, activated=lambda: self.move_turn(1))
        self._reload(0 if self.turns else -1)

    def _reload(self, index):
        with QSignalBlocker(self.list):
            self.list.clear()
            self.list.addItems([self._title(i) for i in range(len(self.turns))])
            self.list.setCurrentRow(index)
        self._select(index)

    def _title(self, index):
        turn = self.turns[index]
        text = " ".join(turn.text.split()) or (
            turn.flow.name if turn.flow else turn_label(turn.kind)
        )
        return f"{index + 1}    {text[:100]}"

    def _select(self, index):
        turn = self.turns[index] if index >= 0 else None
        self.up.setEnabled(index > 0)
        self.down.setEnabled(0 <= index < len(self.turns) - 1)
        self.remove.setEnabled(turn is not None)
        self.editor.setReadOnly(not turn or turn.kind == "template")
        with QSignalBlocker(self.editor):
            self.editor.setPlainText(turn.text if turn else "")
        if not turn:
            self.meta.setText(self.tr("Saving will empty the send queue"))
            self.files.hide()
        else:
            target = turn.selection.target
            info = [turn_label(turn.kind)]
            if target and turn.kind != "template":
                service = self.backends.get(target.provider)
                info.extend(
                    [
                        service.label if service else target.provider,
                        target.model or self.tr("Default model"),
                    ]
                )
                if target.reasoning:
                    label = DEPTH_LABELS.get(target.reasoning, target.reasoning)
                    info.append(
                        self.tr("Reasoning {}").format(
                            QCoreApplication.translate("labels", label)
                        )
                    )
            elif turn.flow:
                info.append(turn.flow.name)
            self.meta.setText(" · ".join(info))
            files = turn.selection.files
            self.files.setVisible(bool(files))
            self.files.setText(
                self.tr("{} attachments · {}").format(len(files), ", ".join(files)[:100])
            )
            self.files.setToolTip("\n".join(files))
        self._validate(index)

    def _changed(self):
        i = self.list.currentRow()
        if i < 0 or self.editor.isReadOnly():
            return
        self.turns[i] = self.turns[i].model_copy(update={"text": self.editor.toPlainText()})
        self.list.item(i).setText(self._title(i))
        self._validate(i)

    def _validate(self, index):
        invalid = next(
            (
                i
                for i, turn in enumerate(self.turns, 1)
                if len(turn.text) > 8000
                or (turn.kind in {"consult", "message", "team"} and not turn.text.strip())
            ),
            None,
        )
        self.status.setText(
            self.tr("Check the text or length of item {}").format(invalid)
            if invalid
            else self.tr("To send · {}").format(len(self.turns))
        )
        self.count.setText(f"{len(self.turns[index].text):,} / 8,000" if index >= 0 else "")
        self.save.setEnabled(invalid is None)
        self.proceed.setEnabled(invalid is None and bool(self.turns))

    def move_turn(self, delta):
        i = self.list.currentRow()
        dest = i + delta
        if i >= 0 and 0 <= dest < len(self.turns):
            self.turns.insert(dest, self.turns.pop(i))
            self._reload(dest)

    def remove_turn(self):
        i = self.list.currentRow()
        if i >= 0:
            self.turns.pop(i)
            self._reload(min(i, len(self.turns) - 1))

    def _proceed(self):
        self.resume = True
        self.accept()
