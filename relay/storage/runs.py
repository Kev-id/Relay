"""SQLite session store compatible with existing tables, serials, and session metadata."""

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from ..core.sessions.models import Run


def _ensure_schema(db: sqlite3.Connection) -> None:
    db.execute("""CREATE TABLE IF NOT EXISTS runs (
        id TEXT PRIMARY KEY, created REAL, title TEXT, template TEXT,
        status TEXT, snapshot TEXT NOT NULL, project TEXT DEFAULT ''
    )""")
    columns = {row["name"] for row in db.execute("PRAGMA table_info(runs)")}
    if "project" not in columns:
        db.execute("ALTER TABLE runs ADD COLUMN project TEXT DEFAULT ''")
    # The UI polls serial numbers to avoid repeatedly loading large snapshots.
    db.execute("""CREATE TABLE IF NOT EXISTS updates (
        id TEXT PRIMARY KEY, serial INTEGER NOT NULL
    )""")
    db.execute("""CREATE TABLE IF NOT EXISTS session_meta (
        id TEXT PRIMARY KEY, label TEXT DEFAULT '', pinned INTEGER DEFAULT 0,
        archived INTEGER DEFAULT 0
    )""")
    columns = {row["name"] for row in db.execute("PRAGMA table_info(session_meta)")}
    if "deleted" not in columns:
        db.execute("ALTER TABLE session_meta ADD COLUMN deleted INTEGER DEFAULT 0")
    if "tags" not in columns:
        db.execute("ALTER TABLE session_meta ADD COLUMN tags TEXT DEFAULT ''")
    db.execute("CREATE INDEX IF NOT EXISTS runs_by_time ON runs(created DESC)")
    # Relay 0.10 saved free collaboration sessions as drafts. Migrate them once
    # so listing sessions does not require parsing snapshots.
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='runs_by_template'").fetchone():
        db.execute(
            "UPDATE runs SET template='team' WHERE template='draft' AND json_type(snapshot,'$.team')='object'"
        )
        db.execute("CREATE INDEX runs_by_template ON runs(template)")


class Store:
    def __init__(self, file: Path):
        file.parent.mkdir(parents=True, exist_ok=True)
        self.file = file
        with self.connect() as db:
            _ensure_schema(db)
            self._recover_interrupted(db)

    def _recover_interrupted(self, db: sqlite3.Connection) -> None:
        """Restore UI state on startup without repeating billable model calls."""
        for row in db.execute("SELECT snapshot FROM runs WHERE status='running'").fetchall():
            run = Run.model_validate_json(row[0])
            if run.team:
                run.team.interrupt()
            else:
                run.interrupt(
                    "Interrupted before completion. Finished steps were preserved; review before continuing."
                )
            self._write(db, run)

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.file, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    @staticmethod
    def _write(db: sqlite3.Connection, run: Run) -> int:
        db.execute(
            "INSERT OR REPLACE INTO runs (id, created, title, template, status, snapshot, project) "
            "VALUES (?,?,?,?,?,?,?)",
            (
                run.id,
                run.created,
                run.job.question[:90],
                "team" if run.team else run.job.template,
                run.list_status,
                run.model_dump_json(),
                run.job.project,
            ),
        )
        return db.execute(
            "INSERT INTO updates(id, serial) VALUES (?, 1) "
            "ON CONFLICT(id) DO UPDATE SET serial = serial + 1 RETURNING serial",
            (run.id,),
        ).fetchone()[0]

    def save(self, run: Run) -> None:
        with self.connect() as db:
            serial = self._write(db, run)
        # Update the in-memory serial only after the transaction commits.
        run._serial = serial

    def serial(self, run_id: str) -> int:
        with self.connect() as db:
            row = db.execute("SELECT serial FROM updates WHERE id=?", (run_id,)).fetchone()
        return int(row["serial"]) if row else 0

    def trashed(self, run_id: str) -> bool:
        with self.connect() as db:
            row = db.execute(
                "SELECT deleted FROM session_meta WHERE id=?", (run_id,)
            ).fetchone()
        return bool(row and row[0])

    def get(self, run_id: str) -> Run | None:
        with self.connect() as db:
            row = db.execute(
                "SELECT snapshot, COALESCE(serial,0) FROM runs LEFT JOIN updates USING(id) WHERE id=?",
                (run_id,),
            ).fetchone()
        if not row:
            return None
        run = Run.model_validate_json(row[0])
        run._serial = row[1]
        return run

    def organize(
        self,
        run_id: str,
        *,
        label=None,
        pinned=None,
        archived=None,
        deleted=None,
        tags=None,
    ):
        """Keep session list edits separate from snapshot writes to prevent lost updates."""
        with self.connect() as db:
            db.execute(
                "INSERT OR IGNORE INTO session_meta(id) SELECT id FROM runs WHERE id=?",
                (run_id,),
            )
            db.execute(
                """UPDATE session_meta SET label=COALESCE(?, label),
                pinned=COALESCE(?, pinned), archived=COALESCE(?, archived),
                deleted=COALESCE(?, deleted), tags=COALESCE(?, tags) WHERE id=?""",
                (
                    label.strip()[:90] if label is not None else None,
                    pinned,
                    archived,
                    deleted,
                    json.dumps(tags, ensure_ascii=False) if tags is not None else None,
                    run_id,
                ),
            )

    @staticmethod
    def _row_tags(row) -> list[str]:
        try:
            tags = json.loads(row.pop("tags") or "[]")
        except ValueError:
            tags = []
        return tags if isinstance(tags, list) else []

    def _history_where(self, deleted: int):
        with self.connect() as db:
            rows = db.execute(
                """SELECT r.id, r.created, COALESCE(NULLIF(m.label,''), r.title) AS title,
                   r.template, r.status, r.project, COALESCE(m.pinned,0) AS pinned,
                   COALESCE(m.archived,0) AS archived, COALESCE(m.tags,'') AS tags
                   FROM runs r LEFT JOIN session_meta m ON r.id=m.id
                   WHERE COALESCE(m.deleted,0)=? ORDER BY r.created DESC""",
                (deleted,),
            )
            result = []
            for row in rows:
                entry = dict(row)
                entry["tags"] = self._row_tags(entry)
                result.append(entry)
            return result

    def history(self):
        return self._history_where(0)

    def trash(self):
        """List trashed sessions whose snapshots remain recoverable until permanent deletion."""
        return self._history_where(1)

    def delete(self, run_id: str):
        with self.connect() as db:
            db.execute("DELETE FROM runs WHERE id=?", (run_id,))
            db.execute("DELETE FROM updates WHERE id=?", (run_id,))
            db.execute("DELETE FROM session_meta WHERE id=?", (run_id,))
