"""文本文件编辑器，保存时保留编码和换行风格。"""

from pathlib import Path

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
)

from ...core.workspace import Change, Workspace, encode_text
from ...providers import RelayError
from .. import theme
from .documents import document_kind, extract


class FileEditor(QDialog):
    """编辑单个文本文件，保存时保留编码和换行风格。"""

    saved = Signal()
    attach_requested = Signal()

    def __init__(self, root: Path, name: str, create: bool = False, parent=None):
        super().__init__(parent)
        self.root = root
        self.name = name
        self.create = create
        self.loaded: bytes | None = None
        self.editable = False
        self.path = name
        self.setWindowTitle(f"{name}  ·  {root}")
        self.resize(900, 680)
        header = QLabel(name)
        header.setTextFormat(Qt.TextFormat.PlainText)
        header.setObjectName("Title")
        self.info = QLabel()
        self.info.setObjectName("Dim")
        self.info.setStyleSheet(f"font-size: {theme.TINY}px;")
        self.save_button = QPushButton(self.tr("Save"))
        theme.set_icon(self.save_button, "save", "#ffffff", 15)
        self.save_button.setObjectName("Primary")
        self.save_button.setToolTip("Ctrl+S")
        self.save_button.clicked.connect(self.save)
        self.attach = QPushButton(self.tr("Add to conversation"))
        self.attach.setObjectName("Primary")
        self.attach.setToolTip(
            self.tr("Adds to the current draft; the latest content is read when you send")
        )
        self.attach.clicked.connect(self.attach_requested.emit)
        self.attach.hide()
        reload_button = QPushButton(self.tr("Reload"))
        theme.set_icon(reload_button, "refresh-cw", theme.TEXT2, 15)
        reload_button.clicked.connect(self.load)
        self.open_external = QPushButton(self.tr("Open with system app"))
        theme.set_icon(self.open_external, "external-link", theme.TEXT2, 15)
        self.open_external.setObjectName("Ghost")
        self.open_external.setToolTip(
            self.tr("Office, PDF, images and similar formats open in a system app")
        )
        self.open_external.clicked.connect(self.open_with_system)
        self.reveal = QPushButton(self.tr("Show in folder"))
        theme.set_icon(self.reveal, "folder-open", theme.TEXT2, 15)
        self.reveal.setObjectName("Ghost")
        self.reveal.clicked.connect(self.reveal_file)
        close = QPushButton(self.tr("Close"))
        theme.set_icon(close, "x", theme.MUTED, 15)
        close.clicked.connect(self.close)
        top = QHBoxLayout()
        top.setContentsMargins(14, 12, 14, 8)
        top.setSpacing(9)
        top.addWidget(header)
        top.addWidget(self.info, 1)
        top.addWidget(self.open_external)
        top.addWidget(self.reveal)
        top.addWidget(reload_button)
        top.addWidget(self.attach)
        top.addWidget(self.save_button)
        top.addWidget(close)
        self.edit = QPlainTextEdit()
        self.edit.setFont(theme.mono_font(13))
        self.edit.setTabStopDistance(36)
        self.edit.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.status = QLabel()
        self.status.setObjectName("Dim")
        self.status.setStyleSheet(f"padding: 0 14px 8px 14px; font-size: {theme.TINY}px;")
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        box.addLayout(top)
        box.addWidget(self.edit, 1)
        box.addWidget(self.status)
        QShortcut(QKeySequence("Ctrl+S"), self, activated=self.save)
        self.load()

    def may_discard(self):
        if not self.editable or not self.edit.document().isModified():
            return True
        button = QMessageBox.StandardButton
        choice = QMessageBox.question(
            self,
            self.tr("Unsaved changes"),
            self.tr("Save changes to {}?").format(self.name),
            button.Save | button.Discard | button.Cancel,
            button.Cancel,
        )
        if choice == button.Save:
            self.save()
            return not self.edit.document().isModified()
        return choice == button.Discard

    def reject(self):
        # QDialog 的 Escape 和标题栏关闭都会经过 reject。
        if self.may_discard():
            super().reject()

    def load(self):
        if not self.may_discard():
            return
        self.editable = False
        self.save_button.setEnabled(False)
        self.save_button.show()
        self.attach.hide()
        self.open_external.hide()
        self.reveal.hide()
        self.info.setText("")
        try:
            workspace = Workspace(self.root)
            path = workspace.path(self.name)
            self.path = str(path)
            self.attach.setVisible(
                not self.create and path.is_file() and self.parentWidget() is not None
            )
            data = None if self.create else workspace.read(self.name)
            self.loaded = data
        except (RelayError, OSError) as exc:
            self._fallback(str(exc), 0, self.tr("Cannot read"))
            return
        if data is None and not self.create:
            self._fallback(
                self.tr("The file is gone; it may have been moved or deleted."),
                0,
                self.tr("File not found"),
            )
            return
        size = len(data or b"")
        suffix = Path(self.name).suffix.lower().lstrip(".") or self.tr("no extension")
        self.reveal.show()
        if kind := document_kind(self.name):
            try:
                text = extract(self.name, data or b"")
            except (RelayError, OSError) as exc:
                self._fallback(str(exc), size, suffix)
                return
            self._readonly(
                text,
                self.tr("{} · {:,} characters · {:,} bytes · read-only preview").format(
                    kind, len(text), size
                ),
                self.tr(
                    "{} read-only preview, for reference only. The agent reads the original file on its own."
                ).format(kind),
            )
            self.edit.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
            self.edit.setFont(theme.font(theme.BASE))
            self.save_button.hide()
            return
        try:
            text = "" if data is None else extract(self.name, data)
        except (RelayError, OSError) as exc:
            self._fallback(str(exc), size, suffix)
            return
        self.edit.setReadOnly(False)
        self.edit.setPlainText(text)
        self.editable = True
        self.save_button.setEnabled(True)
        self.info.setText(self.tr("{:,} characters · {:,} bytes").format(len(text), size))
        self.status.setText("")

    def _readonly(self, text: str, info: str, note: str):
        self.edit.setReadOnly(True)
        self.edit.setPlainText(text)
        self.info.setText(info)
        self.status.setText(note)
        self.open_external.show()
        self.reveal.show()

    def _fallback(self, reason: str, size: int, kind: str):
        self.edit.setReadOnly(True)
        self.edit.setPlainText(
            f"{self.name}\n\n"
            + self.tr("Relay cannot preview this file here.")
            + "\n\n"
            + self.tr("Type: {} · Size: {:,} bytes").format(kind, size)
            + "\n\n"
            + f"{reason}\n\n"
            + self.tr("You can still hand the path to the agent, or open it with a system app.")
        )
        self.info.setText(self.tr("{} · {:,} bytes · not previewable").format(kind, size))
        self.status.setText(reason)
        self.open_external.show()
        self.reveal.show()

    def open_with_system(self):
        try:
            path = Workspace(self.root).path(self.name)
        except (RelayError, OSError) as exc:
            self.status.setText(str(exc))
            return
        if not path.exists():
            self.status.setText(self.tr("The file is gone and cannot be opened."))
            return
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
            QMessageBox.information(
                self,
                self.tr("No app available"),
                self.tr("No app on this system can open {}.").format(
                    path.suffix or self.tr("this format")
                ),
            )

    def reveal_file(self):
        try:
            path = Workspace(self.root).path(self.name)
        except (RelayError, OSError) as exc:
            self.status.setText(str(exc))
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent)))

    def save(self):
        if not self.editable:
            self.status.setText(self.tr("This file cannot be edited here."))
            return
        text = self.edit.toPlainText()
        try:
            ws = Workspace(self.root)
            current = ws.read(self.name)
            if current != self.loaded:
                choice = QMessageBox.question(
                    self,
                    self.tr("File changed on disk"),
                    self.tr("{} changed after it was opened. Overwrite?").format(self.name),
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                )
                if choice != QMessageBox.StandardButton.Yes:
                    return
            data = encode_text(text, current)
            ws.apply([Change(path=self.name, before=current, after=data)])
            self.loaded = data
            self.create = False
            self.edit.document().setModified(False)
            self.saved.emit()
            self.status.setText(self.tr("Saved ") + self.name)
        except (RelayError, OSError) as exc:
            self.status.setText(str(exc))
            QMessageBox.warning(self, self.tr("Save failed"), str(exc))

    def keyPressEvent(self, event):
        if (
            event.key() == Qt.Key.Key_S
            and event.modifiers() & Qt.KeyboardModifier.ControlModifier
        ):
            self.save()
            return
        super().keyPressEvent(event)
