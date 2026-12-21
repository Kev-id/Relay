"""会话列表动作：刷新与分组、切换、右键菜单、标签、回收站与删除。"""

from datetime import date, timedelta
from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QInputDialog, QListWidgetItem, QMenu, QMessageBox

from ... import config
from .. import theme
from .sidebar import SESSION_HEADER_ROLE, SESSION_ID_ROLE, SESSION_META_ROLE, short_time

FILTERS = {
    "全部会话": None,
    "待我处理": {"waiting", "failed"},
    "运行中": {"running"},
    "草稿": {"draft"},
    "已完成": {"completed"},
    "已归档": None,
    "回收站": None,
}

TRASH_FILTER = "回收站"


def time_bucket(stamp: float) -> str:
    day = date.fromtimestamp(stamp or 0)
    today = date.today()
    if day == today:
        return "今天"
    if day == today - timedelta(days=1):
        return "昨天"
    if (today - day).days < 7:
        return "近 7 天"
    return "更早"


class HistoryActions:
    def notify_session(self, owner, message):
        self.notices[owner] = message
        self.sessions_key = None
        self.refresh_sessions()

    def _activity_rows(self):
        for row in self.rows:
            owner = row["id"]
            if owner in self.pending:
                label = "处理中"
            elif owner in self.paused:
                label = "已暂停"
            elif row["status"] in ("waiting", "running"):
                label = "等你确认" if row["status"] == "waiting" else "运行中"
            elif owner in self.notices:
                label = self.notices[owner]
            else:
                continue
            yield owner, label, row["title"] or "新会话"

    def _task_menu(self):
        menu = self.sidebar.task_menu
        menu.clear()
        for owner, label, title in self._activity_rows():
            action = menu.addAction(f"{label}   ·   {title[:26].replace('&', '&&')}")
            action.setToolTip(title)
            action.triggered.connect(lambda _=False, key=owner: self._pick_session(key))

    def refresh_sessions(self):
        try:
            rows = self.store.history()
        except Exception as exc:
            self.statusBar().showMessage(f"读取会话列表失败 · {exc}", 5000)
            return
        key = tuple(
            (
                row["id"],
                row["status"],
                row["title"],
                row["created"],
                row["project"],
                row["pinned"],
                row["archived"],
                tuple(row.get("tags") or []),
                row["id"] in self.pending,
                row["id"] in self.paused,
            )
            for row in rows
        )
        for row in rows:
            previous = self.seen_status.get(row["id"])
            if previous and previous != row["status"] and row["id"] != self.run_id:
                labels = {"waiting": "等你确认", "completed": "已完成", "failed": "运行失败"}
                if row["status"] in labels:
                    self.notices[row["id"]] = labels[row["status"]]
                else:
                    self.notices.pop(row["id"], None)
                self._flash_status(row["status"])
        self.seen_status = {row["id"]: row["status"] for row in rows}
        if key == self.sessions_key:
            return
        self.sessions_key = key
        self.rows = rows
        self.notices = {k: v for k, v in self.notices.items() if k in self.seen_status}
        active = list(self._activity_rows())
        self.sidebar.tasks.setVisible(bool(active))
        if active:
            waiting = sum(label == "等你确认" for _, label, _ in active)
            info = f"{waiting} 待确认" if waiting else "查看进度"
            if self.notices:
                info = f"{len(self.notices)} 条新动态"
            self.sidebar.tasks.setText(f"任务 {len(active)}    ·    {info}")
            self.sidebar.tasks.setToolTip(
                "\n".join(f"{label} · {title[:30]}" for _, label, title in active[:8])
            )
        self._filter_sessions(self.sidebar.search.text())

    def focus_search(self):
        self._show_panel(0)
        self.sidebar.search.setFocus()
        self.sidebar.search.selectAll()

    def _filter_menu(self):
        search = self.sidebar.search
        menu = QMenu(self)
        for label in FILTERS:
            action = menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(label == self.history_filter)
        menu.addSeparator()
        group = menu.addMenu("分组方式")
        for mode, label in (("project", "按工作区"), ("time", "按时间")):
            action = group.addAction(label)
            action.setCheckable(True)
            action.setChecked(self.group_mode == mode)
        selected = menu.exec(search.mapToGlobal(search.rect().bottomLeft()))
        if selected:
            if selected.text() in FILTERS:
                self.set_history_filter(selected.text())
            elif selected.text() in {"按工作区", "按时间"}:
                self._set_group_mode(selected.text())
        menu.deleteLater()

    def _set_group_mode(self, label: str):
        self.group_mode = "time" if label == "按时间" else "project"
        self.state["session_group"] = self.group_mode
        try:
            config.save_state(self.state)
        except OSError:
            pass
        self._filter_sessions(self.sidebar.search.text())

    def set_history_filter(self, name):
        self.history_filter = name
        search = self.sidebar.search
        search.setPlaceholderText("搜索会话或项目" if name == "全部会话" else f"搜索 · {name}")
        self._filter_sessions(search.text())

    def _tag_text(self, row) -> str:
        return " ".join(row.get("tags") or [])

    def _filter_sessions(self, text=""):
        query = text.strip().casefold()
        if self.history_filter == TRASH_FILTER:
            try:
                rows = self.store.trash()
            except Exception as exc:
                self.statusBar().showMessage(f"读取回收站失败 · {exc}", 5000)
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
                for row in getattr(self, "rows", [])
                if bool(row["archived"]) == (self.history_filter == "已归档")
                and (
                    not allowed
                    or row["status"] in allowed
                    or ("running" in allowed and row["id"] in self.pending)
                )
                and query in f"{row['title']} {row['project']} {self._tag_text(row)}".casefold()
            ]
        rows = [row for row in rows if (row["template"] == "team") == self.free_mode]
        self._fill_sessions(rows)
        if self.history_filter == TRASH_FILTER:
            self.sidebar.empty.setText("回收站是空的")
        else:
            self.sidebar.empty.setText(
                "没有匹配的会话"
                if query or self.history_filter != "全部会话"
                else "发送消息后，会话会出现在这里"
            )
        self.sidebar.empty.setVisible(not rows)

    def _fill_sessions(self, rows: list[dict]):
        scroll = self.sessions.verticalScrollBar().value()
        self.sessions.blockSignals(True)
        self.sessions.clear()
        groups: dict[str | None, list[dict]] = {None: []}
        if self.history_filter == TRASH_FILTER or self.group_mode == "time":
            for row in rows:
                key = "已置顶" if row["pinned"] else time_bucket(row["created"] or 0)
                groups.setdefault(key, []).append(row)
        else:
            for row in rows:
                key = None if row["pinned"] else row["project"] or ""
                groups.setdefault(key, []).append(row)
        for project, items in groups.items():
            if not items:
                continue
            name = (
                "已置顶"
                if project is None
                else Path(project).name
                if project
                else "未绑定工作区"
            )
            header = QListWidgetItem(name)
            header.setFlags(Qt.ItemFlag.NoItemFlags)
            header.setData(SESSION_HEADER_ROLE, True)
            header.setSizeHint(QSize(0, 28))
            header.setForeground(QColor(theme.MUTED))
            header.setToolTip(project or name)
            self.sessions.addItem(header)
            for row in items:
                title = row["title"] or "新会话"
                item = QListWidgetItem(title.replace("\n", " "))
                item.setData(SESSION_ID_ROLE, row["id"])
                item.setData(SESSION_HEADER_ROLE, False)
                stamp = short_time(row["created"] or 0)
                state = row["status"]
                if row["id"] in self.pending:
                    state, stamp = "running", "处理中"
                elif row["id"] in self.paused:
                    state, stamp = "waiting", "队列暂停"
                elif row["id"] in self.notices:
                    stamp = self.notices[row["id"]]
                elif state == "waiting":
                    stamp = "待确认"
                elif state == "running":
                    stamp = "运行中"
                item.setData(SESSION_META_ROLE, (state, stamp))
                tags = row.get("tags") or []
                tip = (
                    f"{title}\n{theme.RUN_LABELS.get(row['status'], row['status'])} · {stamp}"
                    f"\n{row['project']}"
                )
                if tags:
                    tip += "\n标签：" + "、".join(tags)
                item.setToolTip(tip)
                item.setSizeHint(QSize(0, 40))
                self.sessions.addItem(item)
                if row["id"] == self.run_id:
                    self.sessions.setCurrentItem(item)
        self.sessions.blockSignals(False)
        self.sessions.verticalScrollBar().setValue(scroll)

    def _pick_session(self, run_id: str):
        if self.history_filter == TRASH_FILTER:
            return
        if run_id and run_id != self.run_id:
            self._load_run(run_id)

    def _load_run(self, run_id: str):
        if self.store.trashed(run_id):
            return
        record = self.store.get(run_id)
        if record:
            self._activate(record)
        else:
            self.statusBar().showMessage("会话已被删除", 4000)
            self.refresh_sessions()

    def _history_menu(self, position):
        item = self.sessions.itemAt(position)
        if item is None or item.data(SESSION_HEADER_ROLE):
            return
        run_id = item.data(SESSION_ID_ROLE)
        menu = QMenu(self)
        if self.history_filter == TRASH_FILTER:
            menu.addAction("恢复", lambda: self._restore_trash(run_id))
            menu.addAction("彻底删除…", lambda: self._purge_session(run_id))
            menu.exec(self.sessions.viewport().mapToGlobal(position))
            menu.deleteLater()
            return
        status = self.seen_status.get(run_id, "")
        row = next(r for r in self.rows if r["id"] == run_id)
        menu.addAction("打开", lambda: self._load_run(run_id))
        menu.addAction("重命名…", lambda: self._rename(row))
        menu.addAction(
            "取消置顶" if row["pinned"] else "置顶",
            lambda: self._organize(run_id, pinned=not row["pinned"]),
        )
        record = self.store.get(run_id) if status in {"running", "waiting"} else None
        if record and record.team:
            menu.addAction("CLI 状态板", lambda: self._team_from_history(run_id))
        elif status in {"running", "waiting"}:
            menu.addAction("停止", lambda: self._stop_history(run_id))
        elif run_id not in self.pending:
            menu.addAction(
                "取消归档" if row["archived"] else "归档",
                lambda: self._organize(run_id, archived=not row["archived"]),
            )
        menu.addAction("编辑标签…", lambda: self._edit_tags(row))
        menu.addSeparator()
        menu.addAction("导出", lambda: self._export_history(run_id))
        menu.addAction("移入回收站…", lambda: self._delete_session(run_id))
        menu.exec(self.sessions.viewport().mapToGlobal(position))
        menu.deleteLater()

    def _edit_tags(self, row):
        label, ok = QInputDialog.getText(
            self,
            "编辑标签",
            "标签之间用逗号分隔，可用于搜索筛选",
            text="，".join(row.get("tags") or []),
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
            self.statusBar().showMessage(f"恢复失败 · {exc}", 5000)
            return
        self.refresh_sessions()
        self._filter_sessions(self.sidebar.search.text())

    def _purge_session(self, run_id: str):
        if not self.store.trashed(run_id) or self._in_progress(run_id):
            return
        choice = QMessageBox.question(
            self,
            "彻底删除",
            "删除后无法恢复。运行记录也会一并清除。自由协作创建的 Git 分支和工作树仍会保留。",
        )
        if choice != QMessageBox.StandardButton.Yes:
            return
        try:
            if self._in_progress(run_id) or not self.store.trashed(run_id):
                return
            self.store.delete(run_id)
            if run_id == self.run_id:
                self._activate(None)
            self.drafts.pop(run_id, None)
            self.paused.discard(run_id)
            self.save_drafts()
        except Exception as exc:
            QMessageBox.warning(self, "删除失败", str(exc))
            return
        self.refresh_sessions()
        self._filter_sessions(self.sidebar.search.text())

    def _rename(self, row):
        label, ok = QInputDialog.getText(
            self, "重命名会话", "列表名称，留空恢复原名", text=row["title"]
        )
        if ok:
            self._organize(row["id"], label=label)

    def _organize(self, run_id, **values):
        try:
            self.store.organize(run_id, **values)
        except Exception as exc:
            self.statusBar().showMessage(f"整理会话失败 · {exc}", 5000)
            return
        self.refresh_sessions()
        if values.get("archived") and self.run_id == run_id:
            self._activate(None)

    def _in_progress(self, run_id):
        record = self.store.get(run_id)
        return (
            run_id in self.confirming
            or run_id in self.pending
            or bool(
                record and (record.status == "running" or (record.team and record.team.busy))
            )
        )

    def _delete_session(self, run_id: str):
        if self._in_progress(run_id):
            QMessageBox.information(self, "运行中", "先停止这个会话。")
            return
        choice = QMessageBox.question(
            self, "移入回收站", "会话会从列表隐藏，可在「回收站」筛选中恢复。"
        )
        if choice != QMessageBox.StandardButton.Yes:
            return
        try:
            if self._in_progress(run_id):
                return
            self.store.organize(run_id, deleted=1)
        except Exception as exc:
            QMessageBox.warning(self, "删除失败", str(exc))
            return
        if run_id == self.run_id:
            self._activate(None)
        if self._draft(run_id).queue:
            self.paused.add(run_id)
        self.panel.forget_session(run_id)
        self.errors.pop(run_id, None)
        self.notices.pop(run_id, None)
        self.save_drafts()
        self.refresh_sessions()

    def _team_from_history(self, run_id):
        self._pick_session(run_id)
        if self.run_id == run_id:
            self.show_board(True)

    def _stop_history(self, run_id: str):
        request = self.bridge.change(run_id, "cancel")
        self.requests[request] = self._changed

    def _export_history(self, run_id: str):
        request = self.bridge.export(run_id)
        self.requests[request] = self._exported
