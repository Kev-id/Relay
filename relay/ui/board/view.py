"""依赖看板：泳道、呼吸状态与柔和连线。"""

import math
import time

from PySide6.QtCore import QCoreApplication, QPoint, QPointF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QMenu,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ...core.sessions.models import Run, Step
from .. import theme
from ..widgets.common import Dot, Elided, Pill, clear_layout, duration, state_color
from ..widgets.motion import reduced

PROVIDER_COLORS = {
    "codex": theme.GREEN,
    "claude": theme.AMBER,
    "gemini": theme.BLUE,
    "agy": theme.VIOLET,
}

CARD_WIDTH = 258


def provider_color(provider: str) -> str:
    return PROVIDER_COLORS.get(provider, theme.ACCENT)


class NodeCard(QFrame):
    clicked = Signal(str)
    detail_requested = Signal(str)

    def __init__(self, node, index: int, spawned: bool = False, parent=None):
        super().__init__(parent)
        self.node = node
        self.index = index
        self.state = "idle"
        self.phase = 0.0
        self.setObjectName("Card")
        self.setProperty("state", "idle")
        self.setProperty("selected", "false")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedWidth(CARD_WIDTH)
        self.setMinimumHeight(100)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Minimum)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)

        number = QLabel(f"#{index}")
        number.setStyleSheet(f"color: {theme.DIM}; font-size: {theme.TINY}px;")
        self.dot = Dot("idle", 7)
        self.title = Elided(node.name)
        self.title.setObjectName("CardTitle")
        self.title.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        top = QHBoxLayout()
        top.setSpacing(6)
        top.addWidget(number)
        top.addWidget(self.dot)
        top.addWidget(self.title, 1)

        self.model = Pill(provider_label(node), provider_color(node.target.provider))
        self.mode = QLabel()
        self.mode.setStyleSheet(f"color: {theme.MUTED}; font-size: {theme.TINY}px;")
        self.time = QLabel()
        self.time.setStyleSheet(f"color: {theme.DIM}; font-size: {theme.TINY}px;")
        meta = QHBoxLayout()
        meta.setSpacing(6)
        meta.addWidget(self.model)
        meta.addWidget(self.mode)
        self.tag = None
        if spawned:
            self.tag = QLabel()
            self.tag.setStyleSheet(
                f"color: {theme.ACCENT_DARK}; font-size: {theme.TINY}px; font-weight: 600;"
            )
            meta.addWidget(self.tag)
        meta.addStretch(1)
        meta.addWidget(self.time)

        self.text = Elided(node.instruction.replace("\n", " "))
        self.text.setStyleSheet(f"color: {theme.MUTED}; font-size: {theme.SMALL}px;")
        self.text.setFixedHeight(18)

        self.note = Elided()
        self.note.setStyleSheet(f"font-size: {theme.SMALL}px;")
        self.note.hide()

        box = QVBoxLayout(self)
        box.setContentsMargins(13, 11, 13, 11)
        box.setSpacing(6)
        box.addLayout(top)
        box.addLayout(meta)
        box.addWidget(self.text)
        box.addWidget(self.note)

        self.timer = QTimer(self)
        self.timer.setInterval(24)
        self.timer.timeout.connect(self._tick)
        self._step: Step | None = None
        self.retranslate()

    def _mode_label(self) -> str:
        return QCoreApplication.translate("labels", theme.MODE_LABELS[self.node.mode])

    def _tooltip(self) -> str:
        parts = [self.node.instruction]
        if self.node.needs:
            parts.append(
                self.tr("Depends on ") + " ".join("#" + key for key in self.node.needs)
            )
        parts.append(self._mode_label())
        return "\n\n".join(parts)

    def retranslate(self):
        self.mode.setText(self._mode_label())
        if self.tag is not None:
            self.tag.setText(self.tr("New"))
        self.setToolTip(self._tooltip())
        self.set_state(self._step)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.node.id)
        super().mousePressEvent(event)

    def _menu(self, position):
        menu = self._build_menu()
        menu.exec(self.mapToGlobal(position))
        menu.deleteLater()

    def _build_menu(self) -> QMenu:
        menu = QMenu(self)
        menu.addAction(
            self.tr("View details"), lambda: self.detail_requested.emit(self.node.id)
        )
        menu.addAction(
            self.tr("Copy node instructions"),
            lambda: QApplication.clipboard().setText(self.node.instruction),
        )
        menu.addAction(
            self.tr("Copy model"),
            lambda: QApplication.clipboard().setText(provider_label(self.node)),
        )
        return menu

    def set_selected(self, selected: bool):
        if selected == (self.property("selected") == "true"):
            return
        self.setProperty("selected", "true" if selected else "false")
        theme.repolish(self)
        self.update()

    def showEvent(self, event):
        super().showEvent(event)
        if self.state == "running" and not reduced():
            self.timer.start()

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)

    def _tick(self):
        if reduced():
            self.timer.stop()
            return
        self.phase = (self.phase + 0.03) % 1.0
        self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.state not in {"running", "waiting"} and self.property("selected") != "true":
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = self.rect().adjusted(1, 1, -1, -1)
        if self.state == "running":
            color = QColor(state_color("running"))
            wave = (math.sin(self.phase * math.tau) + 1) / 2
            color.setAlpha(int(70 + 100 * wave))
            painter.setPen(QPen(color, 1.8))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(rect, 13, 13)
            halo = QColor(color)
            halo.setAlpha(int(20 * (1 - wave)))
            painter.setPen(QPen(halo, 7))
            painter.drawRoundedRect(rect.adjusted(1, 1, -1, -1), 13, 13)
        if self.property("selected") == "true":
            painter.setPen(QPen(QColor(theme.TEXT), 1.8))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(rect, 13, 13)

    def set_state(self, step: Step | None):
        self._step = step
        state = step.state if step else "idle"
        if state != self.state:
            self.state = state
            self.setProperty("state", state)
            theme.repolish(self)
            if state == "running" and self.isVisible() and not reduced():
                self.phase = 0.0
                self.timer.start()
            else:
                self.timer.stop()
        self.dot.set_state(state)
        self.time.setText("")
        self.note.hide()
        if step is None:
            self.text.setStyleSheet(f"color: {theme.MUTED}; font-size: {theme.SMALL}px;")
            self.text.set_full(self.node.instruction.replace("\n", " "))
            self.update()
            return
        self.time.setText(
            duration((step.finished or time.time()) - step.started)
            + (f" · {step.tokens:,}tok" if step.tokens else "")
        )
        if state == "running":
            self.text.setStyleSheet(
                f"color: {theme.BLUE}; font-size: {theme.SMALL}px; font-weight: 600;"
            )
            self.text.set_full("› " + (step.activity or self.tr("Working…")))
        elif state == "waiting":
            self.text.setStyleSheet(f"color: {theme.AMBER}; font-size: {theme.SMALL}px;")
            self.text.set_full(
                self.tr("Waiting for your approval")
                if not step.question
                else self.tr("Waiting for your answer")
            )
        elif state == "failed":
            self.text.setStyleSheet(f"color: {theme.RED}; font-size: {theme.SMALL}px;")
            self.text.set_full(step.error or self.tr("Node failed"))
        else:
            self.text.setStyleSheet(f"color: {theme.MUTED}; font-size: {theme.SMALL}px;")
            self.text.set_full(self.node.instruction.replace("\n", " "))
        if step.changes:
            self.note.set_full(self.tr("{} file change(s)").format(len(step.changes)))
            self.note.setStyleSheet(f"color: {theme.MUTED}; font-size: {theme.TINY}px;")
            self.note.show()
        self.update()


def provider_label(node) -> str:
    model = node.target.model
    return model if model and model != node.target.provider else node.target.provider


class Canvas(QWidget):
    resized = Signal()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.resized.emit()


class Arrows(QWidget):
    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.pairs: list[tuple[QPointF, QPointF, str]] = []
        self.phase = 0.0
        self.timer = QTimer(self)
        self.timer.setInterval(38)
        self.timer.timeout.connect(self._tick)

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        self.set_pairs(self.pairs)

    def _tick(self):
        if any(state == "running" for _, _, state in self.pairs):
            self.phase = (self.phase + 0.01) % 1.0
            self.update()
        else:
            self.timer.stop()

    def set_pairs(self, pairs):
        self.pairs = pairs
        if (
            not reduced()
            and self.isVisible()
            and any(state == "running" for _, _, state in pairs)
        ):
            if not self.timer.isActive():
                self.timer.start()
        else:
            self.timer.stop()
        self.update()

    def paintEvent(self, event):
        if not self.pairs:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        for start, end, state in self.pairs:
            live = state in {"running", "completed"}
            color = QColor(state_color(state) if live else theme.BORDER3)
            color.setAlpha(170 if state == "running" else 130 if live else 100)
            pen = QPen(color, 1.5 if live else 1.3)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setStyle(Qt.PenStyle.SolidLine if live else Qt.PenStyle.DashLine)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            path = dependency_path(start, end)
            painter.drawPath(path)
            tip = QPointF(end.x() - 1, end.y())
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(color)
            head = QPainterPath()
            head.moveTo(tip)
            head.lineTo(tip.x() - 6, tip.y() - 3.5)
            head.lineTo(tip.x() - 6, tip.y() + 3.5)
            head.closeSubpath()
            painter.drawPath(head)
            if state == "running":
                dot = path.pointAtPercent(self.phase)
                painter.setBrush(QColor(state_color("running")))
                painter.drawEllipse(dot, 2.6, 2.6)


def dependency_path(start: QPointF, end: QPointF) -> QPainterPath:
    """跨列的依赖从列顶部留白绕行，不遮挡中间列的节点。"""
    path = QPainterPath(start)
    gap = end.x() - start.x()
    if gap > CARD_WIDTH:
        left, right = start.x() + 18, end.x() - 18
        path.quadTo(left, start.y(), left, start.y() - 16)
        path.lineTo(left, 22)
        path.quadTo(left, 10, left + 12, 10)
        path.lineTo(right - 12, 10)
        path.quadTo(right, 10, right, 22)
        path.lineTo(right, end.y() - 16)
        path.quadTo(right, end.y(), end.x() - 2, end.y())
    else:
        span = max(20.0, gap * 0.55)
        path.cubicTo(
            QPointF(start.x() + span, start.y()),
            QPointF(end.x() - span, end.y()),
            QPointF(end.x() - 2, end.y()),
        )
    return path


class Board(QWidget):
    node_selected = Signal(str)
    node_detail_requested = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.run: Run | None = None
        self.cards: dict[str, NodeCard] = {}
        self.stage_heads: list[tuple[QLabel, list]] = []
        self.signature = None
        self.selected = ""
        self.canvas = Canvas()
        self.arrows = Arrows(self.canvas)
        self.canvas.resized.connect(self._fit)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setWidget(self.canvas)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.columns = QHBoxLayout(self.canvas)
        self.columns.setContentsMargins(24, 20, 24, 24)
        self.columns.setSpacing(32)
        self.columns.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        self.columns.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.empty = QLabel()
        self.empty.setObjectName("Empty")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setParent(self)
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.addWidget(self.empty, 1)
        box.addWidget(self.scroll, 1)
        self.scroll.hide()
        self.retranslate()
        from ... import i18n

        i18n.bind(self)

    def retranslate(self):
        self.empty.setText(self.tr("No workflow yet"))
        self._refresh_stage_heads()
        for card in self.cards.values():
            card.retranslate()

    def _stage_text(self, stage, nodes) -> str:
        run = self.run
        if run is not None:
            done = sum(
                1
                for node in nodes
                if node.id in run.steps and run.steps[node.id].state in {"completed", "skipped"}
            )
            return self.tr("Stage {} · {}/{}").format(stage, done, len(nodes))
        return self.tr("Stage {}").format(stage)

    def _refresh_stage_heads(self):
        for head, nodes in self.stage_heads:
            head.setText(self._stage_text(head.property("stage"), nodes))

    def _fit(self):
        self.arrows.setGeometry(0, 0, self.canvas.width(), self.canvas.height())
        self.arrows.raise_()
        self._redraw()

    def clear(self):
        for card in self.cards.values():
            card.timer.stop()
        self.run = None
        self.signature = None
        self.cards = {}
        self.stage_heads = []
        clear_layout(self.columns)
        self.scroll.hide()
        self.empty.show()

    def set_run(self, run: Run | None):
        if run is None or not run.job.flow:
            self.clear()
            return
        signature = (run.id, run.plan_version, run.job.flow.model_dump_json())
        if signature != self.signature:
            self._build(run)
            self.signature = signature
        self.run = run
        for node in run.job.flow.nodes:
            card = self.cards.get(node.id)
            if card:
                card.set_state(run.steps.get(node.id))
                card.set_selected(node.id == self.selected)
        self._refresh_stage_heads()
        QTimer.singleShot(0, self._redraw)
        self.empty.hide()
        self.scroll.show()

    def _build(self, run: Run):
        for card in self.cards.values():
            card.timer.stop()
        clear_layout(self.columns)
        self.cards = {}
        self.stage_heads = []
        ordered = [node for layer in run.job.flow.layers() for node in layer]
        index = {node.id: position + 1 for position, node in enumerate(ordered)}
        for stage, layer in enumerate(run.job.flow.layers(), start=1):
            column = QFrame()
            column.setObjectName("Lane")
            column.setFixedWidth(CARD_WIDTH + 20)
            box = QVBoxLayout(column)
            box.setContentsMargins(10, 10, 10, 12)
            box.setSpacing(10)
            head = QLabel()
            head.setProperty("stage", stage)
            head.setAlignment(Qt.AlignmentFlag.AlignLeft)
            head.setStyleSheet(
                f"color: {theme.MUTED}; font-size: {theme.TINY}px; padding-left: 2px;"
            )
            box.addWidget(head)
            for node in layer:
                card = NodeCard(node, index[node.id], spawned=node.id in run.spawned)
                card.clicked.connect(self._pick)
                card.detail_requested.connect(self.node_detail_requested)
                self.cards[node.id] = card
                box.addWidget(card)
            box.addStretch(1)
            self.columns.addWidget(column)
            self.stage_heads.append((head, list(layer)))
        self.columns.addStretch(1)
        self._refresh_stage_heads()
        self.canvas.adjustSize()

    def _pick(self, node_id: str):
        self.select(node_id)
        self.node_selected.emit(node_id)

    def select(self, node_id: str):
        if node_id not in self.cards:
            return
        self.selected = node_id
        for key, card in self.cards.items():
            card.set_selected(key == node_id)
        self._follow_selection()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._follow_selection()

    def _follow_selection(self):
        if self.selected:
            QTimer.singleShot(0, self, self._reveal)

    def _reveal(self):
        card = self.cards.get(self.selected)
        if card and self.isVisible():
            self.scroll.ensureWidgetVisible(card, 16, 16)

    def _redraw(self):
        if not self.run or not self.run.job.flow:
            self.arrows.set_pairs([])
            return
        pairs = []
        for node in self.run.job.flow.nodes:
            target = self.cards.get(node.id)
            if target is None:
                continue
            for key in node.needs:
                source = self.cards.get(key)
                if source is None:
                    continue
                start = QPointF(
                    source.mapTo(self.canvas, QPoint(source.width(), source.height() // 2))
                )
                end = QPointF(target.mapTo(self.canvas, QPoint(0, target.height() // 2)))
                state = self.run.steps[node.id].state if node.id in self.run.steps else "idle"
                pairs.append((start, end, state))
        self.arrows.setGeometry(0, 0, self.canvas.width(), self.canvas.height())
        self.arrows.raise_()
        self.arrows.set_pairs(pairs)
