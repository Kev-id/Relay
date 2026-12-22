"""左侧栏：会话/文件两个页签、列表、工作区名与底部图标。"""

import time

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter
from PySide6.QtWidgets import (
    QButtonGroup,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMenu,
    QStackedWidget,
    QStyle,
    QStyledItemDelegate,
    QVBoxLayout,
    QWidget,
)

from .. import theme
from ..files import FileTree
from ..widgets.common import Elided
from ..widgets.motion import ActionButton

SESSION_ID_ROLE = Qt.ItemDataRole.UserRole
SESSION_HEADER_ROLE = Qt.ItemDataRole.UserRole + 1
SESSION_META_ROLE = Qt.ItemDataRole.UserRole + 2


def short_time(stamp: float) -> str:
    moment = time.localtime(stamp)
    if time.strftime("%Y-%m-%d", moment) == time.strftime("%Y-%m-%d"):
        return time.strftime("%H:%M", moment)
    return time.strftime("%m-%d", moment)


class SessionDelegate(QStyledItemDelegate):
    """用一个委托绘制可见行。历史列表每项只存标题、状态和时间。"""

    def paint(self, painter, option, index):
        if index.data(SESSION_HEADER_ROLE):
            super().paint(painter, option, index)
            return
        state, stamp = index.data(SESSION_META_ROLE)
        painter.save()
        rect = option.rect.adjusted(1, 1, -1, -1)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        if option.state & QStyle.StateFlag.State_Selected:
            painter.setBrush(QColor("#e1ebec"))
            painter.drawRoundedRect(rect, 8, 8)
        elif option.state & QStyle.StateFlag.State_MouseOver:
            painter.setBrush(QColor(theme.SURFACE3))
            painter.drawRoundedRect(rect, 8, 8)
        painter.setBrush(QColor(theme.STATE_COLORS.get(state, theme.DIM)))
        painter.drawEllipse(rect.left() + 10, rect.center().y() - 3, 7, 7)
        font = option.font
        font.setPixelSize(theme.TINY)
        painter.setFont(font)
        painter.setPen(QColor(theme.DIM))
        align = Qt.AlignmentFlag.AlignVCenter
        painter.drawText(rect.adjusted(0, 0, -8, 0), align | Qt.AlignmentFlag.AlignRight, stamp)
        right = painter.fontMetrics().horizontalAdvance(stamp) + 17
        font.setPixelSize(theme.SMALL)
        painter.setFont(font)
        painter.setPen(QColor(theme.TEXT))
        area = rect.adjusted(26, 0, -right, 0)
        text = painter.fontMetrics().elidedText(
            index.data(), Qt.TextElideMode.ElideRight, area.width()
        )
        painter.drawText(area, align | Qt.AlignmentFlag.AlignLeft, text)
        painter.restore()


class Sidebar(QWidget):
    new_session = Signal()
    session_selected = Signal(str)
    new_file = Signal()
    bind_workspace = Signal()
    models_requested = Signal()
    settings_requested = Signal()
    help_requested = Signal()
    session_menu = Signal(QPoint)
    filter_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Sidebar")
        self.setMinimumWidth(220)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setMaximumWidth(380)
        box = QVBoxLayout(self)
        box.setContentsMargins(10, 12, 10, 10)
        box.setSpacing(10)

        head = QHBoxLayout()
        head.setContentsMargins(4, 0, 0, 0)
        mark = QLabel()
        mark.setPixmap(QIcon(str(theme.STATIC / "relay.svg")).pixmap(30, 30))
        head.addWidget(mark)
        head.setSpacing(10)
        brand = QLabel("Relay")
        brand.setObjectName("Brand")
        self.new_button = ActionButton(self.tr("New chat"))
        new = self.new_button
        new.setObjectName("NewSession")
        new.setToolTip(self.tr("Start a new chat"))
        theme.set_icon(new, "plus", theme.ACCENT_DARK, 17)
        new.clicked.connect(lambda _=False: self.new_session.emit())
        head.addWidget(brand)
        head.addStretch(1)
        box.addLayout(head)
        modes = QWidget()
        modes.setObjectName("Segments")
        modes.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        selector = QHBoxLayout(modes)
        selector.setContentsMargins(3, 3, 3, 3)
        selector.setSpacing(2)
        self.modes = QButtonGroup(self)
        for index, (label, tip) in enumerate(
            [
                (
                    self.tr("Free Collaboration"),
                    self.tr("Chat directly and assign CLIs as needed"),
                ),
                (
                    self.tr("Workflows"),
                    self.tr("Pick a template or generate a visual workflow"),
                ),
            ]
        ):
            button = ActionButton(label)
            button.setObjectName("Segment")
            button.setCheckable(True)
            button.setToolTip(tip)
            self.modes.addButton(button, index)
            selector.addWidget(button, 1)
        box.addWidget(modes)
        box.addWidget(new)
        self.tasks = ActionButton()
        self.tasks.setObjectName("Tool")
        theme.set_icon(self.tasks, "list-checks", theme.ACCENT, 16)
        self.task_menu = QMenu(self.tasks)
        self.tasks.setMenu(self.task_menu)
        self.tasks.hide()
        box.addWidget(self.tasks)

        tabs = QWidget()
        tabs.setObjectName("Segments")
        tab_row = QHBoxLayout(tabs)
        tab_row.setContentsMargins(3, 3, 3, 3)
        tab_row.setSpacing(2)
        self.tab_sessions = ActionButton(self.tr("Sessions"))
        self.tab_sessions.setObjectName("Segment")
        self.tab_sessions.setCheckable(True)
        self.tab_sessions.setChecked(True)
        self.tab_sessions.setToolTip(self.tr("Session list"))
        theme.set_icon(self.tab_sessions, "message-square", theme.MUTED, 15)
        self.tab_files = ActionButton(self.tr("Files"))
        self.tab_files.setObjectName("Segment")
        self.tab_files.setCheckable(True)
        self.tab_files.setToolTip(self.tr("Workspace files"))
        theme.set_icon(self.tab_files, "folder", theme.MUTED, 15)
        self.panel_group = QButtonGroup(self)
        self.panel_group.setExclusive(True)
        self.panel_group.addButton(self.tab_sessions, 0)
        self.panel_group.addButton(self.tab_files, 1)
        tab_row.addWidget(self.tab_sessions)
        tab_row.addWidget(self.tab_files)
        box.addWidget(tabs)

        self.panels = QStackedWidget()
        self.panels.addWidget(self._sessions_page())
        self.panels.addWidget(self._files_page())
        box.addWidget(self.panels, 1)

        foot = QHBoxLayout()
        foot.setContentsMargins(2, 0, 2, 0)
        foot.setSpacing(2)
        self.models_button = ActionButton(self.tr("Local Agents"))
        models = self.models_button
        models.setObjectName("Tool")
        theme.set_icon(models, "cpu", theme.TEXT2, 17)
        models.clicked.connect(self.models_requested)
        foot.addWidget(models)
        foot.addStretch(1)
        self.settings_button = self._icon_button(
            "settings", self.tr("Settings"), lambda: self.settings_requested.emit()
        )
        foot.addWidget(self.settings_button)
        self.help_button = ActionButton()
        help_button = self.help_button
        help_button.setObjectName("Icon")
        help_button.setFixedSize(30, 30)
        help_button.setToolTip(self.tr("Help"))
        theme.set_icon(help_button, "help", theme.MUTED, 17)
        help_button.clicked.connect(lambda _=False: self.help_requested.emit())
        foot.addWidget(help_button)
        box.addLayout(foot)
        self.retranslate()
        from ... import i18n

        i18n.bind(self)

    def _icon_button(self, icon: str, tip: str, slot) -> ActionButton:
        button = ActionButton()
        button.setObjectName("Icon")
        theme.set_icon(button, icon, theme.MUTED, 18)
        button.setFixedSize(32, 32)
        button.setToolTip(tip)
        button.clicked.connect(slot)
        return button

    def retranslate(self):
        self.new_button.setText(self.tr("New chat"))
        self.new_button.setToolTip(self.tr("Start a new chat"))
        for index, (label, tip) in enumerate(
            [
                (
                    self.tr("Free Collaboration"),
                    self.tr("Chat directly and assign CLIs as needed"),
                ),
                (
                    self.tr("Workflows"),
                    self.tr("Pick a template or generate a visual workflow"),
                ),
            ]
        ):
            button = self.modes.button(index)
            button.setText(label)
            button.setToolTip(tip)
        self.tab_sessions.setText(self.tr("Sessions"))
        self.tab_sessions.setToolTip(self.tr("Session list"))
        self.tab_files.setText(self.tr("Files"))
        self.tab_files.setToolTip(self.tr("Workspace files"))
        self.models_button.setText(self.tr("Local Agents"))
        self.settings_button.setToolTip(self.tr("Settings"))
        self.help_button.setToolTip(self.tr("Help"))
        self.search.setPlaceholderText(self.tr("Search sessions or projects"))
        self.filter_action.setToolTip(self.tr("Filter, group and trash"))
        self.new_file_button.setToolTip(self.tr("New file"))
        self.bind_button.setText(self.tr("Bind workspace"))
        self.bind_button.setToolTip(self.tr("Choose a folder for this chat"))

    def _sessions_page(self):
        page = QWidget()
        box = QVBoxLayout(page)
        box.setContentsMargins(0, 2, 0, 0)
        box.setSpacing(4)
        self.search = QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.setPlaceholderText(self.tr("Search sessions or projects"))
        self.search.setObjectName("SessionSearch")
        self.search.addAction(
            theme.icon("search", theme.MUTED, 15), QLineEdit.ActionPosition.LeadingPosition
        )
        self.filter_action = self.search.addAction(
            theme.icon("chevron-down", theme.MUTED, 16),
            QLineEdit.ActionPosition.TrailingPosition,
        )
        self.filter_action.setToolTip(self.tr("Filter, group and trash"))
        self.filter_action.triggered.connect(lambda: self.filter_requested.emit())
        box.addWidget(self.search)
        self.empty = QLabel()
        self.empty.setObjectName("Muted")
        self.empty.setWordWrap(True)
        self.empty.setContentsMargins(10, 12, 10, 0)
        box.addWidget(self.empty)
        self.sessions = QListWidget()
        self.sessions.setObjectName("Sessions")
        self.sessions.setItemDelegate(SessionDelegate(self.sessions))
        self.sessions.setMouseTracking(True)
        self.sessions.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.sessions.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.sessions.customContextMenuRequested.connect(self.session_menu.emit)
        self.sessions.currentRowChanged.connect(self._pick_session)
        box.addWidget(self.sessions, 1)
        return page

    def _files_page(self):
        page = QWidget()
        box = QVBoxLayout(page)
        box.setContentsMargins(2, 2, 2, 0)
        box.setSpacing(6)
        head = QHBoxLayout()
        self.project_name = Elided(self.tr("No workspace"))
        self.project_name.setStyleSheet(
            f"color: {theme.TEXT}; font-size: {theme.SMALL + 1}px; font-weight: 600;"
        )
        self.project_path = Elided("")
        self.project_path.hide()
        self.new_file_button = ActionButton()
        new = self.new_file_button
        new.setObjectName("Icon")
        new.setFixedSize(28, 28)
        new.setToolTip(self.tr("New file"))
        theme.set_icon(new, "file-plus", theme.MUTED, 16)
        new.clicked.connect(lambda _=False: self.new_file.emit())
        head.addWidget(self.project_name, 1)
        head.addWidget(new)
        box.addLayout(head)
        self.bind_button = ActionButton(self.tr("Bind workspace"))
        self.bind_button.setObjectName("Primary")
        self.bind_button.setToolTip(self.tr("Choose a folder for this chat"))
        theme.set_icon(self.bind_button, "folder-open", "#ffffff", 16)
        self.bind_button.clicked.connect(lambda _=False: self.bind_workspace.emit())
        box.addWidget(self.bind_button)
        self.file_tree = FileTree()
        box.addWidget(self.file_tree, 1)
        return page

    # —— 页签 ——

    def show_panel(self, index: int):
        self.panels.setCurrentIndex(index)
        self.tab_sessions.setChecked(index == 0)
        self.tab_files.setChecked(index == 1)

    def _pick_session(self, row: int):
        if row < 0:
            return
        item = self.sessions.item(row)
        if item is None or item.data(SESSION_HEADER_ROLE):
            return
        run_id = item.data(SESSION_ID_ROLE)
        if run_id:
            self.session_selected.emit(run_id)
