"""对话正文、复制工具和消息定位。查找时才加载命中的历史页。"""

import re
from pathlib import Path

from PySide6.QtCore import QEvent, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QTextCursor
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QSizePolicy,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)
from shiboken6 import isValid

from .. import theme
from ..widgets.flyout import Flyout
from ..widgets.markdown import Markdown
from ..widgets.motion import ActionButton
from .immersive import HeadingList, ImmersiveReader


class Reply(Markdown):
    """宽度变化时用当前视口重排，长回复仍可滚动。"""

    height_changed = Signal(bool)

    def __init__(self, text: str, *, plain=False, limit=510):
        super().__init__()
        self.limit = limit
        self.expanded = False
        self.source = text
        self.tools = None
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.document().setDocumentMargin(0)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        if plain:
            self.setPlainText(text)
        else:
            self.show_text(text)
        self.document().documentLayout().documentSizeChanged.connect(self._fit)
        self._fit()

    def contextMenuEvent(self, event):
        menu = self.build_menu(self.textCursor().selectedText())
        menu.exec(event.globalPos())

    def build_menu(self, selected: str) -> QMenu:
        menu = QMenu(self)
        selection = selected.replace("\u2029", "\n").strip()
        if selection:
            menu.addAction(
                self.tr("Copy selection"), lambda: QApplication.clipboard().setText(selection)
            )
            if self.tools is not None:
                menu.addAction(self.tr("Save to inbox"), lambda: self.tools.collect(selection))
        menu.addAction(
            self.tr("Copy all"), lambda: QApplication.clipboard().setText(self.source)
        )
        if self.tools is not None:
            menu.addAction(self.tr("Save this reply"), self.tools.bookmark_whole)
            menu.addAction(self.tr("Export as Markdown"), self.tools.export)
        return menu

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()

    def _fit(self):
        h = int(self.document().size().height()) + 10
        self.height_changed.emit(h > self.limit)
        self.setFixedHeight(max(32, min(18000 if self.expanded else self.limit, h)))

    def toggle(self):
        self.expanded = not self.expanded
        self._fit()

    def wheelEvent(self, event):
        if self.verticalScrollBar().maximum() == 0:
            event.ignore()
        else:
            super().wheelEvent(event)


class LiveReply(Reply):
    """临时正文按增量插入，完成时由正式的 Markdown 回答替换。"""

    def __init__(self):
        super().__init__("", plain=True)
        self.source = ""
        self.setAccessibleName(self.tr("Reply being generated"))

    def display(self, text: str):
        if text == self.source:
            return
        bar = self.verticalScrollBar()
        follow = bar.maximum() - bar.value() < 30 and not self.textCursor().hasSelection()
        if text.startswith(self.source):
            cursor = QTextCursor(self.document())
            cursor.movePosition(QTextCursor.MoveOperation.End)
            cursor.insertText(text[len(self.source) :])
        else:
            self.setPlainText(text)
        self.source = text
        if follow:
            bar.setValue(bar.maximum())


def code_blocks(text):
    """只复制围栏内部，不带 Markdown 标记或语言名。"""
    current = None
    lines = []
    blocks = []
    for line in text.splitlines():
        if current:
            fence, language = current
            stripped = line.strip()
            if len(stripped) >= len(fence) and not stripped.strip(fence[0]):
                blocks.append((language, "\n".join(lines)))
                current = None
                lines = []
            else:
                lines.append(line)
        elif match := re.match(r"^ {0,3}(`{3,}|~{3,})\s*(.*)$", line):
            current = match.groups()
    return blocks


def reply_title():
    title = QLabel("Relay")
    title.setStyleSheet(f"font-size:13px; color:{theme.ACCENT}; font-weight:700;")
    return title


class ReplyTools(QWidget):
    """常驻的标题与展开行，加上悬停回复时出现的操作行。"""

    quote_requested = Signal(str)
    bookmark_requested = Signal(str, str)  # text, source label

    def __init__(self, reply, source, *, title=None, quote=True):
        super().__init__()
        self.reply = reply
        self.source = source
        self.reader = None
        self._flyout = None
        reply.tools = self
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(4)
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(4)
        label = title or reply_title()
        self.source_label = label.text() if isinstance(label, QLabel) else "Relay"
        head.addWidget(label, 1)
        self.expand = self._tool(self.tr("Expand"), "maximize-2")
        self.expand.setVisible(reply.document().size().height() + 10 > reply.limit)
        reply.height_changed.connect(self.expand.setVisible)
        self.expand.clicked.connect(reply.toggle)
        self.expand.clicked.connect(
            lambda: self.expand.setText(
                self.tr("Collapse") if reply.expanded else self.tr("Expand")
            )
        )
        head.addWidget(self.expand)
        box.addLayout(head)

        self.actions = QWidget()
        row = QHBoxLayout(self.actions)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        row.addStretch(1)
        self.toc = self._icon_tool(self.tr("Outline"), "list-checks")
        self.toc.setVisible(len(reply.headings()) >= 3)
        self.toc.clicked.connect(self._open_toc)
        row.addWidget(self.toc)
        self.reader_button = self._icon_tool(self.tr("Focus reading"), "eye")
        self.reader_button.setVisible(len(source) >= 400 or len(reply.headings()) >= 3)
        self.reader_button.clicked.connect(self._open_reader)
        row.addWidget(self.reader_button)
        blocks = code_blocks(source)
        if blocks:
            self.code = self._icon_tool(self.tr("Copy code"), "file-code")
            if len(blocks) == 1:
                self.code.clicked.connect(lambda: self._copy_text(self.code, blocks[0][1]))
            else:
                menu = QMenu(self.code)
                for i, (lang, content) in enumerate(blocks, 1):
                    menu.addAction(
                        f"{i}  ·  {lang[:20] or self.tr('code')}",
                        lambda _=False, c=content: self._copy_text(self.code, c),
                    )
                self.code.setMenu(menu)
            row.addWidget(self.code)
        self.copy = self._icon_tool(self.tr("Copy all"), "copy")
        self.copy.clicked.connect(lambda: self._copy_text(self.copy, source))
        row.addWidget(self.copy)
        self.quote = self._icon_tool(self.tr("Quote to input"), "message-square")
        self.quote.setVisible(quote)
        self.quote.clicked.connect(lambda: self.quote_requested.emit(source))
        row.addWidget(self.quote)
        self.bookmark = self._icon_tool(self.tr("Save this reply"), "save")
        self.bookmark.clicked.connect(self.bookmark_whole)
        row.addWidget(self.bookmark)
        self.export_button = self._icon_tool(self.tr("Export as Markdown"), "download")
        self.export_button.clicked.connect(self.export)
        row.addWidget(self.export_button)
        head.addWidget(self.actions)
        self.setMinimumHeight(self.actions.sizeHint().height())

        self.actions.hide()
        self._hover_timer = QTimer(self)
        self._hover_timer.setSingleShot(True)
        self._hover_timer.timeout.connect(self.actions.hide)
        reply.viewport().installEventFilter(self)
        reply.destroyed.connect(lambda _obj=None: setattr(self, "reply", None))

    def enterEvent(self, event):
        super().enterEvent(event)
        self._hover_show()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self._hover_hide()

    def eventFilter(self, watched, event):
        if self.reply is not None and isValid(self.reply) and watched is self.reply.viewport():
            if event.type() == QEvent.Type.Enter:
                self._hover_show()
            elif event.type() == QEvent.Type.Leave:
                self._hover_hide()
        return False

    def _hover_show(self):
        self._hover_timer.stop()
        if self.actions.isHidden():
            self.actions.show()

    def _hover_hide(self):
        self._hover_timer.start(240)

    def bookmark_whole(self):
        self.bookmark_requested.emit(self.source, self.source_label)
        self._flash(self.bookmark)

    def collect(self, text):
        self.bookmark_requested.emit(text, self.source_label)
        self._flash(self.bookmark)

    def export(self):
        path, _ = QFileDialog.getSaveFileName(
            self, self.tr("Export reply"), "Reply.md", self.tr("Markdown files (*.md)")
        )
        if not path:
            return
        try:
            Path(path).write_text(self.source, encoding="utf-8")
        except OSError as exc:
            QMessageBox.warning(self, self.tr("Export failed"), str(exc))

    def _open_toc(self):
        if self._flyout is not None:
            self._flyout.hide()
            return
        self._flyout = Flyout(self.toc)
        self._flyout.dismissed.connect(lambda: setattr(self, "_flyout", None))
        listing = HeadingList()
        listing.load(self.reply.headings())
        listing.jumped.connect(self.reply.go_to)
        listing.jumped.connect(lambda _position: self._flyout.hide())
        box = QVBoxLayout(self._flyout)
        box.setContentsMargins(6, 6, 6, 6)
        box.addWidget(listing)
        self._flyout.reveal(250, 300)

    def _open_reader(self):
        if self.reader is None:
            self.reader = ImmersiveReader(self.source, self.window())
            self.reader.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
            self.reader.destroyed.connect(lambda _obj=None: setattr(self, "reader", None))
        self.reader.show()
        self.reader.raise_()
        self.reader.activateWindow()

    @staticmethod
    def _tool(text, icon):
        button = ActionButton(text)
        button.setObjectName("Tool")
        button.setStyleSheet("padding: 3px 6px; font-size: 12px;")
        theme.set_icon(button, icon, theme.MUTED, 14)
        button.reset = QTimer(button)
        button.reset.setSingleShot(True)
        button.reset.timeout.connect(lambda: button.setText(text))
        return button

    @staticmethod
    def _icon_tool(tip, icon):
        button = ActionButton()
        button.setObjectName("Tool")
        button.setToolTip(tip)
        button.setAccessibleName(tip)
        button.setStyleSheet("padding: 3px 7px;")
        theme.set_icon(button, icon, theme.MUTED, 14)
        button.reset = QTimer(button)
        button.reset.setSingleShot(True)
        button.reset.timeout.connect(lambda: theme.set_icon(button, icon, theme.MUTED, 14))
        return button

    @staticmethod
    def _copy_text(button, text):
        QApplication.clipboard().setText(text)
        ReplyTools._flash(button)

    @staticmethod
    def _flash(button, icon="check"):
        theme.set_icon(button, icon, theme.GREEN, 14)
        if button.reset.isActive():
            button.reset.stop()
        button.reset.start(1300)


class ConversationFind(QWidget):
    def __init__(self, thread):
        super().__init__()
        self.thread = thread
        self.matches = []
        self.index = 0
        row = QHBoxLayout(self)
        row.setContentsMargins(18, 5, 16, 4)
        row.addStretch()
        self.input = QLineEdit()
        self.input.setObjectName("SessionSearch")
        self.input.setClearButtonEnabled(True)
        self.input.setMinimumWidth(170)
        self.input.setMaximumWidth(340)
        self.input.installEventFilter(self)
        self.input.textChanged.connect(self._search)
        self.input.returnPressed.connect(lambda: self.move_match(1))
        row.addWidget(self.input, 2)
        self.counter = QLabel()
        self.counter.setObjectName("Muted")
        row.addWidget(self.counter)
        self.nav_buttons = []
        for icon, key, slot in (
            ("arrow-left", "previous", lambda: self.move_match(-1)),
            ("arrow-right", "next", lambda: self.move_match(1)),
            ("x", "close", self.dismiss),
        ):
            button = ActionButton()
            button.setObjectName("Tool")
            theme.set_icon(button, icon, theme.MUTED, 15)
            button.clicked.connect(slot)
            row.addWidget(button)
            self.nav_buttons.append((button, key))
        self.retranslate()
        from ... import i18n

        i18n.bind(self)
        self.hide()

    def retranslate(self):
        self.input.setPlaceholderText(self.tr("Find in messages · Enter for next"))
        titles = {
            "previous": self.tr("Previous"),
            "next": self.tr("Next"),
            "close": self.tr("Close"),
        }
        for button, key in self.nav_buttons:
            button.setToolTip(titles[key])
            button.setAccessibleName(titles[key])

    def open(self):
        self.show()
        self.input.setFocus()
        self.input.selectAll()

    def dismiss(self):
        self.input.clear()
        self.hide()

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.KeyPress:
            if event.key() == Qt.Key.Key_Escape:
                self.dismiss()
                return True
            if (
                event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
                and event.modifiers() & Qt.KeyboardModifier.ShiftModifier
            ):
                self.move_match(-1)
                return True
        return super().eventFilter(watched, event)

    def _clear_marks(self):
        for widget in self.thread.entries:
            if isinstance(widget, Reply):
                widget.setExtraSelections([])
        if self.thread.result and self.thread.result.answers.reply:
            self.thread.result.answers.reply.setExtraSelections([])

    def _search(self):
        self._clear_marks()
        self.index = 0
        self.matches = []
        self.counter.clear()
        query = self.input.text().strip().casefold()
        if not query or not self.thread.run:
            return
        self.matches = [i for i, text in self.thread.searchable() if query in text.casefold()]
        self.index = max(0, len(self.matches) - 1)
        self.move_match(0)

    def move_match(self, delta):
        if not self.matches:
            self.counter.setText(self.tr("No matches"))
            return
        self._clear_marks()
        self.index = (self.index + delta) % len(self.matches)
        self.counter.setText(f"{self.index + 1} / {len(self.matches)}")
        index = self.matches[self.index]
        thread = self.thread
        widget = thread.reveal_entry(index)
        if not widget:
            return
        position = 0
        if isinstance(widget, Reply):
            cursor = widget.document().find(self.input.text().strip())
            if not cursor.isNull():
                mark = QTextEdit.ExtraSelection()
                mark.cursor = cursor
                mark.format.setBackground(QColor("#ffe8a3"))
                widget.setExtraSelections([mark])
                widget.setTextCursor(cursor)
                widget.ensureCursorVisible()
                position = widget.cursorRect().center().y()

        def reveal():
            thread.ensureVisible(
                0, widget.mapTo(thread.body, widget.rect().topLeft()).y() + position, 0, 68
            )

        QTimer.singleShot(0, widget, reveal)
