"""Input bar provider, model and reasoning depth pickers. Model lists load on demand."""

from PySide6.QtCore import (
    QT_TRANSLATE_NOOP,
    QCoreApplication,
    QEvent,
    QSignalBlocker,
    QSize,
    Qt,
    Signal,
)
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
)

from ...model_catalog import REFRESHABLE, catalogue
from ...providers import Backend, Target
from .. import theme
from ..labels import catalog_source, unavailable
from ..widgets.flyout import Flyout
from ..widgets.motion import ActionButton

DEPTH_LABELS = {
    "": QT_TRANSLATE_NOOP("labels", "Default"),
    "low": QT_TRANSLATE_NOOP("labels", "Low"),
    "medium": QT_TRANSLATE_NOOP("labels", "Medium"),
    "high": QT_TRANSLATE_NOOP("labels", "High"),
}
DEPTH_HINTS = {
    "": QT_TRANSLATE_NOOP("labels", "Follow the model settings"),
    "low": QT_TRANSLATE_NOOP("labels", "Quick questions"),
    "medium": QT_TRANSLATE_NOOP("labels", "Everyday analysis"),
    "high": QT_TRANSLATE_NOOP("labels", "Complex tasks"),
}
KEY = Qt.ItemDataRole.UserRole


def supports_depth(backend):
    return bool(backend and backend.kind != "gemini")


class DepthMenu(Flyout):
    selected = Signal(str)

    def __init__(self, anchor, current):
        super().__init__(anchor)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(7, 8, 7, 8)
        layout.setSpacing(2)
        heading = QLabel("  " + self.tr("Reasoning effort"))
        heading.setObjectName("Muted")
        layout.addWidget(heading)
        self.options = {}
        for key, label in DEPTH_LABELS.items():
            button = ActionButton(
                "{}     {}".format(
                    QCoreApplication.translate("labels", label),
                    QCoreApplication.translate("labels", DEPTH_HINTS[key]),
                )
            )
            button.setObjectName("MenuOption")
            button.setCheckable(True)
            button.setChecked(key == current)
            if key == current:
                theme.set_icon(button, "check", theme.ACCENT, 15)
            button.clicked.connect(lambda _=False, value=key: self._choose(value))
            layout.addWidget(button)
            self.options[key] = button
        self.current = current

    def open(self):
        self.reveal(214, 188)
        self.options[self.current].setFocus()

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.KeyPress and watched in self.options.values():
            keys = list(self.options)
            current = list(self.options.values()).index(watched)
            if event.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down):
                delta = 1 if event.key() == Qt.Key.Key_Down else -1
                self.options[keys[(current + delta) % len(keys)]].setFocus()
                return True
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self._choose(keys[current])
                return True
        return super().eventFilter(watched, event)

    def _choose(self, key):
        self.hide()
        self.selected.emit(key)


class ModelMenu(Flyout):
    selected = Signal(object)
    fetch_requested = Signal(str, object)
    fetch_cancelled = Signal()
    manage_requested = Signal()

    def __init__(self, anchor, backends: dict[str, Backend], target: Target | None, recent):
        super().__init__(anchor)
        self.backends = backends
        self.active = target
        self.recent = recent
        self.provider = target.provider if target and target.provider in backends else ""
        self.known = {key: catalogue(item) for key, item in backends.items()}
        self.remote = {}
        self.fetching = ""
        self.reasons = {key: unavailable(backend) for key, backend in backends.items()}
        box = QVBoxLayout(self)
        box.setContentsMargins(10, 10, 10, 9)
        box.setSpacing(6)
        self.search = QLineEdit()
        self.search.setObjectName("SessionSearch")
        self.search.setClearButtonEnabled(True)
        self.search.setPlaceholderText(self.tr("Search agents or models"))
        self.search.addAction(
            theme.icon("search", theme.MUTED, 15), QLineEdit.ActionPosition.LeadingPosition
        )
        self.search.textChanged.connect(self._fill)
        self.search.returnPressed.connect(self._accept)
        box.addWidget(self.search)
        self.scope = QComboBox()
        self.scope.setAccessibleName(self.tr("Filter local agents"))
        self.scope.addItem(self.tr("All services"), "")
        for key, backend in backends.items():
            names, _ = self.known[key]
            count = self.tr("   ·   {} models").format(len(names)) if names else ""
            self.scope.addItem(backend.label + count, key)
        self.scope.currentIndexChanged.connect(self._scope_changed)
        box.addWidget(self.scope)
        self.choices = QListWidget()
        self.choices.setObjectName("QuickChoices")
        self.choices.setIconSize(QSize(16, 16))
        self.choices.setUniformItemSizes(True)
        self.choices.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.choices.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.choices.itemClicked.connect(self._choose)
        self.choices.itemActivated.connect(self._choose)
        box.addWidget(self.choices, 1)
        self.note = QLabel()
        self.note.setTextFormat(Qt.TextFormat.PlainText)
        self.note.setObjectName("Muted")
        self.note.hide()
        box.addWidget(self.note)
        foot = QHBoxLayout()
        foot.setSpacing(2)
        self.custom = ActionButton(self.tr("Model ID"))
        self.custom.clicked.connect(self._custom)
        self.refresh = ActionButton(self.tr("Fetch"))
        self.refresh.clicked.connect(self._fetch)
        self.manage = ActionButton(self.tr("Manage agents"))
        self.manage.clicked.connect(self._manage)
        for item in (self.custom, self.refresh, self.manage):
            item.setObjectName("Tool")
            foot.addWidget(item)
        foot.insertStretch(2, 1)
        box.addLayout(foot)
        self.editing = False
        self._fill()

    def open(self):
        self.reveal(394, min(422, max(262, 150 + self.choices.count() * 36)))
        self.search.setFocus()

    def _scope_changed(self):
        key = self.scope.currentData()
        self.provider = key or (self.active.provider if self.active else "")
        if self.fetching and (self.fetching != self.provider or not key):
            self.fetch_cancelled.emit()
        self.editing = False
        self.search.setPlaceholderText(self.tr("Search agents or models"))
        self.search.clear()
        self._fill()
        self.search.setFocus()

    def eventFilter(self, watched, event):
        # QComboBox 的列表有自己的顶层窗口。它打开时的失焦和点选属于当前选择栏。
        if (
            event.type()
            in {
                QEvent.Type.MouseButtonPress,
                QEvent.Type.WindowDeactivate,
                QEvent.Type.KeyPress,
            }
            and self.scope.view().isVisible()
        ):
            return False
        if watched is self.search and event.type() == QEvent.Type.KeyPress:
            if event.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down):
                direction = 1 if event.key() == Qt.Key.Key_Down else -1
                count = self.choices.count()
                for step in range(1, count + 1):
                    row = (self.choices.currentRow() + step * direction) % count
                    if self.choices.item(row).flags() & Qt.ItemFlag.ItemIsEnabled:
                        self.choices.setCurrentRow(row)
                        break
                return True
        return super().eventFilter(watched, event)

    def _models(self, provider):
        backend = self.backends[provider]
        active = self.active.model if self.active and provider == self.active.provider else ""
        remembered = self.recent.get(provider, [])
        names = [
            backend.model,
            active,
            *remembered,
            *self.remote.get(provider, self.known[provider][0]),
        ]
        return list(dict.fromkeys([backend.model, *(n for n in names if n)]))

    def _fill(self):
        self.choices.clear()
        query = self.search.text().strip().casefold()
        providers = (
            [self.provider] if self.editing or self.scope.currentData() else list(self.backends)
        )
        current = -1
        for key in providers:
            backend = self.backends[key]
            reason = self.reasons[key]
            for name in self._models(key):
                label = backend.label + "   ·   " + (name or self.tr("Default"))
                if query and query not in f"{key} {label}".casefold():
                    continue
                active = (
                    self.active
                    and key == self.active.provider
                    and (self.active.model or backend.model) == name
                )
                entry = QListWidgetItem()
                entry.setText(
                    label
                    if not reason or self.scope.currentData()
                    else backend.label + "   ·   " + self.tr("Not configured")
                )
                entry.setSizeHint(QSize(0, 34))
                entry.setData(KEY, (key, name))
                entry.setToolTip(reason or label)
                if reason:
                    entry.setFlags(Qt.ItemFlag.NoItemFlags)
                elif active:
                    current = self.choices.count()
                    entry.setIcon(theme.icon("check", theme.ACCENT, 16))
                else:
                    entry.setIcon(theme.icon("cpu", theme.MUTED, 15))
                self.choices.addItem(entry)
                if reason and not self.scope.currentData():
                    break
        if current < 0:
            current = next(
                (
                    i
                    for i in range(self.choices.count())
                    if self.choices.item(i).flags() & Qt.ItemFlag.ItemIsEnabled
                ),
                -1,
            )
        self.choices.setCurrentRow(current)
        service = self.backends.get(self.provider)
        self.custom.setEnabled(service is not None)
        self.custom.setText(self.tr("Back to list") if self.editing else self.tr("Model ID"))
        self.refresh.setVisible(bool(service and service.kind in REFRESHABLE))
        self.refresh.setText(
            self.tr("Refresh list") if self.scope.currentData() else self.tr("Refresh current")
        )
        self.refresh.setToolTip(
            self.tr("Fetch the model list from {}").format(service.label) if service else ""
        )
        self.refresh.setEnabled(not self.fetching)
        if self.editing:
            self._note(self.tr("{} · Type a model ID and press Enter").format(service.label))
        elif self.scope.currentData() and self.reasons[self.provider]:
            self._note(self.reasons[self.provider])
        elif current < 0:
            self._note(self.tr("No matches. Try managing services or entering a model ID"))
        elif self.scope.currentData():
            self._note(
                self.tr("List returned by the service")
                if self.provider in self.remote
                else catalog_source(self.known[self.provider][1])
            )
        else:
            self.note.hide()

    def _note(self, text):
        self.note.setToolTip(text)
        self.note.setText(
            self.note.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, 310)
        )
        self.note.show()

    def _choose(self, item):
        if not item or not self.isVisible() or not item.flags() & Qt.ItemFlag.ItemIsEnabled:
            return
        self._apply(*item.data(KEY))

    def _apply(self, key, model):
        if self.reasons[key]:
            self._note(self.reasons[key])
            return
        same = self.active and self.active.provider == key
        try:
            target = Target(
                provider=key,
                model=model,
                instruction=self.active.instruction if self.active else "",
                reasoning=self.active.reasoning
                if same and supports_depth(self.backends[key])
                else "",
            )
        except ValueError:
            self._note(self.tr("Invalid model ID. Check for spaces or special characters"))
            return
        self.hide()
        self.selected.emit(target)

    def _custom(self):
        self.editing = not self.editing
        self.search.clear()
        self.search.setPlaceholderText(
            self.tr("Type a model ID and press Enter")
            if self.editing
            else self.tr("Search agents or models")
        )
        self._fill()
        self.search.setFocus()

    def _accept(self):
        if self.editing and self.search.text().strip():
            self._apply(self.provider, self.search.text().strip())
        else:
            self._choose(self.choices.currentItem())

    def set_fetching(self, provider: str = "") -> None:
        self.fetching = provider
        self.refresh.setEnabled(not self.fetching)

    def _fetch(self):
        provider = self.provider
        backend = self.backends.get(provider)
        if not backend:
            return
        self._note(self.tr("Fetching the model list…"))
        self.fetch_requested.emit(provider, backend)

    def fetched(self, provider: str, ok: bool, result):
        if not self.isVisible() or provider not in self.backends:
            return
        if ok:
            models = list(result)
            self.remote[provider] = models
            index = self.scope.findData(provider)
            if index >= 0:
                self.scope.setItemText(
                    index,
                    self.backends[provider].label
                    + self.tr("   ·   {} models").format(len(models)),
                )
                with QSignalBlocker(self.scope):
                    self.scope.setCurrentIndex(index)
            self.editing = False
            self.search.setPlaceholderText(self.tr("Search agents or models"))
            self.search.clear()
            self._fill()
            self._note(self.tr("Fetched {} models").format(len(models)))
        else:
            self._fill()
            self._note(str(result))

    def _manage(self):
        self.hide()
        self.manage_requested.emit()
