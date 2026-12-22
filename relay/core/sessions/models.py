"""一次运行是一份完整快照。单进程内每次运行只由一个调度协程管理。"""

import hashlib
import time
import uuid
from typing import Literal, Protocol, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    OnErrorOmit,
    PrivateAttr,
    field_validator,
    model_validator,
)

from ...providers import Target
from ..blueprint import Blueprint
from ..team.models import Team
from ..workspace import Change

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


class RunStore(Protocol):
    """会话和调度器需要的快照操作。列表、回收站管理和建库由桌面端负责。"""

    def get(self, run_id: str) -> Run | None: ...
    def save(self, run: Run) -> None: ...
    def serial(self, run_id: str) -> int: ...
    def trashed(self, run_id: str) -> bool: ...
