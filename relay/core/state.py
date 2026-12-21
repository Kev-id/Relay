"""一次运行是一份完整快照。单进程内每次运行只由一个调度协程管理。"""

import hashlib
import json
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    OnErrorOmit,
    PrivateAttr,
    field_validator,
    model_validator,
)

from ..providers import Target
from .blueprint import Blueprint
from .team.models import Team
from .workspace import Change

Role = Literal["a", "b", "editor"]
Status = Literal[
    "draft", "running", "waiting", "completed", "failed", "cancelled", "infeasible"
]

MAX_NODES = 12
MAX_PARALLEL = 4
MAX_WAKES = 24
Supervision = Literal["adaptive", "milestone", "manual"]
SUPERVISION_LABELS = {
    "milestone": "关键时刻",
    "adaptive": "每批完成后",
    "manual": "仅在我发消息时",
}

DEMO_QUESTION = (
    "将 100 箱救援物资提前分给 A、B 两地，不可事后调拨。需求分别有两种情景，"
    "75% 的概率为 (80, 20)，25% 的概率为 (30, 70)。"
    "在任一情景的总缺口都不超过 30 箱的条件下，如何最小化期望总缺口？"
)


class Job(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    template: Literal["demo", "research", "mcm", "optimization", "pipeline", "draft"]
    flow: Blueprint | None = None
    project: str = ""
    files: list[str] = Field(default_factory=list, max_length=32)
    context: str = Field(default="", max_length=60000)
    question: str = Field(default="", max_length=20000)
    attachment: str = Field(default="", max_length=50000)
    filename: str = Field(default="", max_length=200)
    roles: dict[Role, Target] = Field(default_factory=dict)
    controller: Target | None = None
    checkpoint: bool = False
    supervision: Supervision = "adaptive"
    wake_limit: int = Field(default=MAX_WAKES, ge=1, le=MAX_WAKES)

    @model_validator(mode="after")
    def check_job(self) -> Self:
        if self.template == "draft":
            # 草稿可以先建立会话，之后再绑定工作区。
            return self
        if self.template == "pipeline":
            if not self.flow or not self.question:
                raise ValueError("请填写任务并配置流程")
            if not self.project and (
                self.files or any(n.mode == "native" for n in self.flow.nodes)
            ):
                raise ValueError("使用项目文件或原生执行时请先打开项目")
        elif self.flow:
            raise ValueError("旧模板不接受任务图")
        elif self.template == "demo":
            self.question, self.attachment, self.filename, self.roles = (
                DEMO_QUESTION,
                "",
                "",
                {},
            )
        elif not self.question or set(self.roles) != {"a", "b", "editor"}:
            raise ValueError("真实任务需要题目和三个角色")
        return self

    @property
    def numeric(self) -> bool:
        return self.template in {"demo", "optimization"}


class Check(BaseModel):
    """Agent 自述的证据，Relay 只记录来源，不把它当成独立验证结果。"""

    model_config = ConfigDict(str_strip_whitespace=True)
    claim: str = Field(min_length=1, max_length=160)
    status: Literal["支持", "反例", "待核"]
    basis: str = Field(min_length=1, max_length=240)
    impact: str = Field(default="", max_length=160)

    def describe(self) -> str:
        result = f"【{self.status}】{self.claim} · {self.basis}"
        return f"{result} → {self.impact}" if self.impact else result


class Report(BaseModel):
    """节点给总控的汇报。总控只读这个，不读节点全文。"""

    summary: str = ""
    decisions: list[str] = Field(default_factory=list)
    files: list[str] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)
    suggestions: list[str] = Field(default_factory=list)
    checks: list[OnErrorOmit[Check]] = Field(default_factory=list)

    @field_validator("checks", mode="before")
    @classmethod
    def bounded_checks(cls, value):
        # 兼容旧版及不完全遵循协议的 CLI，个别无效项不影响正文和其余交接。
        return value[:3] if isinstance(value, list) else []

    def brief(self) -> dict:
        """总控和间接下游使用同一份精简报告，包含核查依据。"""
        data = {"summary": self.summary[:600]}
        for name in ("decisions", "files", "risks", "suggestions"):
            values = [value[:200] for value in getattr(self, name)[:6]]
            if values:
                data[name] = values
        if self.checks:
            data["checks"] = [check.model_dump(exclude_defaults=True) for check in self.checks]
        return data


class ChatLine(BaseModel):
    """运行页底部的对话：用户插话、总控回复与系统提示。"""

    role: Literal["user", "controller", "system"]
    text: str = Field(min_length=1, max_length=8000)
    created: float = Field(default_factory=time.time)
    actions: list[str] = Field(default_factory=list, max_length=8)
    stopped: bool = False


class Step(BaseModel):
    title: str
    source: str
    state: Literal[
        "running", "completed", "failed", "cancelled", "waiting", "skipped", "closed"
    ] = "running"
    changes: list[Change] = Field(default_factory=list)
    question: str = ""
    log: list[str] = Field(default_factory=list)
    tokens: int = 0
    attempt: int = 1
    started: float = Field(default_factory=time.time)
    finished: float | None = None
    text: str = ""
    error: str = ""
    quota_exhausted: bool = False
    prompt: str = ""
    context: str = ""
    report: Report = Field(default_factory=Report)
    origin: Literal["plan", "controller"] = "plan"
    reason: str = ""
    activity: str = ""


class Run(BaseModel):
    _serial: int = PrivateAttr(default=-1)

    @property
    def saved_serial(self):
        return self._serial

    @property
    def list_status(self):
        if self.team:
            if self.team.busy:
                return "running"
            if any(
                w.phase in {"blocked", "paused", "changes", "proposed"} for w in self.team.work
            ):
                return "waiting"
            if self.team.head != self.team.base or any(
                w.phase == "delivered" for w in self.team.work
            ):
                return "completed"
        return self.status

    id: str = Field(default_factory=lambda: uuid.uuid4().hex)
    job: Job
    team: Team | None = None
    created: float = Field(default_factory=time.time)
    status: Status = "running"
    error: str = ""
    approved: float | None = None
    feedback: str = ""
    steps: dict[str, Step] = Field(default_factory=dict)
    notes: dict[str, str] = Field(default_factory=dict)
    previous: dict[str, list[Step]] = Field(default_factory=dict)
    applied: list[Change] = Field(default_factory=list)
    chat: list[ChatLine] = Field(default_factory=list, max_length=120)
    wakes: int = 0
    plan_version: int = 1
    supervisor_tokens: int = 0
    pending_user: int = 0
    spawned: list[str] = Field(default_factory=list)
    checkpoint: str = ""
    native_grant: str = ""
    supervisor_revisions: dict[str, int] = Field(default_factory=dict)
    plans: list[Blueprint] = Field(default_factory=list, max_length=12)

    def add_line(self, line: ChatLine):
        self.chat.append(line)
        del self.chat[:-120]

    @property
    def draft(self) -> bool:
        return self.status == "draft"

    @property
    def tokens(self) -> int:
        """包含历次重试的用量。服务没有返回的用量不估算。"""
        previous = sum(s.tokens for group in self.previous.values() for s in group)
        return self.supervisor_tokens + previous + sum(s.tokens for s in self.steps.values())

    @property
    def revision(self) -> str:
        """确认指向实际展示的方案与实验版本，包括重试后重新生成的定义。"""
        parts = [self.id, self.feedback]
        for name in ("plan", "spec"):
            if name in self.steps:
                parts.append(self.steps[name].text)
        return hashlib.sha256("\0".join(parts).encode()).hexdigest()

    def interrupt(self, reason: str):
        self.native_grant = ""
        # 中止或重启时，尚未送达的追问不能在下一次重试时悄悄发出。
        for line in reversed(self.chat):
            if not self.pending_user:
                break
            if line.role == "user" and not line.stopped:
                line.stopped = True
                self.pending_user -= 1
        self.pending_user = 0
        self.status, self.error = "cancelled", reason
        for step in self.steps.values():
            if step.state in {"running", "waiting"}:
                step.state, step.finished = "cancelled", time.time()


class Store:
    def __init__(self, file: Path):
        file.parent.mkdir(parents=True, exist_ok=True)
        self.file = file
        with self.connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS runs (
                id TEXT PRIMARY KEY, created REAL, title TEXT, template TEXT,
                status TEXT, snapshot TEXT NOT NULL, project TEXT DEFAULT ''
            )""")
            columns = {row["name"] for row in db.execute("PRAGMA table_info(runs)")}
            if "project" not in columns:
                db.execute("ALTER TABLE runs ADD COLUMN project TEXT DEFAULT ''")
            # 界面轮询只看序列号，避免反复读取大快照。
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
            # 兼容 0.10 使用草稿模板持久化的自由协作。仅迁移一次，列表无需解析快照。
            if not db.execute(
                "SELECT 1 FROM sqlite_master WHERE name='runs_by_template'"
            ).fetchone():
                db.execute(
                    "UPDATE runs SET template='team' WHERE template='draft' AND json_type(snapshot,'$.team')='object'"
                )
                db.execute("CREATE INDEX runs_by_template ON runs(template)")
            # 只恢复界面。绝不在重启时自动重复调用计费模型。
            for row in db.execute(
                "SELECT snapshot FROM runs WHERE status='running'"
            ).fetchall():
                run = Run.model_validate_json(row[0])
                if run.team:
                    run.team.interrupt()
                else:
                    run.interrupt("服务中断，已保留完成的步骤。核对后可继续。")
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
    def _write(db, run: Run):
        db.execute(
            "INSERT OR REPLACE INTO runs VALUES (?,?,?,?,?,?,?)",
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
        run._serial = db.execute(
            "INSERT INTO updates(id, serial) VALUES (?, 1) "
            "ON CONFLICT(id) DO UPDATE SET serial = serial + 1 RETURNING serial",
            (run.id,),
        ).fetchone()[0]

    def save(self, run: Run):
        with self.connect() as db:
            self._write(db, run)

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
        """独立保存列表信息，运行快照和用户整理操作不会相互覆盖。"""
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
        """回收站里的会话，仍保留运行快照，可恢复或彻底删除。"""
        return self._history_where(1)

    def delete(self, run_id: str):
        with self.connect() as db:
            db.execute("DELETE FROM runs WHERE id=?", (run_id,))
            db.execute("DELETE FROM updates WHERE id=?", (run_id,))
            db.execute("DELETE FROM session_meta WHERE id=?", (run_id,))
