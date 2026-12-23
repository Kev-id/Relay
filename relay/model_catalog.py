"""各选模入口共享的目录。只缓存模型编号，不记录密钥、提示词或完整 CLI 输出。"""

import asyncio
import json
import os
import re
import subprocess
import tempfile
from functools import lru_cache
from pathlib import Path

from . import config
from .errors import QT_TRANSLATE_NOOP, Fault
from .providers import Backend, RelayError, Target, cli_command, stop_process

REFRESHABLE = {"codex", "agy", "opencode"}
# 仅在没有成功读取对应服务的列表时提供示例，绝不自动切换到其中的模型。
SUGGESTIONS = {
    "claude": ("opus", "sonnet", "haiku", "fable"),
    "gemini": ("auto", "pro", "flash"),
    "agy": ("gemini-3.8-flash-high", "gemini-3.8-flash-medium", "gemini-3.8-flash-low"),
    "opencode": ("deepseek/deepseek-flash", "deepseek/deepseek-v4-pro"),
}


def valid_ids(values):
    ids = {}
    for value in values:
        if isinstance(value, str) and value.strip():
            try:
                model = Target(provider="list", model=value).model
            except ValueError:
                continue
            ids[model] = None
            if len(ids) >= 2000:
                break
    return list(ids)


@lru_cache(maxsize=4)
def _codex_cached(path: Path, stamp: int) -> tuple[str, ...]:
    with path.open("rb") as handle:
        data = json.loads(handle.read(8 * 1024 * 1024))
    entries = data.get("models", []) if isinstance(data, dict) else []
    if not isinstance(entries, list):
        return ()
    return tuple(
        valid_ids(
            item.get("slug")
            for item in entries
            if isinstance(item, dict) and item.get("visibility", "list") == "list"
        )
    )


def codex_models() -> list[str]:
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    path = home / "models_cache.json"
    try:
        ids = list(_codex_cached(path, path.stat().st_mtime_ns))
    except (OSError, ValueError, RecursionError):
        return []
    return ids


def catalogue(backend: Backend | None) -> tuple[list[str], str]:
    if not backend:
        return [], ""
    if backend.kind == "codex":
        ids = codex_models()
        source = QT_TRANSLATE_NOOP("ModelCatalog", "Codex local list")
        if not ids:
            ids = config.cached_models("codex")
            source = (
                QT_TRANSLATE_NOOP("ModelCatalog", "Last available Codex list")
                if ids
                else QT_TRANSLATE_NOOP(
                    "ModelCatalog",
                    "No model list found. Sign in to Codex and view models first.",
                )
            )
    else:
        ids = config.cached_models(backend.kind)
        if ids:
            source = QT_TRANSLATE_NOOP("ModelCatalog", "Last fetched list")
        else:
            kind = backend.kind
            ids = SUGGESTIONS.get(kind, ())
            source = (
                QT_TRANSLATE_NOOP(
                    "ModelCatalog",
                    "Preset suggestions; actual access depends on the service",
                )
                if ids
                else QT_TRANSLATE_NOOP("ModelCatalog", "Fetch to load the service model list")
            )
    return valid_ids([backend.model, *ids]), source


def parse_agy(text):
    clean = re.sub(r"\x1b\[[0-9;]*[mK]", "", text)
    # 输出中可能含说明、列标题或日志。只取模型标识符，不保存整行。
    return valid_ids(
        re.findall(
            r"(?<![\w.-])(?:gemini|claude|gpt|orchestrator|kimi|deepseek|qwen|glm|grok)-[a-zA-Z0-9_.-]+",
            clean,
            re.IGNORECASE,
        )
    )


async def _cli_models(kind):
    command = cli_command(kind)
    if not command:
        raise RelayError(Fault.CLI_NOT_INSTALLED, kind)
    with tempfile.TemporaryDirectory(prefix="relay-catalog-") as folder:
        process = await asyncio.create_subprocess_exec(
            *command,
            "models",
            cwd=folder,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            start_new_session=os.name != "nt",
        )
        try:
            async with asyncio.timeout(25):
                output, errors = await process.communicate()
        except TimeoutError as exc:
            raise RelayError(Fault.CATALOG_TIMEOUT, kind) from exc
        finally:
            if process.returncode is None:
                await stop_process(process)
    if process.returncode:
        raise RelayError(Fault.CATALOG_FAILED, kind)
    if kind == "opencode":
        return parse_opencode(output.decode("utf-8", errors="replace"))
    return parse_agy(output.decode("utf-8", errors="replace")) or parse_agy(
        errors.decode("utf-8", errors="replace")
    )


def parse_opencode(text: str) -> list[str]:
    clean = re.sub(r"\x1b\[[0-9;]*[mK]", "", text)
    return valid_ids(line.strip() for line in clean.splitlines() if "/" in line)


async def refresh_models(backend: Backend):
    if backend.kind == "codex":
        names = await asyncio.to_thread(codex_models)
        if not names:
            raise RelayError(Fault.CODEX_CATALOG_EMPTY)
    elif backend.kind in {"agy", "opencode"}:
        names = await _cli_models(backend.kind)
    else:
        raise RelayError(Fault.CATALOG_UNSUPPORTED)
    if not names:
        raise RelayError(Fault.CATALOG_EMPTY)
    try:
        config.cache_models(backend.kind, names)
    except OSError:
        pass
    return names
