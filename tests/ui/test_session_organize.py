"""会话整理：标签、时间分组、回收站与恢复。"""

import time

from PySide6.QtWidgets import QMessageBox

from relay.core.state import Job, Run, Store
from relay.ui.shell.controllers.history import time_bucket
from relay.ui.shell.sidebar import SESSION_HEADER_ROLE, SESSION_ID_ROLE


def make_run(question="任务", created=None) -> Run:
    job = Job(template="draft", question=question)
    run = Run(job=job, status="completed")
    if created is not None:
        run.created = created
    return run


def visible_ids(sessions) -> list[str]:
    return [
        sessions.item(i).data(SESSION_ID_ROLE)
        for i in range(sessions.count())
        if not sessions.item(i).data(SESSION_HEADER_ROLE)
    ]


def headers(sessions) -> list[str]:
    return [
        sessions.item(i).text()
        for i in range(sessions.count())
        if sessions.item(i).data(SESSION_HEADER_ROLE)
    ]


def test_soft_delete_moves_to_trash_and_restores(tmp_path):
    store = Store(tmp_path / "runs.sqlite3")
    run = make_run()
    store.save(run)
    assert [row["id"] for row in store.history()] == [run.id]
    store.organize(run.id, deleted=1)
    assert store.history() == []
    assert [row["id"] for row in store.trash()] == [run.id]
    store.organize(run.id, deleted=0, archived=0)
    assert [row["id"] for row in store.history()] == [run.id]
    assert store.trash() == []


def test_tags_roundtrip(tmp_path):
    store = Store(tmp_path / "runs.sqlite3")
    run = make_run()
    store.save(run)
    store.organize(run.id, tags=["建模", "需复核"])
    assert store.history()[0]["tags"] == ["建模", "需复核"]
    store.organize(run.id, tags=[])
    assert store.history()[0]["tags"] == []


def test_tags_survive_bad_json(tmp_path):
    store = Store(tmp_path / "runs.sqlite3")
    run = make_run()
    store.save(run)
    with store.connect() as db:
        db.execute("UPDATE session_meta SET tags='{broken' WHERE id=?", (run.id,))
    assert store.history()[0]["tags"] == []


def test_time_buckets():
    now = time.time()
    day = 24 * 3600
    assert time_bucket(now) == "Today"
    assert time_bucket(now - day) == "Yesterday"
    assert time_bucket(now - 2 * day) == "Last 7 days"
    assert time_bucket(now - 6 * day) == "Last 7 days"
    assert time_bucket(now - 8 * day) == "Earlier"
    assert time_bucket(0) == "Earlier"


def test_delete_session_moves_to_trash(window, monkeypatch):
    run = make_run("要删除的任务")
    window.store.save(run)
    window.history.refresh_sessions()
    assert run.id in [row["id"] for row in window.history.rows]
    monkeypatch.setattr(
        "relay.ui.shell.controllers.history.QMessageBox.question",
        lambda *args, **kwargs: QMessageBox.StandardButton.Yes,
    )
    window.history.delete_session(run.id)
    assert run.id not in [row["id"] for row in window.store.history()]
    assert [row["id"] for row in window.store.trash()] == [run.id]


def test_trash_view_and_restore(window, monkeypatch):
    run = make_run("进回收站的任务")
    window.store.save(run)
    window.history.refresh_sessions()
    monkeypatch.setattr(
        "relay.ui.shell.controllers.history.QMessageBox.question",
        lambda *args, **kwargs: QMessageBox.StandardButton.Yes,
    )
    window.history.delete_session(run.id)
    window.history.set_history_filter("trash")
    assert visible_ids(window.sessions) == [run.id]
    window.history._restore_trash(run.id)
    assert [row["id"] for row in window.store.history()] == [run.id]


def test_purge_removes_permanently(window, monkeypatch):
    run = make_run("彻底删除的任务")
    window.store.save(run)
    window.history.refresh_sessions()
    monkeypatch.setattr(
        "relay.ui.shell.controllers.history.QMessageBox.question",
        lambda *args, **kwargs: QMessageBox.StandardButton.Yes,
    )
    window.history.delete_session(run.id)
    window.history._purge_session(run.id)
    assert window.store.get(run.id) is None
    assert window.store.trash() == []


def test_tags_searchable_in_list(window):
    run = make_run("带标签的任务")
    window.store.save(run)
    window.history.refresh_sessions()
    window.history._organize(run.id, tags=["建模"])
    row = next(row for row in window.store.history() if row["id"] == run.id)
    assert row["tags"] == ["建模"]
    window.history.filter_sessions("建模")
    assert visible_ids(window.sessions) == [run.id]
    window.history.filter_sessions("不存在的标签")
    assert visible_ids(window.sessions) == []


def test_time_grouping_and_back(window):
    today = make_run("今天的任务", created=time.time())
    older = make_run("八天前的任务", created=time.time() - 8 * 24 * 3600)
    window.store.save(today)
    window.store.save(older)
    window.history.refresh_sessions()
    window.history._set_group_mode("time")
    assert "Today" in headers(window.sessions)
    assert "Earlier" in headers(window.sessions)
    window.history._set_group_mode("project")
    assert window.history.group_mode == "project"
    assert "No workspace" in headers(window.sessions)
