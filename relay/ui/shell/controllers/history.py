"""会话列表动作：刷新与分组、切换、右键菜单、标签、回收站与删除。"""

from datetime import date, timedelta
from pathlib import Path

from PySide6.QtCore import QT_TRANSLATE_NOOP, QCoreApplication, QObject, QSize, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QInputDialog, QListWidgetItem, QMainWindow, QMenu, QMessageBox

from .... import config
from ....storage.runs import Store
from ... import theme
from ..active import ActiveSession
from ..notifier import alert
from ..sidebar import (
    SESSION_HEADER_ROLE,
    SESSION_ID_ROLE,
    SESSION_META_ROLE,
    Sidebar,
    short_time,
)

FILTERS = {
    "all": None,
    "attention": {"waiting", "failed"},
    "running": {"running"},
    "draft": {"draft"},
    "completed": {"completed"},
    "archived": None,
    "trash": None,
}

TRASH_FILTER = "trash"

FILTER_LABELS = {
    "all": QT_TRANSLATE_NOOP("labels", "All sessions"),
    "attention": QT_TRANSLATE_NOOP("labels", "Needs attention"),
    "running": QT_TRANSLATE_NOOP("labels", "Running"),
    "draft": QT_TRANSLATE_NOOP("labels", "Drafts"),
    "completed": QT_TRANSLATE_NOOP("labels", "Completed"),
    "archived": QT_TRANSLATE_NOOP("labels", "Archived"),
    "trash": QT_TRANSLATE_NOOP("labels", "Trash"),
}

GROUP_LABELS = {
    "project": QT_TRANSLATE_NOOP("labels", "By workspace"),
    "time": QT_TRANSLATE_NOOP("labels", "By time"),
}

PINNED = QT_TRANSLATE_NOOP("labels", "Pinned")


def time_bucket(stamp: float) -> str:
    day = date.fromtimestamp(stamp or 0)
    today = date.today()
    if day == today:
        return QCoreApplication.translate("labels", "Today")
    if day == today - timedelta(days=1):
        return QCoreApplication.translate("labels", "Yesterday")
    if (today - day).days < 7:
        return QCoreApplication.translate("labels", "Last 7 days")
    return QCoreApplication.translate("labels", "Earlier")


class HistoryController(QObject):
    activation_requested = Signal(object)
    save_requested = Signal()
    forget_requested = Signal(str)
    stop_requested = Signal(str)
    export_requested = Signal(str)
    board_requested = Signal(bool)

    def __init__(
        self, window: QMainWindow, active: ActiveSession, sidebar: Sidebar, store: Store
    ):
        super().__init__(window)
        self.window = window
        self.active = active
        self.sidebar = sidebar
        self.store = store
        self.sessions = sidebar.sessions
        self.rows: list[dict] = []
        self.sessions_key = None
        self.history_filter = "all"
        self.group_mode = str(active.settings.get("session_group", "project"))
        self.seen_status: dict[str, str] = {}
        self.notices: dict[str, str | tuple[str, str]] = {}

    def session_state(self, run_id: str) -> str:
        if not run_id:
            return "missing"
        try:
            if self.store.get(run_id) is None:
                return "missing"
            return "trashed" if self.store.trashed(run_id) else "live"
        except Exception:
            return "live"

    def invalidate(self) -> None:
        self.sessions_key = None

    def mark_read(self, run_id: str) -> None:
        if run_id and self.notices.pop(run_id, None) is not None:
            self.invalidate()

    def has_running_sessions(self) -> bool:
        return "running" in self.seen_status.values()

    def notify_session(self, owner: str, message: str | tuple[str, str], *, context: str = ""):
        self.notices[owner] = (context, message) if context else message
        self.invalidate()
        self.refresh_sessions()

    def _notice_text(self, owner: str) -> str:
        entry = self.notices.get(owner)
        if not entry:
            return ""
        if isinstance(entry, tuple):
            context, source = entry
            return QCoreApplication.translate(context, source) if context else source
        return str(entry)

    def retranslate(self) -> None:
        self.set_history_filter(self.history_filter)
        self.refresh_sessions(force=True)

    def _activity_rows(self):
        for row in self.rows:
            owner = row["id"]
            if owner in self.active.outbox.pending:
                kind = "pending"
                label = QCoreApplication.translate("HistoryActions", "Processing")
            elif owner in self.active.outbox.paused:
                kind = "paused"
                label = QCoreApplication.translate("HistoryActions", "Paused")
            elif row["status"] in ("waiting", "running"):
                kind = row["status"]
                label = (
                    QCoreApplication.translate("HistoryActions", "Waiting for you")
                    if row["status"] == "waiting"
                    else QCoreApplication.translate("HistoryActions", "Running")
                )
            elif owner in self.notices:
                kind = "notice"
                label = self._notice_text(owner)
            else:
                continue
            yield (
                owner,
                kind,
                label,
                row["title"] or QCoreApplication.translate("HistoryActions", "New chat"),
            )

    def task_menu(self):
        menu = self.sidebar.task_menu
        menu.clear()
        for owner, _kind, label, title in self._activity_rows():
            action = menu.addAction(
                QCoreApplication.translate("HistoryActions", "{}   ·   {}").format(
                    label, title[:26].replace("&", "&&")
                )
            )
            action.setToolTip(title)
            action.triggered.connect(lambda _=False, key=owner: self.pick_session(key))

    def refresh_sessions(self, *, force: bool = False):
        if force:
            self.invalidate()
        try:
            rows = self.store.history()
        except Exception as exc:
            self.window.statusBar().showMessage(
                QCoreApplication.translate(
                    "HistoryActions", "Failed to load sessions · {}"
                ).format(exc),
                5000,
            )
            return
        for row in rows:
            previous = self.seen_status.get(row["id"])
            if previous and previous != row["status"] and row["id"] != self.active.run_id:
                labels = {
                    "waiting": QT_TRANSLATE_NOOP("labels", "Waiting for you"),
                    "completed": QT_TRANSLATE_NOOP("labels", "Completed"),
                    "failed": QT_TRANSLATE_NOOP("labels", "Run failed"),
                }
                if row["status"] in labels:
                    self.notices[row["id"]] = ("labels", labels[row["status"]])
                else:
                    self.notices.pop(row["id"], None)
                alert(self.window, row["status"])
        self.seen_status = {row["id"]: row["status"] for row in rows}
        self.notices = {k: v for k, v in self.notices.items() if k in self.seen_status}
        key = (
            self.active.free_mode,
            self.active.run_id,
            self.history_filter,
            tuple(
                (
                    row["id"],
                    row["template"],
                    row["status"],
                    row["title"],
                    row["created"],
                    row["project"],
                    row["pinned"],
                    row["archived"],
                    tuple(row.get("tags") or []),
                    row["id"] in self.active.outbox.pending,
                    row["id"] in self.active.outbox.paused,
                    self._notice_text(row["id"]),
                )
                for row in rows
            ),
        )
        if key == self.sessions_key:
            return
        self.sessions_key = key
        self.rows = rows
        active = list(self._activity_rows())
        self.sidebar.tasks.setVisible(bool(active))
        if active:
            waiting = sum(kind == "waiting" for _, kind, _, _ in active)
            info = (
                QCoreApplication.translate("HistoryActions", "{} waiting for you").format(
                    waiting
                )
                if waiting
                else QCoreApplication.translate("HistoryActions", "View progress")
            )
            if self.notices:
                info = QCoreApplication.translate("HistoryActions", "{} new updates").format(
                    len(self.notices)
                )
            self.sidebar.tasks.setText(
                QCoreApplication.translate("HistoryActions", "Tasks {}    ·    {}").format(
                    len(active), info
                )
            )
            self.sidebar.tasks.setToolTip(
                "\n".join(
                    QCoreApplication.translate("HistoryActions", "{} · {}").format(
                        label, title[:30]
                    )
                    for _, _kind, label, title in active[:8]
                )
            )
        self.filter_sessions(self.sidebar.search.text())

    def focus_search(self):
        self.sidebar.show_panel(0)
        self.refresh_sessions()
        self.sidebar.search.setFocus()
        self.sidebar.search.selectAll()

    def filter_menu(self):
        search = self.sidebar.search
        menu = QMenu(self.window)
        for code in FILTERS:
            action = menu.addAction(QCoreApplication.translate("labels", FILTER_LABELS[code]))
            action.setCheckable(True)
            action.setChecked(code == self.history_filter)
            action.setData(code)
        menu.addSeparator()
        group = menu.addMenu(QCoreApplication.translate("HistoryActions", "Group by"))
        for mode in GROUP_LABELS:
            action = group.addAction(QCoreApplication.translate("labels", GROUP_LABELS[mode]))
            action.setCheckable(True)
            action.setChecked(self.group_mode == mode)
            action.setData(mode)
        selected = menu.exec(search.mapToGlobal(search.rect().bottomLeft()))
        if selected:
            code = selected.data()
            if code in FILTERS:
                self.set_history_filter(code)
            elif code in GROUP_LABELS:
                self._set_group_mode(code)
        menu.deleteLater()

    def _set_group_mode(self, mode: str):
        self.group_mode = mode if mode in GROUP_LABELS else "project"
        self.active.settings["session_group"] = self.group_mode
        try:
            config.save_state(self.active.settings)
        except OSError:
            pass
        self.filter_sessions(self.sidebar.search.text())

    def reset_filter(self) -> None:
        self.set_history_filter("all")
        self.sidebar.search.clear()

    def set_history_filter(self, code: str):
        self.history_filter = code
        search = self.sidebar.search
        if code == "all":
            search.setPlaceholderText(
                QCoreApplication.translate("HistoryActions", "Search sessions or projects")
            )
        else:
            search.setPlaceholderText(
                QCoreApplication.translate("HistoryActions", "Search · {}").format(
                    QCoreApplication.translate("labels", FILTER_LABELS.get(code, code))
                )
            )
        self.filter_sessions(search.text())

    def _tag_text(self, row) -> str:
        return " ".join(row.get("tags") or [])

    def filter_sessions(self, text=""):
        query = text.strip().casefold()
        if self.history_filter == TRASH_FILTER:
            try:
                rows = self.store.trash()
            except Exception as exc:
                self.window.statusBar().showMessage(
                    QCoreApplication.translate(
                        "HistoryActions", "Failed to load the trash · {}"
                    ).format(exc),
                    5000,
                )
                rows = []
            rows = [
                row
                for row in rows
                if query in f"{row['title']} {row['project']} {self._tag_text(row)}".casefold()
            ]
        else:
            allowed = FILTERS[self.history_filter]
            rows = [
                row
                for row in self.rows
                if bool(row["archived"]) == (self.history_filter == "archived")
                and (
                    not allowed
                    or row["status"] in allowed
                    or ("running" in allowed and row["id"] in self.active.outbox.pending)
                )
                and query in f"{row['title']} {row['project']} {self._tag_text(row)}".casefold()
            ]
        rows = [row for row in rows if (row["template"] == "team") == self.active.free_mode]
        self._fill_sessions(rows)
        if self.history_filter == TRASH_FILTER:
            self.sidebar.empty.setText(
                QCoreApplication.translate("HistoryActions", "The trash is empty")
            )
        else:
            self.sidebar.empty.setText(
                QCoreApplication.translate("HistoryActions", "No matching sessions")
                if query or self.history_filter != "all"
                else QCoreApplication.translate(
                    "HistoryActions", "Sessions appear here after you send a message"
                )
            )
        self.sidebar.empty.setVisible(not rows)

    def _fill_sessions(self, rows: list[dict]):
        scroll = self.sessions.verticalScrollBar().value()
        self.sessions.blockSignals(True)
        self.sessions.clear()
        groups: dict[str | None, list[dict]] = {None: []}
        if self.history_filter == TRASH_FILTER or self.group_mode == "time":
            for row in rows:
                key = (
                    QCoreApplication.translate("labels", PINNED)
                    if row["pinned"]
                    else time_bucket(row["created"] or 0)
                )
                groups.setdefault(key, []).append(row)
        else:
            for row in rows:
                key = None if row["pinned"] else row["project"] or ""
                groups.setdefault(key, []).append(row)
        for project, items in groups.items():
            if not items:
                continue
            name = (
                QCoreApplication.translate("labels", PINNED)
                if project is None
                else Path(project).name
                if project
                else QCoreApplication.translate("HistoryActions", "No workspace")
            )
            header = QListWidgetItem(name)
            header.setFlags(Qt.ItemFlag.NoItemFlags)
            header.setData(SESSION_HEADER_ROLE, True)
            header.setSizeHint(QSize(0, 28))
            header.setForeground(QColor(theme.MUTED))
            header.setToolTip(project or name)
            self.sessions.addItem(header)
            for row in items:
                title = row["title"] or QCoreApplication.translate("HistoryActions", "New chat")
                item = QListWidgetItem(title.replace("\n", " "))
                item.setData(SESSION_ID_ROLE, row["id"])
                item.setData(SESSION_HEADER_ROLE, False)
                stamp = short_time(row["created"] or 0)
                state = row["status"]
                if row["id"] in self.active.outbox.pending:
                    state, stamp = (
                        "running",
                        QCoreApplication.translate("HistoryActions", "Processing"),
                    )
                elif row["id"] in self.active.outbox.paused:
                    state, stamp = (
                        "waiting",
                        QCoreApplication.translate("HistoryActions", "Queue paused"),
                    )
                elif row["id"] in self.notices:
                    stamp = self._notice_text(row["id"])
                elif state == "waiting":
                    stamp = QCoreApplication.translate("HistoryActions", "Waiting")
                elif state == "running":
                    stamp = QCoreApplication.translate("HistoryActions", "Running")
                item.setData(SESSION_META_ROLE, (state, stamp))
                tags = row.get("tags") or []
                tip = "{}\n{} · {}\n{}".format(
                    title,
                    QCoreApplication.translate(
                        "labels", theme.RUN_LABELS.get(row["status"], row["status"])
                    ),
                    stamp,
                    row["project"],
                )
                if tags:
                    tip += QCoreApplication.translate("HistoryActions", "\nTags: {}").format(
                        ", ".join(tags)
                    )
                item.setToolTip(tip)
                item.setSizeHint(QSize(0, 40))
                self.sessions.addItem(item)
                if row["id"] == self.active.run_id:
                    self.sessions.setCurrentItem(item)
        self.sessions.blockSignals(False)
        self.sessions.verticalScrollBar().setValue(scroll)

    def pick_session(self, run_id: str):
        if self.history_filter == TRASH_FILTER:
            return
        if run_id and run_id != self.active.run_id:
            self.load_run(run_id)

    def load_run(self, run_id: str):
        try:
            if self.store.trashed(run_id):
                self.refresh_sessions()
                return
            record = self.store.get(run_id)
        except Exception as exc:
            self.window.statusBar().showMessage(
                QCoreApplication.translate(
                    "HistoryActions", "Failed to load sessions · {}"
                ).format(exc),
                5000,
            )
            return
        if record:
            self.activation_requested.emit(record)
        else:
            self.window.statusBar().showMessage(
                QCoreApplication.translate("HistoryActions", "The session was deleted"), 4000
            )
            self.refresh_sessions()

    def history_menu(self, position):
        item = self.sessions.itemAt(position)
        if item is None or item.data(SESSION_HEADER_ROLE):
            return
        run_id = item.data(SESSION_ID_ROLE)
        menu = QMenu(self.window)
        if self.history_filter == TRASH_FILTER:
            menu.addAction(
                QCoreApplication.translate("HistoryActions", "Restore"),
                lambda: self._restore_trash(run_id),
            )
            menu.addAction(
                QCoreApplication.translate("HistoryActions", "Delete permanently…"),
                lambda: self._purge_session(run_id),
            )
            menu.exec(self.sessions.viewport().mapToGlobal(position))
            menu.deleteLater()
            return
        status = self.seen_status.get(run_id, "")
        row = next(r for r in self.rows if r["id"] == run_id)
        menu.addAction(
            QCoreApplication.translate("HistoryActions", "Open"), lambda: self.load_run(run_id)
        )
        menu.addAction(
            QCoreApplication.translate("HistoryActions", "Rename…"), lambda: self._rename(row)
        )
        menu.addAction(
            QCoreApplication.translate("HistoryActions", "Unpin")
            if row["pinned"]
            else QCoreApplication.translate("HistoryActions", "Pin"),
            lambda: self._organize(run_id, pinned=not row["pinned"]),
        )
        record = self.store.get(run_id) if status in {"running", "waiting"} else None
        if record and record.team:
            menu.addAction(
                QCoreApplication.translate("HistoryActions", "Agent Activity"),
                lambda: self._team_from_history(run_id),
            )
        elif status in {"running", "waiting"}:
            menu.addAction(
                QCoreApplication.translate("HistoryActions", "Stop"),
                lambda: self._stop_history(run_id),
            )
        elif run_id not in self.active.outbox.pending:
            menu.addAction(
                QCoreApplication.translate("HistoryActions", "Unarchive")
                if row["archived"]
                else QCoreApplication.translate("HistoryActions", "Archive"),
                lambda: self._organize(run_id, archived=not row["archived"]),
            )
        menu.addAction(
            QCoreApplication.translate("HistoryActions", "Edit tags…"),
            lambda: self._edit_tags(row),
        )
        menu.addSeparator()
        menu.addAction(
            QCoreApplication.translate("HistoryActions", "Export"),
            lambda: self._export_history(run_id),
        )
        menu.addAction(
            QCoreApplication.translate("HistoryActions", "Move to trash…"),
            lambda: self.delete_session(run_id),
        )
        menu.exec(self.sessions.viewport().mapToGlobal(position))
        menu.deleteLater()

    def _edit_tags(self, row):
        label, ok = QInputDialog.getText(
            self.window,
            QCoreApplication.translate("HistoryActions", "Edit tags"),
            QCoreApplication.translate(
                "HistoryActions", "Separate tags with commas. Tags work in search and filters"
            ),
            text=", ".join(row.get("tags") or []),
        )
        if not ok:
            return
        tags = []
        for part in label.replace("，", ",").split(","):
            tag = part.strip()[:20]
            if tag and tag not in tags:
                tags.append(tag)
            if len(tags) >= 8:
                break
        self._organize(row["id"], tags=tags)

    def _restore_trash(self, run_id: str):
        try:
            self.store.organize(run_id, deleted=0, archived=0)
        except Exception as exc:
            self.window.statusBar().showMessage(
                QCoreApplication.translate("HistoryActions", "Restore failed · {}").format(exc),
                5000,
            )
            return
        self.refresh_sessions()
        self.filter_sessions(self.sidebar.search.text())

    def _purge_session(self, run_id: str):
        if not self.store.trashed(run_id) or self._in_progress(run_id):
            return
        choice = QMessageBox.question(
            self.window,
            QCoreApplication.translate("HistoryActions", "Delete permanently"),
            QCoreApplication.translate(
                "HistoryActions",
                "This cannot be undone. The run record is removed too. Git branches and "
                "worktrees created in Free Collaboration are kept.",
            ),
        )
        if choice != QMessageBox.StandardButton.Yes:
            return
        try:
            if self._in_progress(run_id) or not self.store.trashed(run_id):
                return
            self.store.delete(run_id)
            if run_id == self.active.run_id:
                self.activation_requested.emit(None)
            self.active.outbox.discard(run_id)
            self.save_requested.emit()
        except Exception as exc:
            QMessageBox.warning(
                self.window,
                QCoreApplication.translate("HistoryActions", "Delete failed"),
                str(exc),
            )
            return
        self.refresh_sessions()
        self.filter_sessions(self.sidebar.search.text())

    def _rename(self, row):
        label, ok = QInputDialog.getText(
            self.window,
            QCoreApplication.translate("HistoryActions", "Rename session"),
            QCoreApplication.translate(
                "HistoryActions", "Name shown in the list. Leave empty to restore the title"
            ),
            text=row["title"],
        )
        if ok:
            self._organize(row["id"], label=label)

    def _organize(self, run_id, **values):
        try:
            self.store.organize(run_id, **values)
        except Exception as exc:
            self.window.statusBar().showMessage(
                QCoreApplication.translate(
                    "HistoryActions", "Session update failed · {}"
                ).format(exc),
                5000,
            )
            return
        self.refresh_sessions()
        if values.get("archived") and self.active.run_id == run_id:
            self.activation_requested.emit(None)

    def _in_progress(self, run_id):
        record = self.store.get(run_id)
        return (
            run_id in self.active.confirming
            or run_id in self.active.outbox.pending
            or bool(
                record and (record.status == "running" or (record.team and record.team.busy))
            )
        )

    def delete_session(self, run_id: str):
        if self._in_progress(run_id):
            QMessageBox.information(
                self.window,
                QCoreApplication.translate("HistoryActions", "Running"),
                QCoreApplication.translate("HistoryActions", "Stop this session first."),
            )
            return
        choice = QMessageBox.question(
            self.window,
            QCoreApplication.translate("HistoryActions", "Move to trash"),
            QCoreApplication.translate(
                "HistoryActions",
                "The session is hidden from the list. You can restore it from the Trash filter.",
            ),
        )
        if choice != QMessageBox.StandardButton.Yes:
            return
        try:
            if self._in_progress(run_id):
                return
            self.store.organize(run_id, deleted=1)
        except Exception as exc:
            QMessageBox.warning(
                self.window,
                QCoreApplication.translate("HistoryActions", "Delete failed"),
                str(exc),
            )
            return
        if run_id == self.active.run_id:
            self.activation_requested.emit(None)
        self.active.outbox.archive(run_id)
        self.forget_requested.emit(run_id)
        self.notices.pop(run_id, None)
        self.save_requested.emit()
        self.refresh_sessions()

    def _team_from_history(self, run_id):
        self.pick_session(run_id)
        if self.active.run_id == run_id:
            self.board_requested.emit(True)

    def _stop_history(self, run_id: str):
        self.stop_requested.emit(run_id)

    def _export_history(self, run_id: str):
        self.export_requested.emit(run_id)
