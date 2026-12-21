"""模型适配器的基础类型、配置加载与 CLI 定位。"""

import shutil
import tomllib
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .. import ROOT


class RelayError(Exception):
    """可直接向用户展示的错误。避免把上游响应、请求头或环境变量写入日志。"""


class QuotaExceeded(RelayError):
    """明确的用量限制。短暂的连接错误、普通限速仍走原重试策略。"""

    def __init__(self, kind: str):
        super().__init__(f"{kind} 可用额度已耗尽，请等待额度恢复或换模型重试")


class Target(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    provider: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,48}$")
    model: str = Field(default="", pattern=r"^[\w][\w.:/+@-]{0,127}$|^$")
    instruction: str = Field(default="", max_length=2000)
    reasoning: Literal["", "low", "medium", "high"] = ""

    def prompt_for(self, system: str) -> str:
        if self.instruction:
            return f"角色偏好：{self.instruction}\n\n{system}"
        return system


class Backend(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    label: str
    kind: Literal["codex", "claude", "gemini", "agy", "opencode"]
    model: str = Field(default="", pattern=r"^[\w][\w.:/+@-]{0,127}$|^$")


def load_backends(root: Path = ROOT) -> dict[str, Backend]:
    """只导入 CLI。旧版 API 配置留在原文件，避免将旧会话静默转给另一个服务。"""
    default = Path(__file__).resolve().parents[2] / "models.toml"
    settings = {}
    for path in dict.fromkeys(
        (default, root / "models.toml", root / "models.local.toml", root / "agents.local.toml")
    ):
        if not path.exists():
            continue
        for name, values in tomllib.loads(path.read_text(encoding="utf-8-sig")).items():
            if values.get("kind") == "chat":
                settings.pop(name, None)
                continue
            Target(provider=name)
            cli = {
                k: v for k, v in values.items() if k not in ("base_url", "key_env", "stream")
            }
            settings[name] = Backend(**cli)
    return settings


def cli_command(kind: str) -> list[str]:
    """绕过 Windows npm 批处理包装，避免 shell 对参数进行二次解析。"""
    path = shutil.which(kind)
    if not path:
        return []
    binary = Path(path)
    if binary.suffix.lower() not in {".cmd", ".bat", ".ps1"}:
        return [path]
    modules = binary.parent / "node_modules"
    if kind == "opencode":
        native = modules / "opencode-ai/bin/opencode.exe"
        if native.is_file():
            return [str(native)]
    if kind == "claude":
        native = modules / "@anthropic-ai/claude-code/bin/claude.exe"
        if native.is_file():
            return [str(native)]
    entry = modules / {
        "opencode": "opencode-ai/bin/opencode",
        "codex": "@openai/codex/bin/codex.js",
        "claude": "@anthropic-ai/claude-code/cli.js",
        "gemini": "@google/gemini-cli/dist/index.js",
    }.get(kind, "")
    node = shutil.which("node")
    if node and entry.is_file():
        return [node, str(entry)]
    native = shutil.which(kind + ".exe")
    return [native] if native else []


def unavailable(backend: Backend) -> str:
    if not cli_command(backend.kind):
        return f"未找到 {backend.label} 可执行文件"
    return ""


MAX_RESPONSE = 120_000


def nonempty(text: object) -> str:
    if not isinstance(text, str) or not text.strip():
        raise RelayError("模型没有返回有效文本")
    if len(text) > MAX_RESPONSE:
        raise RelayError("单次返回超过 12 万字符，请缩小任务范围")
    return text.strip()
