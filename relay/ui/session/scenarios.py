"""首页快捷场景。直接装载真实工作流，点击本身不发起调用。"""

from dataclasses import dataclass

from PySide6.QtCore import (
    QT_TRANSLATE_NOOP,
    QCoreApplication,
    QEasingCurve,
    Qt,
    QTimer,
    QVariantAnimation,
    Signal,
)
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

# 场景码 -> 内置流程名。流程名是持久化数据（模板 JSON / 数据库），保持中文。
FLOW_NAMES = {
    "collaborative-review": "联合评审",
    "dev-review": "开发与评审",
    "research-writing": "调研与写作",
    "deep-review": "深度评审",
    "math-modeling": "数模竞赛",
    "direct-task": "直接处理",
}


@dataclass(frozen=True)
class Scenario:
    flow: str
    title: str
    subtitle: str
    name: str
    icon: str
    color: str


def _label(source):
    return QCoreApplication.translate("scenarios", source)


PAGES = (
    (
        Scenario(
            "collaborative-review",
            QT_TRANSLATE_NOOP("scenarios", "Collaborative review"),
            QT_TRANSLATE_NOOP("scenarios", "Compare two approaches"),
            QT_TRANSLATE_NOOP("scenarios", "Draft independently, then challenge each other"),
            "git-branch",
            "#117d71",
        ),
        Scenario(
            "dev-review",
            QT_TRANSLATE_NOOP("scenarios", "Build a feature"),
            QT_TRANSLATE_NOOP("scenarios", "Design, implement, test and review"),
            QT_TRANSLATE_NOOP("scenarios", "Develop & review"),
            "file-code",
            "#4565b1",
        ),
        Scenario(
            "research-writing",
            QT_TRANSLATE_NOOP("scenarios", "Write a report"),
            QT_TRANSLATE_NOOP("scenarios", "Gather material, draft, then verify"),
            QT_TRANSLATE_NOOP("scenarios", "Research & writing"),
            "pencil",
            "#a46a30",
        ),
    ),
    (
        Scenario(
            "deep-review",
            QT_TRANSLATE_NOOP("scenarios", "Find gaps in a plan"),
            QT_TRANSLATE_NOOP("scenarios", "Merge views, cross-check risks"),
            QT_TRANSLATE_NOOP("scenarios", "Deep review"),
            "list-checks",
            "#4565b1",
        ),
        Scenario(
            "math-modeling",
            QT_TRANSLATE_NOOP("scenarios", "Work a modeling problem"),
            QT_TRANSLATE_NOOP("scenarios", "Discuss, experiment, write and verify"),
            QT_TRANSLATE_NOOP("scenarios", "Math modeling"),
            "brain",
            "#7953a4",
        ),
        Scenario(
            "direct-task",
            QT_TRANSLATE_NOOP("scenarios", "Change project files"),
            QT_TRANSLATE_NOOP("scenarios", "Describe the change, review the diff"),
            QT_TRANSLATE_NOOP("scenarios", "Direct task"),
            "file-text",
            "#117d71",
        ),
    ),
)


class ScenarioCard(ActionButton):
    def __init__(self, scene):
        super().__init__()
        self.scene = scene
        self.setObjectName("Scenario")
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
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
        self.title = Elided()
        self.title.setObjectName("CardTitle")
        self.subtitle = Elided()
        self.subtitle.setObjectName("Muted")
        layout.addWidget(self.title)
        layout.addWidget(self.subtitle)
        for child in self.findChildren(QLabel):
            child.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.retranslate()

    def retranslate(self):
        title = _label(self.scene.title)
        subtitle = _label(self.scene.subtitle)
        self.title.set_full(title)
        self.subtitle.set_full(subtitle)
        self.setAccessibleName(title + ", " + subtitle)
        self.setToolTip(
            QCoreApplication.translate("ScenarioCard", 'Load "{}" · {}').format(
                _label(self.scene.name), subtitle
            )
        )


class ScenarioCarousel(QWidget):
    chosen = Signal(str)

    def __init__(self, editor):
        super().__init__()
        self.editor = editor
        self.index = 0
        self.paused = False
        self.menu_open = False
        self.pages = []
        self.cards = {}
        self.setMaximumWidth(780)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(5)
        caption = QHBoxLayout()
        caption.setSpacing(2)
        self.caption = QLabel()
        self.caption.setObjectName("Muted")
        caption.addWidget(self.caption)
        caption.addStretch()
        self.indicator = QLabel()
        self.indicator.setObjectName("Dim")
        caption.addWidget(self.indicator)
        caption.addSpacing(5)
        self.nav = []
        for direction, icon in (
            (-1, "arrow-left"),
            (1, "arrow-right"),
        ):
            button = ActionButton()
            button.setObjectName("Tool")
            button.setFixedSize(28, 28)
            theme.set_icon(button, icon, theme.TEXT2, 14)
            button.clicked.connect(lambda _=False, d=direction: self.step(d))
            caption.addWidget(button)
            self.nav.append(button)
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
        self.retranslate()
        from ... import i18n

        i18n.bind(self)
        self._layout_pages()

    def retranslate(self):
        self.caption.setText(self.tr("Try these workflows"))
        names = (self.tr("Previous scenarios"), self.tr("Next scenarios"))
        for button, name in zip(self.nav, names, strict=True):
            button.setAccessibleName(name)
            button.setToolTip(name)
        for card in self.cards.values():
            card.retranslate()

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
        if self.window().isActiveWindow() and not self.menu_open:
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
