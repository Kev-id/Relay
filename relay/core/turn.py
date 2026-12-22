"""一次发送的不可变快照。队列里只保存相对路径，出队时重新验证文件。"""

from enum import StrEnum, auto
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ..errors import Fault
from ..providers import RelayError, Target
from .blueprint import Blueprint
from .sessions.models import Run
from .team.models import Approval, Brief, Hash, Roster
from .workspace import Workspace


class TurnStage(StrEnum):
    CONTEXT = auto()
    PLANNING = auto()
    VALIDATING = auto()
    WAITING = auto()
    POLISHING = auto()
    HANDOFF = auto()
    LEAD_REPLY = auto()
    BRIEF = auto()
    THINKING = auto()
    RECEIVING = auto()


def checked_files(project: str, files) -> list[str]:
    unique = list(dict.fromkeys(files))
    if len(unique) > 32:
        raise RelayError(Fault.TOO_MANY_FILES)
    if unique and not project:
        raise RelayError(Fault.BIND_WORKSPACE)
    if unique:
        root = Workspace(Path(project))
        for name in unique:
            if not root.path(name).is_file():
                raise RelayError(Fault.MISSING_FILE, name)
    return unique


class Selection(BaseModel):
    model_config = ConfigDict(frozen=True)

    target: Target | None = None
    project: str = ""
    files: tuple[str, ...] = Field(default=(), max_length=32)

    @classmethod
    def from_run(cls, run: Run):
        return cls(
            target=run.job.controller, project=run.job.project, files=tuple(run.job.files)
        )


class Turn(BaseModel):
    model_config = ConfigDict(frozen=True)

    kind: Literal["consult", "plan", "begin", "message", "template", "team"]
    text: str
    selection: Selection
    flow: Blueprint | None = None
    roster: Roster | None = None
    brief: Brief | None = None
    refine: int | None = None
    proposal: Approval | None = None
    verify_head: Hash | None = None

    @property
    def title(self) -> str:
        return {
            "consult": "对话",
            "team": "自由协作",
            "plan": "生成方案",
            "begin": "开始运行",
            "message": "补充要求",
            "template": "应用模板",
        }[self.kind]
