"""Shared provider types, configuration loading, and CLI discovery."""

import shutil
import tomllib
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .. import ROOT
from ..errors import Fault, RelayError


class QuotaExceeded(RelayError):
    """The provider explicitly reported an exhausted quota.

    Transient connection errors and ordinary rate limits follow the usual retry policy.
    """

    def __init__(self, kind: str):
        super().__init__(Fault.QUOTA, kind)


class Target(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    provider: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,48}$")
    model: str = Field(default="", pattern=r"^[\w][\w.:/+@-]{0,127}$|^$")
    instruction: str = Field(default="", max_length=2000)
    reasoning: Literal["", "low", "medium", "high"] = ""

    def prompt_for(self, system: str) -> str:
        if self.instruction:
            return f"Role preference: {self.instruction}\n\n{system}"
        return system


class Backend(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    label: str
    kind: Literal["codex", "claude", "gemini", "agy", "opencode"]
    model: str = Field(default="", pattern=r"^[\w][\w.:/+@-]{0,127}$|^$")


def load_backends(root: Path = ROOT) -> dict[str, Backend]:
    """Load only CLI backends.

    Leave legacy API settings in place to avoid silently rerouting old sessions.
    """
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
    """Bypass npm wrappers on Windows so the shell does not parse arguments twice."""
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
        return f"Could not find the {backend.label} executable"
    return ""


MAX_RESPONSE = 120_000


def nonempty(text: object) -> str:
    if not isinstance(text, str) or not text.strip():
        raise RelayError(Fault.EMPTY_RESPONSE)
    if len(text) > MAX_RESPONSE:
        raise RelayError(Fault.LONG_RESPONSE)
    return text.strip()
