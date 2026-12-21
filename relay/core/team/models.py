"""跨轮保存的分工、证据和精确版本。CLI 输出不能直接指定命令、路径根或服务。"""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from ...providers import Target
from ..workspace import allowed

Hash = Annotated[str, Field(pattern=r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")]
Phase = Literal[
    "proposed",
    "working",
    "reviewing",
    "merging",
    "paused",
    "blocked",
    "changes",
    "done",
    "shelved",
    "delivered",
]
ACTIVE = {"working", "reviewing", "merging"}
PHASES = {
    "proposed": "待授权",
    "working": "开发中",
    "reviewing": "独立评审中",
    "merging": "集成中",
    "paused": "已暂停",
    "blocked": "需处理",
    "changes": "需返工",
    "done": "已集成",
    "shelved": "已搁置",
    "delivered": "已交付",
}


class Roster(BaseModel):
    """仅读取 0.10 遗留的排队请求。"""

    members: list[Target] = Field(min_length=1, max_length=3)
    reviewer: Target


class Brief(BaseModel):
    """用户在任务指派入口选定的 CLI。追问期间保留原始意图。"""

    provider: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,48}$")
    text: str = Field(min_length=1, max_length=8000)


class Assignment(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    member: int | None = Field(default=None, ge=1, strict=True)
    mode: Literal["read", "write"] = "write"
    title: str = Field(min_length=1, max_length=72)
    goal: str = Field(min_length=1, max_length=8000)
    paths: list[str] = Field(default_factory=list, max_length=24)
    acceptance: str = Field(min_length=1, max_length=800)

    @field_validator("paths")
    @classmethod
    def check_paths(cls, paths):
        for name in paths:
            if len(name) > 240 or not all(allowed(part) for part in name.split("/")):
                raise ValueError("请指定具体的项目相对文件或目录")
        return list(dict.fromkeys(paths))


def overlaps(a: list[str], b: list[str]) -> bool:
    return any(
        (x.casefold() + "/").startswith(y.casefold() + "/")
        or (y.casefold() + "/").startswith(x.casefold() + "/")
        for x in a
        for y in b
    )


class Proposal(Assignment):
    provider: str = ""
    model: str = ""
    reasoning: Literal["", "low", "medium", "high"] = ""
    reviewer: str = ""


class Approval(BaseModel):
    """确认卡中实际展示的选项。与总控的建议分开校验。"""

    spec: Assignment
    author: Target
    reviewer: Target


class Dispatch(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    message: str = Field(min_length=1, max_length=6000)
    tasks: list[Proposal] = Field(default_factory=list)
    pause: list[int] = Field(default_factory=list)


class Verdict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    decision: Literal["approve", "changes"]
    commit: Hash
    evidence: str = Field(min_length=1, max_length=3000)


class Work(BaseModel):
    number: int = Field(ge=1)
    spec: Assignment
    author: Target
    reviewer: Target
    base: Hash | None = None
    phase: Phase = "proposed"
    attempt: int = 0
    commit: Hash | None = None
    integrated: Hash | None = None
    report: str = ""
    stat: str = ""
    reviews: list[Verdict] = Field(default_factory=list)
    handoffs: list[str] = Field(default_factory=list)
    error: str = ""
    activity: str = ""
    files: list[str] = Field(default_factory=list)

    @property
    def status_label(self):
        if self.spec.mode == "read" and self.phase == "working":
            return "分析中"
        return PHASES[self.phase]

    @property
    def agent(self):
        return self.reviewer if self.phase == "reviewing" else self.author

    @property
    def active(self):
        return self.phase in ACTIVE

    @property
    def closed(self):
        return self.phase in {"done", "delivered"}

    @property
    def approved(self):
        return bool(
            self.reviews
            and self.reviews[-1].decision == "approve"
            and self.reviews[-1].commit == self.commit
        )


class Team(BaseModel):
    brief: Brief | None = None
    base: Hash | None = None
    head: Hash | None = None
    work: list[Work] = Field(default_factory=list)
    revision: int = 0

    @property
    def busy(self):
        return any(item.active for item in self.work)

    def interrupt(self):
        for item in self.work:
            if item.active:
                item.phase = "paused"
                item.activity = ""
                item.error = "服务已中断，工作树已保留。请核对后继续。"
        self.revision += 1
