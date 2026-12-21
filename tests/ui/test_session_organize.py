"""会话整理：标签、时间分组、回收站与恢复。"""

import time

from PySide6.QtWidgets import QMessageBox

from relay.core.state import Job, Run, Store
from relay.ui.shell.history_actions import time_bucket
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
    assert time_bucket(now) == "今天"
    assert time_bucket(now - day) == "昨天"
    assert time_bucket(now - 2 * day) == "近 7 天"
    assert time_bucket(now - 6 * day) == "近 7 天"
    assert time_bucket(now - 8 * day) == "更早"
    assert time_bucket(0) == "更早"


def test_delete_session_moves_to_trash(window, monkeypatch):
    run = make_run("要删除的任务")
    window.store.save(run)
    window.refresh_sessions()
    assert run.id in [row["id"] for row in window.rows]
    monkeypatch.setattr(
        "relay.ui.shell.history_actions.QMessageBox.question",
        lambda *args, **kwargs: QMessageBox.StandardButton.Yes,
    )
    window._delete_session(run.id)
    assert run.id not in [row["id"] for row in window.store.history()]
    assert [row["id"] for row in window.store.trash()] == [run.id]


def test_trash_view_and_restore(window, monkeypatch):
    run = make_run("进回收站的任务")
    window.store.save(run)
    window.refresh_sessions()
    monkeypatch.setattr(
        "relay.ui.shell.history_actions.QMessageBox.question",
        lambda *args, **kwargs: QMessageBox.StandardButton.Yes,
    )
    window._delete_session(run.id)
    window.set_history_filter("回收站")
    assert visible_ids(window.sessions) == [run.id]
    window._restore_trash(run.id)
    assert [row["id"] for row in window.store.history()] == [run.id]


def test_purge_removes_permanently(window, monkeypatch):
    run = make_run("彻底删除的任务")
    window.store.save(run)
    window.refresh_sessions()
    monkeypatch.setattr(
        "relay.ui.shell.history_actions.QMessageBox.question",
        lambda *args, **kwargs: QMessageBox.StandardButton.Yes,
    )
    window._delete_session(run.id)
    window._purge_session(run.id)
    assert window.store.get(run.id) is None
    assert window.store.trash() == []


def test_tags_searchable_in_list(window):
    run = make_run("带标签的任务")
    window.store.save(run)
    window.refresh_sessions()
    window._organize(run.id, tags=["建模"])
    row = next(row for row in window.store.history() if row["id"] == run.id)
    assert row["tags"] == ["建模"]
    window._filter_sessions("建模")
    assert visible_ids(window.sessions) == [run.id]
    window._filter_sessions("不存在的标签")
    assert visible_ids(window.sessions) == []


def test_time_grouping_and_back(window):
    today = make_run("今天的任务", created=time.time())
    older = make_run("八天前的任务", created=time.time() - 8 * 24 * 3600)
    window.store.save(today)
    window.store.save(older)
    window.refresh_sessions()
    window._set_group_mode("按时间")
    assert "今天" in headers(window.sessions)
    assert "更早" in headers(window.sessions)
    window._set_group_mode("按工作区")
    assert window.group_mode == "project"
    assert "未绑定工作区" in headers(window.sessions)
