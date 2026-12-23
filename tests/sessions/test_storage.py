"""数据库兼容性及事务边界。仅使用临时库。"""

import sqlite3
from contextlib import contextmanager

import pytest

from relay.core.sessions.models import Job, Run
from relay.core.state import Run as PublicRun
from relay.core.state import Store as PublicStore
from relay.core.team.models import Team
from relay.storage.runs import Store


def test_existing_public_imports_stay_compatible():
    assert PublicRun is Run
    assert PublicStore is Store


def test_upgrade_legacy_session_preserves_snapshot_and_metadata(tmp_path):
    path = tmp_path / "runs.sqlite3"
    run = Run(job=Job(template="draft", question="旧分工"), status="draft", team=Team())
    with sqlite3.connect(path) as db:
        db.executescript("""
            CREATE TABLE runs(id TEXT PRIMARY KEY, created REAL, title TEXT,
                template TEXT, status TEXT, snapshot TEXT NOT NULL);
            CREATE TABLE session_meta(id TEXT PRIMARY KEY, label TEXT, pinned INTEGER,
                archived INTEGER);
        """)
        db.execute(
            "INSERT INTO runs VALUES (?, ?, ?, 'draft', 'draft', ?)",
            (run.id, run.created, run.job.question, run.model_dump_json()),
        )
        db.execute("INSERT INTO session_meta VALUES (?, '保留名称', 1, 0)", (run.id,))

    store = Store(path)
    old = store.get(run.id)
    assert old.model_dump() == run.model_dump()
    assert old.saved_serial == 0
    store.save(old)
    store.organize(run.id, tags=["保留标签"])
    reopened = Store(path)
    (row,) = reopened.history()
    assert (row["title"], row["pinned"], row["tags"]) == ("保留名称", 1, ["保留标签"])
    assert row["template"] == "team"
    assert reopened.get(run.id).saved_serial == old.saved_serial == 1


def test_rollback_does_not_advance_saved_version(tmp_path, monkeypatch):
    store = Store(tmp_path / "runs.sqlite3")
    run = Run(job=Job(template="draft", question="已保存"), status="draft")
    store.save(run)
    before = run.saved_serial
    connect = store.connect

    @contextmanager
    def abort_commit():
        with connect() as db:
            yield db
            raise sqlite3.OperationalError("模拟事务回滚")

    run.job.question = "未提交"
    with monkeypatch.context() as patch:
        patch.setattr(store, "connect", abort_commit)
        with pytest.raises(sqlite3.OperationalError, match="模拟事务回滚"):
            store.save(run)
    assert store.serial(run.id) == run.saved_serial == before
    assert store.get(run.id).job.question == "已保存"
    store.save(run)
    assert store.get(run.id).saved_serial == before + 1


def test_interrupted_running_session_recovers_with_english_message(tmp_path):
    path = tmp_path / "runs.sqlite3"
    store = Store(path)
    run = Run(job=Job(template="draft", question="task"), status="running")
    store.save(run)
    recovered = Store(path).get(run.id)
    assert recovered.status == "cancelled"
    assert (
        recovered.error
        == "Interrupted before completion. Finished steps were preserved; review before continuing."
    )
