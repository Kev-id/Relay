"""首页快捷场景。直接装载真实工作流，点击本身不发起调用。"""

from dataclasses import dataclass

from PySide6.QtCore import QEasingCurve, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .. import theme
from ..widgets.common import Elided
from ..widgets.motion import ActionButton, reduced


@dataclass(frozen=True)
class Scenario:
    flow: str
    title: str
    subtitle: str
    icon: str
    color: str


PAGES = (
    (
        Scenario("联合评审", "比较两种方案", "独立构思，再相互质疑", "git-branch", "#117d71"),
        Scenario(
            "开发与评审", "开发一个功能", "设计、实现、测试与审查", "file-code", "#4565b1"
        ),
        Scenario("调研与写作", "撰写一份报告", "整理材料，起草并复核", "pencil", "#a46a30"),
    ),
    (
        Scenario(
            "深度评审", "找出方案漏洞", "合并观点，交叉检查风险", "list-checks", "#4565b1"
        ),
        Scenario("数模竞赛", "完成建模练习", "讨论、实验、写作与复核", "brain", "#7953a4"),
        Scenario("直接处理", "修改项目文件", "描述修改，检查文件差异", "file-text", "#117d71"),
    ),
)


class ScenarioCard(ActionButton):
    def __init__(self, scene):
        super().__init__()
        self.setObjectName("Scenario")
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        self.setAccessibleName(scene.title + "，" + scene.subtitle)
        self.setToolTip(f"载入「{scene.flow}」 · {scene.subtitle}")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(15, 13, 14, 14)
        layout.setSpacing(4)
        head = QHBoxLayout()
        icon = QLabel()
        icon.setFixedSize(28, 28)
        icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon.setStyleSheet(f"background:{theme.tint(scene.color, 0.10)}; border-radius:8px;")
        icon.setPixmap(theme.icon(scene.icon, scene.color, 17).pixmap(17, 17))
        arrow = QLabel()
        arrow.setPixmap(theme.icon("arrow-right", theme.DIM, 16).pixmap(16, 16))
        head.addWidget(icon)
        head.addStretch()
        head.addWidget(arrow)
        layout.addLayout(head)
        layout.addSpacing(2)
        for value, name in ((scene.title, "CardTitle"), (scene.subtitle, "Muted")):
            label = Elided(value)
            label.setObjectName(name)
            layout.addWidget(label)
        for child in self.findChildren(QLabel):
            child.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)


class ScenarioCarousel(QWidget):
    chosen = Signal(str)

    def __init__(self, editor):
        super().__init__()
        self.editor = editor
        self.index = 0
        self.paused = False
        self.pages = []
        self.cards = {}
        self.setMaximumWidth(780)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(5)
        caption = QHBoxLayout()
        caption.setSpacing(2)
        title = QLabel("试试这些工作流")
        title.setObjectName("Muted")
        caption.addWidget(title)
        caption.addStretch()
        self.indicator = QLabel()
        self.indicator.setObjectName("Dim")
        caption.addWidget(self.indicator)
        caption.addSpacing(5)
        for direction, icon, name in (
            (-1, "arrow-left", "上一组场景"),
            (1, "arrow-right", "下一组场景"),
        ):
            button = ActionButton()
            button.setObjectName("Tool")
            button.setFixedSize(28, 28)
            button.setAccessibleName(name)
            button.setToolTip(name)
            theme.set_icon(button, icon, theme.TEXT2, 14)
            button.clicked.connect(lambda _=False, d=direction: self.step(d))
            caption.addWidget(button)
        box.addLayout(caption)
        self.viewport = QWidget()
        self.viewport.setFixedHeight(111)
        box.addWidget(self.viewport)
        for group in PAGES:
            page = QWidget(self.viewport)
            row = QHBoxLayout(page)
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(12)
            for scene in group:
                card = ScenarioCard(scene)
                card.clicked.connect(lambda _=False, key=scene.flow: self.chosen.emit(key))
                row.addWidget(card, 1)
                self.cards[scene.flow] = card
            self.pages.append(page)
        self.animation = QVariantAnimation(self)
        self.animation.setDuration(285)
        self.animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.animation.valueChanged.connect(self._slide)
        self.animation.finished.connect(self._layout_pages)
        self.timer = QTimer(self)
        self.timer.setInterval(9500)
        self.timer.timeout.connect(self._auto)
        editor.textChanged.connect(self.sync_timer)
        QApplication.instance().applicationStateChanged.connect(self.sync_timer)
        self._layout_pages()

    def _layout_pages(self):
        for i, page in enumerate(self.pages):
            page.setGeometry(self.viewport.rect())
            page.setVisible(i == self.index)
            page.setEnabled(i == self.index)
        self.indicator.setText(f"{self.index + 1} / {len(self.pages)}")

    def sync_timer(self):
        active = self.isVisible() and self.window().isActiveWindow()
        if active and not self.paused and not reduced() and self.editor.document().isEmpty():
            self.timer.start()
        else:
            self.timer.stop()

    def _auto(self):
        focus = QApplication.focusWidget()
        if (
            self.underMouse()
            or (focus and self.isAncestorOf(focus))
            or QApplication.activePopupWidget()
        ):
            return
        if self.window().isActiveWindow() and not getattr(self.window(), "quick_menu", None):
            self.step(1, manual=False)

    def step(self, direction=1, *, manual=True):
        if manual:
            self.paused = True
            self.timer.stop()
        self.animation.stop()
        self._layout_pages()
        self.outgoing = self.pages[self.index]
        self.index = (self.index + direction) % len(self.pages)
        if reduced() or not self.isVisible():
            self._layout_pages()
            return
        self.distance = direction * (self.viewport.width() + 12)
        self.incoming = self.pages[self.index]
        self._slide(0.0)
        self.incoming.setEnabled(True)
        self.incoming.show()
        self.animation.setStartValue(0.0)
        self.animation.setEndValue(1.0)
        self.animation.start()

    def _slide(self, value):
        offset = round(self.distance * value)
        self.outgoing.move(-offset, 0)
        self.incoming.move(self.distance - offset, 0)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.animation.stop()
        self._layout_pages()

    def showEvent(self, event):
        super().showEvent(event)
        self._layout_pages()
        self.sync_timer()

    def hideEvent(self, event):
        self.animation.stop()
        self.timer.stop()
        super().hideEvent(event)
