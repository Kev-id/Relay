"""节点与总控之间交换的结构化协议模型。"""

import json
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from ..sessions.models import MAX_NODES


def structured(text: str) -> dict:
    body = text.strip()
    if body.startswith("```") and body.endswith("```"):
        body = body.partition("\n")[2][:-3]
    try:
        obj = json.loads(body)
    except ValueError:
        return {}
    return obj if isinstance(obj, dict) else {}


class Spawn(BaseModel):
    model_config = ConfigDict(extra="ignore")
    type: Literal["spawn"]
    name: str = Field(min_length=1, max_length=64)
    instruction: str = Field(min_length=1, max_length=6000)
    provider: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,48}$")
    model: str = Field(default="", max_length=128)
    mode: Literal["read", "native"] = "read"
    needs: list[str] = Field(default_factory=list, max_length=MAX_NODES)
    reason: str = Field(default="", max_length=400)


class CloseNode(BaseModel):
    model_config = ConfigDict(extra="ignore")
    type: Literal["close"]
    node: str = Field(min_length=1, max_length=40)
    reason: str = Field(default="", max_length=400)


class ReviseNode(BaseModel):
    model_config = ConfigDict(extra="ignore")
    type: Literal["revise"]
    node: str = Field(min_length=1, max_length=40)
    feedback: str = Field(min_length=1, max_length=2000)


class ReplyNode(BaseModel):
    model_config = ConfigDict(extra="ignore")
    type: Literal["reply"]
    node: str = Field(min_length=1, max_length=40)
    answer: str = Field(min_length=1, max_length=4000)


class StopRun(BaseModel):
    model_config = ConfigDict(extra="ignore")
    type: Literal["stop"]
    reason: str = Field(default="", max_length=400)


ACTIONS = TypeAdapter(
    Annotated[
        Spawn | CloseNode | ReviseNode | ReplyNode | StopRun,
        Field(discriminator="type"),
    ]
)


def parse_supervisor(text: str) -> tuple[str, list[dict]]:
    """总控偶尔只说话或输出坏 JSON，尽量退回为可展示的消息。"""
    data = structured(text)
    if not data:
        start = text.find("{")
        if start >= 0:
            try:
                obj, _ = json.JSONDecoder().raw_decode(text[start:])
            except ValueError:
                obj = None
            if isinstance(obj, dict):
                data = obj
    if not data:
        return text.strip()[:4000], []
    message = str(data.get("message") or "").strip()[:4000]
    raw = data.get("actions")
    actions = (
        [item for item in raw if isinstance(item, dict)][:6] if isinstance(raw, list) else []
    )
    return message, actions
