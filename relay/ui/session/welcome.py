"""空会话的视觉引导。输入操作由 ComposerBar 处理。"""

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from .. import theme
from ..widgets.motion import ActionButton


class WorkflowMark(QWidget):
    """小型工作流示意图，与看板上的节点连线一致。"""

    def __init__(self):
        super().__init__()
        self.setFixedSize(220, 88)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        for x in range(5, 220, 14):
            for y in range(8, 85, 14):
                painter.setBrush(QColor("#dce6e7"))
                painter.drawEllipse(QPointF(x, y), 1.15, 1.15)
        painter.setPen(QPen(QColor("#94bcb5"), 1.6))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for y in (24, 64):
            path = QPainterPath(QPointF(55, y))
            path.cubicTo(83, y, 65, 44, 91, 44)
            path.lineTo(129, 44)
            path.cubicTo(155, 44, 137, y, 165, y)
            painter.drawPath(path)
        for x, y, icon in [
            (42, 24, "file-code"),
            (42, 64, "message-square"),
            (178, 24, "check"),
            (178, 64, "file-text"),
            (110, 44, "workflow"),
        ]:
            main = x == 110
            r = 22 if main else 14
            size = 24 if main else 15
            painter.setPen(QPen(QColor(theme.ACCENT if main else "#d6e2e3"), 1))
            painter.setBrush(QColor(theme.ACCENT if main else "#ffffff"))
            painter.drawRoundedRect(QRectF(x - r, y - r, r * 2, r * 2), r * 0.34, r * 0.34)
            tint = "#ffffff" if main else theme.ACCENT if icon == "check" else "#516378"
            theme.icon(icon, tint, size).paint(
                painter, x - size // 2, y - size // 2, size, size
            )


class Welcome(QWidget):
    def __init__(self):
        super().__init__()
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 10)
        box.setSpacing(12)
        self.title = QLabel("今天想完成什么？")
        self.title.setObjectName("Hero")
        self.mark = WorkflowMark()
        self.logo = QLabel()
        self.logo.setPixmap(theme.icon("message-square", theme.ACCENT, 38).pixmap(38, 38))
        self.tip = QLabel("直接点名 CLI，或点「任务指派」。确认后才会启动成员。")
        self.tip.setObjectName("Muted")
        self.tip.setWordWrap(False)
        self.tip.setAlignment(Qt.AlignmentFlag.AlignCenter)
        for part in (self.mark, self.logo, self.title, self.tip):
            box.addWidget(part, 0, Qt.AlignmentFlag.AlignHCenter)
        self.set_free(False)

    def set_free(self, free):
        self.mark.setVisible(not free)
        self.logo.setVisible(free)
        self.tip.setVisible(free)
        self.title.setText("想把什么交给团队？" if free else "今天想完成什么？")


class DelegateGuide(QWidget):
    chosen = Signal(str)

    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 8, 20, 18)
        layout.setSpacing(8)
        label = QLabel("试着这样说")
        label.setObjectName("Dim")
        layout.addWidget(label, 0, Qt.AlignmentFlag.AlignCenter)
        self.row = QHBoxLayout()
        self.row.setSpacing(8)
        self.row.addStretch(1)
        self.buttons = []
        for icon in ("search", "file-code", "list-checks"):
            button = ActionButton()
            button.setObjectName("Project")
            theme.set_icon(button, icon, theme.ACCENT, 14)
            button.clicked.connect(
                lambda _=False, b=button: self.chosen.emit(b.property("example"))
            )
            self.buttons.append(button)
            self.row.addWidget(button)
        self.row.addStretch(1)
        layout.addLayout(self.row)
        self.hide()

    def examples(self, names):
        first = names[0] if names else "Codex"
        other = names[1] if len(names) > 1 else first
        labels = [
            (
                f"让 {first} 读项目",
                f"让 {first} 只读检查项目结构，告诉我最值得先改的一处，并给出文件位置。",
            ),
            (
                "分工开发",
                f"请让 {first} 实现搜索功能，让 {other} 独立准备测试。先确认两边的文件范围。",
            ),
            (
                "独立评审",
                f"请另开一个 {other} 只读会话，检查刚才的方案，找出一个能推翻结论的反例。",
            ),
        ]
        for b, (label, text) in zip(self.buttons, labels, strict=True):
            b.setText(label)
            b.setToolTip(text + "（点击填入草稿）")
            b.setProperty("example", text)
