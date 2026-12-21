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
        self.save_button = QPushButton("保存")
        theme.set_icon(self.save_button, "save", "#ffffff", 15)
        self.save_button.setObjectName("Primary")
        self.save_button.setToolTip("Ctrl+S")
        self.save_button.clicked.connect(self.save)
        self.attach = QPushButton("加入对话")
        self.attach.setObjectName("Primary")
        self.attach.setToolTip("加入当前草稿，发送时读取文件的最新内容")
        self.attach.clicked.connect(self.attach_requested.emit)
        self.attach.hide()
        reload_button = QPushButton("重新载入")
        theme.set_icon(reload_button, "refresh-cw", theme.TEXT2, 15)
        reload_button.clicked.connect(self.load)
        self.open_external = QPushButton("用系统应用打开")
        theme.set_icon(self.open_external, "external-link", theme.TEXT2, 15)
        self.open_external.setObjectName("Ghost")
        self.open_external.setToolTip("Office、PDF、图片等格式交给系统里的应用")
        self.open_external.clicked.connect(self.open_with_system)
        self.reveal = QPushButton("在文件夹中显示")
        theme.set_icon(self.reveal, "folder-open", theme.TEXT2, 15)
        self.reveal.setObjectName("Ghost")
        self.reveal.clicked.connect(self.reveal_file)
        close = QPushButton("关闭")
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
            "文件尚未保存",
            f"保存对 {self.name} 的修改吗？",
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
            self._fallback(str(exc), 0, "无法读取")
            return
        if data is None and not self.create:
            self._fallback("文件不存在，可能已被移动或删除。", 0, "文件不存在")
            return
        size = len(data or b"")
        suffix = Path(self.name).suffix.lower().lstrip(".") or "无扩展名"
        self.reveal.show()
        if kind := document_kind(self.name):
            try:
                text = extract(self.name, data or b"")
            except (RelayError, OSError) as exc:
                self._fallback(str(exc), size, suffix)
                return
            self._readonly(
                text,
                f"{kind} · {len(text):,} 字符 · {size:,} 字节 · 只读预览",
                f"{kind} 只读预览，仅供参考。Agent 会自行读取原文件。",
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
        self.info.setText(f"{len(text):,} 字符 · {size:,} 字节")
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
            "Relay 不能在这里预览这个文件。\n"
            f"类型：{kind} · 大小：{size:,} 字节\n\n"
            f"{reason}\n\n"
            "仍可将路径交给 Agent 查阅，或用系统应用打开。"
        )
        self.info.setText(f"{kind} · {size:,} 字节 · 不可预览")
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
            self.status.setText("文件不存在，无法打开。")
            return
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
            QMessageBox.information(
                self,
                "没有可用的应用",
                f"系统里没有找到能打开 {path.suffix or '这个格式'} 的应用。",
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
            self.status.setText("当前文件不可在此编辑。")
            return
        text = self.edit.toPlainText()
        try:
            ws = Workspace(self.root)
            current = ws.read(self.name)
            if current != self.loaded:
                choice = QMessageBox.question(
                    self,
                    "文件已被其他程序修改",
                    f"{self.name} 在打开后发生了变化，是否覆盖？",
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
            self.status.setText("已保存 " + self.name)
        except (RelayError, OSError) as exc:
            self.status.setText(str(exc))
            QMessageBox.warning(self, "保存失败", str(exc))

    def keyPressEvent(self, event):
        if (
            event.key() == Qt.Key.Key_S
            and event.modifiers() & Qt.KeyboardModifier.ControlModifier
        ):
            self.save()
            return
        super().keyPressEvent(event)
