"""Build arguments, run local CLIs, and parse their output."""

import asyncio
import json
import os
import subprocess
import tempfile
from collections.abc import Callable
from contextlib import nullcontext
from pathlib import Path

from ..errors import Fault
from .base import RelayError, cli_command, nonempty
from .events import EventStream, check_quota


def parse_cli(kind: str, stdout: bytes, usage: Callable[[int], None] | None = None) -> str:
    if kind == "agy":
        return nonempty(stdout.decode("utf-8"))
    if kind == "gemini":
        data = json.loads(stdout)
        if data.get("error"):
            check_quota(kind, str(data["error"]))
            raise RelayError(Fault.GEMINI_FAILED)
        return nonempty(data.get("response"))
    stream = EventStream(kind, usage)
    for line in stdout.splitlines():
        if line.strip():
            stream.receive(json.loads(line))
    return stream.result()


def cli_flags(
    kind: str, model: str = "", reasoning: str = "", *, writable: bool = False
) -> list[str]:
    """Use the CLI's native permission modes independently of the working directory."""
    if kind == "codex":
        flags = [
            "exec",
            "--json",
            "--sandbox",
            "workspace-write" if writable else "read-only",
            "--ephemeral",
            "--skip-git-repo-check",
        ]
    elif kind == "claude":
        flags = [
            "-p",
            "--verbose",
            "--output-format",
            "stream-json",
            "--no-session-persistence",
            "--permission-mode",
            "acceptEdits" if writable else "plan",
        ]
    elif kind == "agy":
        flags = ["--mode", "accept-edits" if writable else "plan"]
    elif kind == "gemini":
        flags = ["--approval-mode", "auto_edit" if writable else "plan", "-o", "json"]
    elif kind == "opencode":
        flags = ["run", "--format", "json", "--agent", "build" if writable else "plan"]
    else:
        raise RelayError(Fault.UNSUPPORTED_CLI)
    if model:
        flags += ["--model", model]
    if reasoning:
        if kind == "codex":
            flags += ["-c", f'model_reasoning_effort="{reasoning}"']
        elif kind in {"claude", "agy"}:
            flags += ["--effort", reasoning]
        elif kind == "opencode":
            flags += ["--variant", reasoning]
    if kind == "codex":
        flags.append("-")
    return flags


async def _exchange(process, kind, payload, usage, log, preview):
    if kind in {"gemini", "agy"}:
        output, diagnostics = await process.communicate()
        if process.returncode:
            # Diagnostics may contain project data, so keep only the error category.
            for data in (diagnostics, output):
                if data:
                    check_quota(kind, data[-8192:].decode("utf-8", errors="replace"))
            raise RelayError(Fault.EXIT_CODE, kind, process.returncode)
        return parse_cli(kind, output, usage)

    stream = EventStream(kind, usage, log, preview)

    async def send():
        try:
            process.stdin.write(payload.encode())
            await process.stdin.drain()
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            process.stdin.close()

    writer = asyncio.create_task(send())
    try:
        async for line in process.stdout:
            if line.strip():
                stream.receive(json.loads(line))
        await writer
        await process.wait()
    finally:
        if not writer.done():
            writer.cancel()
            await asyncio.gather(writer, return_exceptions=True)
    if process.returncode and not stream.error:
        raise RelayError(Fault.EXIT_CODE, kind, process.returncode)
    return stream.result()


async def cli(
    kind: str,
    model: str,
    system: str,
    user: str,
    *,
    folder: Path | None = None,
    writable: bool = False,
    log=None,
    usage=None,
    reasoning: str = "",
    preview=None,
) -> str:
    command = cli_command(kind)
    if not command:
        raise RelayError(Fault.MISSING_CLI, kind)
    if writable and not folder:
        raise RelayError(Fault.BIND_PROJECT)
    payload = f"{system}\n\n{user}"
    flags = cli_flags(kind, model, reasoning, writable=writable)
    if kind in {"gemini", "agy"}:
        if (
            os.name == "nt"
            and len(subprocess.list2cmdline([*command, *flags, payload]).encode("utf-16-le"))
            > 64000
        ):
            raise RelayError(Fault.COMMAND_TOO_LONG)
        flags += ["-p" if kind == "gemini" else "--print", payload]
    with nullcontext(folder) if folder else tempfile.TemporaryDirectory(prefix="relay-") as cwd:
        process = await asyncio.create_subprocess_exec(
            *command,
            *flags,
            cwd=cwd,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            limit=4 * 1024 * 1024,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=(
                asyncio.subprocess.PIPE
                if kind in {"gemini", "agy"}
                else asyncio.subprocess.DEVNULL
            ),
            start_new_session=os.name != "nt",
        )
        try:
            return await _exchange(process, kind, payload, usage, log, preview)
        finally:
            if process.returncode is None:
                await stop_process(process)


async def stop_process(process: asyncio.subprocess.Process) -> None:
    """Stop the CLI and its child processes on cancellation."""
    import signal
    from contextlib import suppress

    with suppress(ProcessLookupError, OSError):
        if os.name == "nt":
            killer = await asyncio.create_subprocess_exec(
                "taskkill.exe",
                "/T",
                "/F",
                "/PID",
                str(process.pid),
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            await killer.wait()
        else:
            os.killpg(process.pid, signal.SIGKILL)
    if process.returncode is None:
        with suppress(ProcessLookupError):
            process.kill()
    await process.communicate()
