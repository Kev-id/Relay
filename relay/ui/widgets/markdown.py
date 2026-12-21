"""会话、结果和节点共用的只读 Markdown 文档。"""

from PySide6.QtCore import Qt
from PySide6.QtGui import (
    QColor,
    QDesktopServices,
    QPainter,
    QTextBlockFormat,
    QTextCharFormat,
    QTextCursor,
    QTextDocument,
    QTextFormat,
)
from PySide6.QtWidgets import QTextBrowser

from .. import theme
from .syntax import paint

PROP = QTextFormat.Property


def _inline_code(cursor, block):
    spans = []
    it = block.begin()
    while not it.atEnd():
        fragment = it.fragment()
        if fragment.charFormat().fontFixedPitch():
            spans.append((fragment.position(), fragment.length()))
        it += 1
    if not spans:
        return
    fmt = QTextCharFormat()
    fmt.setFont(theme.mono_font(14))
    fmt.setForeground(QColor(theme.ACCENT_DARK))
    fmt.setBackground(QColor(theme.ACCENT_BG))
    for position, length in spans:
        cursor.setPosition(position)
        cursor.setPosition(position + length, QTextCursor.MoveMode.KeepAnchor)
        cursor.mergeCharFormat(fmt)


def _language(block):
    if not block.isValid():
        return None
    style = block.blockFormat()
    return style.stringProperty(PROP.BlockCodeLanguage) if style.nonBreakableLines() else None


def _code_block(cursor, block, language, highlight):
    start = block.position()
    lines = []
    while _language(block) == language:
        cursor.setPosition(block.position())
        style = block.blockFormat()
        style.setLeftMargin(12)
        style.setRightMargin(10)
        if not lines:
            style.setTopMargin(10)
        if _language(block.next()) != language:
            style.setBottomMargin(12)
        style.setNonBreakableLines(False)
        style.setLineHeight(140, QTextBlockFormat.LineHeightTypes.ProportionalHeight.value)
        cursor.setBlockFormat(style)
        lines.append(block.text())
        last = block
        end = block.position() + block.length() - 1
        block = block.next()
    if end <= start:
        return last
    cursor.setPosition(start)
    cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
    fmt = QTextCharFormat()
    fmt.setFont(theme.mono_font(14))
    fmt.setForeground(QColor(theme.TEXT))
    cursor.mergeCharFormat(fmt)
    if highlight:
        paint(cursor, start, language, "\n".join(lines))
    return last


def decorate(doc):
    """Qt 原生 Markdown 不应用 HTML 的 CSS，直接修改文档格式来保留选择、查找与复制。"""
    cursor = QTextCursor(doc)
    ranges = []
    cursor.beginEditBlock()
    try:
        block = doc.begin()
        while block.isValid():
            language = _language(block)
            if language is not None:
                end = _code_block(cursor, block, language, doc.characterCount() < 32_000)
                ranges.append((block, end))
                block = end.next()
                continue
            cursor.setPosition(block.position())
            style = block.blockFormat()
            if style.headingLevel() and block.position():
                style.setTopMargin(14)
            if style.intProperty(PROP.BlockQuoteLevel):
                style.setBackground(QColor(theme.ACCENT_BG))
                style.setLeftMargin(14)
                style.setRightMargin(8)
            style.setBottomMargin(3 if block.textList() else 8)
            style.setLineHeight(
                theme.line_height_percent(),
                QTextBlockFormat.LineHeightTypes.ProportionalHeight.value,
            )
            cursor.setBlockFormat(style)
            _inline_code(cursor, block)
            block = block.next()
    finally:
        cursor.endEditBlock()
    return ranges


class Markdown(QTextBrowser):
    """模型输出按 Markdown 渲染，外部链接交给系统浏览器。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setOpenExternalLinks(False)
        self.setOpenLinks(False)
        self.anchorClicked.connect(
            lambda url: (
                QDesktopServices.openUrl(url) if url.scheme() in {"https", "http"} else None
            )
        )
        self.setFont(theme.font(theme.BASE))
        self.setLineWrapMode(QTextBrowser.LineWrapMode.WidgetWidth)
        self.document().setDefaultFont(self.font())
        self.code_ranges = []

    def loadResource(self, kind, url):
        # 不根据模型返回的 Markdown 自动加载本地文件和外部资源。
        return None

    def show_text(self, text: str):
        self.code_ranges = []
        fmt = QTextDocument.MarkdownFeature
        doc = self.document()
        doc.setMarkdown(text or "", fmt.MarkdownDialectGitHub | fmt.MarkdownNoHTML)
        if not text or doc.blockCount() > 600:
            return
        self.code_ranges = decorate(doc)
        self.moveCursor(QTextCursor.MoveOperation.Start)

    def headings(self) -> list[tuple[int, str, int]]:
        """提取标题的层级、文字与块位置，供目录与跳转使用。"""
        result = []
        block = self.document().begin()
        while block.isValid():
            level = block.blockFormat().headingLevel()
            if level > 0:
                text = block.text().strip()
                if text:
                    result.append((level, text, block.position()))
            block = block.next()
        return result

    def go_to(self, position: int):
        """把光标移到指定块并滚动到可见位置。"""
        cursor = QTextCursor(self.document())
        cursor.setPosition(position)
        self.setTextCursor(cursor)
        self.ensureCursorVisible()
        self.setFocus()

    def paintEvent(self, event):
        if self.code_ranges:
            layout = self.document().documentLayout()
            shift = self.verticalScrollBar().value()
            with QPainter(self.viewport()) as painter:
                painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(theme.SURFACE2))
                for start, end in self.code_ranges:
                    if not start.isValid() or not end.isValid():
                        continue
                    rect = layout.blockBoundingRect(start).united(layout.blockBoundingRect(end))
                    rect.translate(0, -shift)
                    rect.adjust(-11, -4, 9, 4)
                    if rect.intersects(event.rect().toRectF()):
                        painter.drawRoundedRect(rect, 6, 6)
        super().paintEvent(event)

    def wheelEvent(self, event):
        # 详情面板内滚动时保持页面本身不抖动
        super().wheelEvent(event)
        event.accept()
