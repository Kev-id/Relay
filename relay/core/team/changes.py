"""Qt-free inspection of Git workspace changes, agent worktrees, and file diffs."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path, PureWindowsPath
from typing import TYPE_CHECKING

from ..workspace import linked

if TYPE_CHECKING:
    from ..sessions.models import Run

MAX_DIFF_BYTES = 64 * 1024
_HASH_RE = re.compile(r"^[0-9a-fA-F]{4,64}$")
_GIT_TIMEOUT = 30


@dataclass(frozen=True)
class ChangedFile:
    """A working-tree change entry in a Git repository."""

    path: str
    status: str
    added: int = 0
    removed: int = 0


@dataclass(frozen=True)
class WorktreeEntry:
    """Snapshot of a delegated agent worktree/branch from a Team session."""

    number: int
    title: str
    phase: str
    commit: str | None
    files: list[str] = field(default_factory=list)
    stat: str = ""
    approved: bool = False
    base: str | None = None
    mode: str = "write"
    attempt: int = 0
    active: bool = False
    closed: bool = False


@dataclass(frozen=True)
class WorkspaceChanges:
    """Immutable snapshot of workspace Git state, agent worktrees, and direct files."""

    project: str
    git_available: bool
    is_git_repo: bool
    branch: str = ""
    head: str = ""
    working_files: list[ChangedFile] = field(default_factory=list)
    worktrees: list[WorktreeEntry] = field(default_factory=list)
    direct_files: list[str] = field(default_factory=list)


def find_git() -> str | None:
    """Locate the Git executable on PATH or standard Windows install paths."""
    found = shutil.which("git")
    if found:
        return found
    if os.name == "nt":
        candidates = [
            Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
            / "Git"
            / "cmd"
            / "git.exe",
            Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
            / "Git"
            / "bin"
            / "git.exe",
            Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
            / "Git"
            / "cmd"
            / "git.exe",
        ]
        local_app = os.environ.get("LocalAppData", "")
        if local_app:
            candidates.append(Path(local_app) / "Programs" / "Git" / "cmd" / "git.exe")
        for candidate in candidates:
            if candidate.is_file():
                return str(candidate)
    return None


def _git_env() -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(
        GIT_TERMINAL_PROMPT="0",
        GIT_OPTIONAL_LOCKS="0",
        GIT_LITERAL_PATHSPECS="1",
    )
    return env


def _run_git(
    git_exe: str,
    root: Path,
    *args: str,
    trim: bool = True,
    timeout: int = _GIT_TIMEOUT,
) -> tuple[int, str, str]:
    cmd = [
        git_exe,
        "-c",
        "core.hooksPath=NUL" if os.name == "nt" else "core.hooksPath=/dev/null",
        "-c",
        "core.quotepath=false",
        *args,
    ]
    try:
        result = subprocess.run(
            cmd,
            cwd=root,
            env=_git_env(),
            capture_output=True,
            stdin=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return -1, "", str(exc)
    stdout = result.stdout.decode("utf-8", "replace")
    stderr = result.stderr.decode("utf-8", "replace")
    if trim:
        stdout = stdout.rstrip("\r\n")
        stderr = stderr.rstrip("\r\n")
    return result.returncode, stdout, stderr


def _validate_rel_path(root: Path, file_path: str) -> tuple[str, Path]:
    """Validate that file_path is a safe relative path strictly inside root."""
    if not file_path or "\x00" in file_path:
        raise ValueError("Invalid file path")
    normalized = file_path.replace("\\", "/")
    if normalized.startswith("/") or PureWindowsPath(file_path).is_absolute():
        raise ValueError("Path must be relative to the workspace")
    parts = normalized.split("/")
    if any(part in {"", ".", ".."} or ":" in part for part in parts):
        raise ValueError(f"Unsafe relative path: {file_path}")
    resolved_root = root.resolve()
    candidate = resolved_root.joinpath(*parts)
    # Check existing path segments for symlinks/reparse points escaping root.
    current = resolved_root
    for part in parts:
        current = current / part
        if current.exists() and linked(current):
            if not current.resolve().is_relative_to(resolved_root):
                raise ValueError(f"Path escapes workspace: {file_path}")
    resolved = candidate.resolve()
    if not resolved.is_relative_to(resolved_root) or resolved == resolved_root:
        raise ValueError(f"Path escapes workspace: {file_path}")
    return "/".join(parts), resolved


def _collect_direct_files(run: Run | None) -> list[str]:
    if run is None:
        return []
    seen: dict[str, None] = {}
    for change in run.applied:
        if change.path:
            seen[change.path] = None
    if run.team:
        for item in run.team.work:
            for path in item.files:
                if path:
                    seen[path] = None
    return list(seen)


def _commit_files(git_exe: str, root: Path, base: str | None, commit: str) -> list[str]:
    if not _HASH_RE.fullmatch(commit):
        return []
    if base and _HASH_RE.fullmatch(base):
        rc, out, _ = _run_git(
            git_exe, root, "diff", "--no-renames", "--name-only", base, commit, "--"
        )
    else:
        rc, out, _ = _run_git(
            git_exe,
            root,
            "diff-tree",
            "--no-commit-id",
            "--name-only",
            "-r",
            "--root",
            commit,
            "--",
        )
    if rc != 0 or not out:
        return []
    return [line.strip() for line in out.splitlines() if line.strip()]


def _collect_worktrees(
    run: Run | None,
    *,
    git_exe: str | None = None,
    root: Path | None = None,
    is_git_repo: bool = False,
) -> list[WorktreeEntry]:
    if run is None or run.team is None:
        return []
    entries: list[WorktreeEntry] = []
    for item in run.team.work:
        files: list[str] = []
        if is_git_repo and git_exe and root and item.commit:
            files = _commit_files(git_exe, root, item.base, item.commit)
        if not files:
            files = list(item.files)
        entries.append(
            WorktreeEntry(
                number=item.number,
                title=item.spec.title,
                phase=item.phase,
                commit=item.commit,
                files=files,
                stat=item.stat,
                approved=item.approved,
                base=item.base,
                mode=item.spec.mode,
                attempt=item.attempt,
                active=item.active,
                closed=item.closed,
            )
        )
    return entries


def _status_code(xy: str) -> str:
    if xy == "??":
        return "?"
    if "U" in xy or xy in {"DD", "AA"}:
        return "U"
    if "R" in xy:
        return "R"
    if "C" in xy:
        return "C"
    if "D" in xy:
        return "D"
    if "A" in xy:
        return "A"
    return "M"


def _parse_numstat(output: str) -> dict[str, tuple[int, int]]:
    stats: dict[str, tuple[int, int]] = {}
    for line in output.splitlines():
        parts = line.split("\t", 2)
        if len(parts) != 3:
            continue
        added_s, removed_s, path = parts
        added = int(added_s) if added_s.isdigit() else 0
        removed = int(removed_s) if removed_s.isdigit() else 0
        prev_a, prev_r = stats.get(path, (0, 0))
        stats[path] = (prev_a + added, prev_r + removed)
    return stats


def _untracked_line_count(root: Path, rel_path: str) -> int:
    try:
        _, target = _validate_rel_path(root, rel_path)
        if not target.is_file() or target.stat().st_size > MAX_DIFF_BYTES:
            return 0
        raw = target.read_bytes()
        if b"\x00" in raw:
            return 0
        return len(raw.decode("utf-8", "replace").splitlines())
    except (OSError, ValueError):
        return 0


def _parse_porcelain_z(
    output: str, root: Path, numstat: dict[str, tuple[int, int]]
) -> list[ChangedFile]:
    if not output:
        return []
    tokens = output.split("\x00")
    changes: list[ChangedFile] = []
    idx = 0
    while idx < len(tokens):
        entry = tokens[idx]
        idx += 1
        if len(entry) < 4 or entry[2] != " ":
            continue
        xy = entry[:2]
        path = entry[3:]
        # Renamed/copied records emit an extra NUL-terminated source path.
        if "R" in xy or "C" in xy:
            idx += 1
        status = _status_code(xy)
        added, removed = numstat.get(path, (0, 0))
        if status == "?" and added == 0 and removed == 0:
            added = _untracked_line_count(root, path)
        changes.append(ChangedFile(path=path, status=status, added=added, removed=removed))
    return changes


def inspect_changes(project: str | None, run: Run | None) -> WorkspaceChanges:
    """Inspect Git working-tree changes, agent worktrees, and direct file outputs."""
    direct_files = _collect_direct_files(run)
    git_exe = find_git()
    if not project or not Path(project).is_dir():
        return WorkspaceChanges(
            project=project or "",
            git_available=bool(git_exe),
            is_git_repo=False,
            worktrees=_collect_worktrees(run),
            direct_files=direct_files,
        )
    root = Path(project).resolve()
    if not git_exe:
        return WorkspaceChanges(
            project=str(root),
            git_available=False,
            is_git_repo=False,
            worktrees=_collect_worktrees(run),
            direct_files=direct_files,
        )

    rc, inside, _ = _run_git(git_exe, root, "rev-parse", "--is-inside-work-tree")
    if rc != 0 or inside.strip().lower() != "true":
        return WorkspaceChanges(
            project=str(root),
            git_available=True,
            is_git_repo=False,
            worktrees=_collect_worktrees(run),
            direct_files=direct_files,
        )

    rc_branch, branch, _ = _run_git(git_exe, root, "rev-parse", "--abbrev-ref", "HEAD")
    if rc_branch != 0:
        _, branch, _ = _run_git(git_exe, root, "symbolic-ref", "--short", "HEAD")
    rc_head, head, _ = _run_git(git_exe, root, "rev-parse", "--short", "HEAD")
    if rc_head != 0:
        head = ""

    if head:
        _, num_out, _ = _run_git(git_exe, root, "diff", "--numstat", "HEAD", "--")
        numstat = _parse_numstat(num_out)
    else:
        _, staged_out, _ = _run_git(git_exe, root, "diff", "--numstat", "--cached", "--")
        _, unstaged_out, _ = _run_git(git_exe, root, "diff", "--numstat", "--")
        numstat = _parse_numstat(staged_out + "\n" + unstaged_out)

    rc_status, status_out, _ = _run_git(
        git_exe, root, "status", "--porcelain=v1", "-uall", "-z", trim=False
    )
    working_files = _parse_porcelain_z(status_out, root, numstat) if rc_status == 0 else []
    worktrees = _collect_worktrees(run, git_exe=git_exe, root=root, is_git_repo=True)
    return WorkspaceChanges(
        project=str(root),
        git_available=True,
        is_git_repo=True,
        branch=branch.strip(),
        head=head.strip(),
        working_files=working_files,
        worktrees=worktrees,
        direct_files=direct_files,
    )


def _cap_text(text: str, max_bytes: int) -> str:
    encoded = text.encode("utf-8")
    if len(encoded) <= max_bytes:
        return text
    truncated = encoded[:max_bytes].decode("utf-8", "ignore")
    kib = max(1, max_bytes // 1024)
    return truncated + f"\n... (diff truncated at {kib} KiB)"


def _preview_new_file(rel_path: str, target: Path, max_bytes: int) -> str:
    if not target.is_file():
        return ""
    size = target.stat().st_size
    with target.open("rb") as handle:
        raw = handle.read(max_bytes + 1)
    truncated = len(raw) > max_bytes
    chunk = raw[:max_bytes]
    if b"\x00" in chunk:
        return f"Binary file ({size:,} bytes): {rel_path}"
    text = chunk.decode("utf-8", "replace")
    lines = text.splitlines()
    header = [
        f"diff --git a/{rel_path} b/{rel_path}",
        "new file",
        "--- /dev/null",
        f"+++ b/{rel_path}",
        f"@@ -0,0 +1,{len(lines)} @@",
    ]
    body = [f"+{line}" for line in lines]
    result = "\n".join(header + body)
    if truncated:
        kib = max(1, max_bytes // 1024)
        result += f"\n... (preview truncated at {kib} KiB)"
    return result


def read_diff(
    project: str,
    *,
    file_path: str = "",
    commit: str | None = None,
    base: str | None = None,
    max_bytes: int = MAX_DIFF_BYTES,
) -> str:
    """Read a unified diff for a working-tree file or a worktree commit safely."""
    if not project or not Path(project).is_dir():
        raise ValueError("Workspace directory does not exist")
    root = Path(project).resolve()

    rel_path = ""
    target_path: Path | None = None
    if file_path:
        rel_path, target_path = _validate_rel_path(root, file_path)

    if commit is not None and not _HASH_RE.fullmatch(commit):
        raise ValueError("Invalid commit hash")
    if base is not None and not _HASH_RE.fullmatch(base):
        raise ValueError("Invalid base commit hash")

    git_exe = find_git()
    if commit is not None:
        if not git_exe:
            return ""
        tail = ["--", rel_path] if rel_path else ["--"]
        if base:
            rc, out, _ = _run_git(
                git_exe,
                root,
                "diff",
                "--no-ext-diff",
                "--no-textconv",
                "--no-color",
                base,
                commit,
                *tail,
                trim=False,
            )
        else:
            rc, out, _ = _run_git(
                git_exe,
                root,
                "diff-tree",
                "-p",
                "--no-commit-id",
                "--no-ext-diff",
                "--no-textconv",
                "--no-color",
                "--root",
                commit,
                *tail,
                trim=False,
            )
        return _cap_text(out, max_bytes) if rc == 0 else ""

    # Working tree diff or plain-folder direct file preview.
    if git_exe:
        rc_repo, inside, _ = _run_git(git_exe, root, "rev-parse", "--is-inside-work-tree")
        if rc_repo == 0 and inside.strip().lower() == "true":
            rc_head, _, _ = _run_git(git_exe, root, "rev-parse", "--verify", "HEAD")
            tail = ["--", rel_path] if rel_path else ["--"]
            if rc_head == 0:
                rc_diff, out, _ = _run_git(
                    git_exe,
                    root,
                    "diff",
                    "--no-ext-diff",
                    "--no-textconv",
                    "--no-color",
                    "HEAD",
                    *tail,
                    trim=False,
                )
            else:
                rc_s, out_s, _ = _run_git(
                    git_exe,
                    root,
                    "diff",
                    "--cached",
                    "--no-ext-diff",
                    "--no-textconv",
                    "--no-color",
                    *tail,
                    trim=False,
                )
                rc_u, out_u, _ = _run_git(
                    git_exe,
                    root,
                    "diff",
                    "--no-ext-diff",
                    "--no-textconv",
                    "--no-color",
                    *tail,
                    trim=False,
                )
                rc_diff = 0 if (rc_s == 0 or rc_u == 0) else 1
                out = out_s + out_u
            if rc_diff == 0 and out.strip():
                return _cap_text(out, max_bytes)
            if rel_path and target_path is not None:
                rc_untracked, untracked, _ = _run_git(
                    git_exe,
                    root,
                    "ls-files",
                    "--others",
                    "--exclude-standard",
                    "--",
                    rel_path,
                )
                if rc_untracked == 0 and untracked.strip():
                    return _preview_new_file(rel_path, target_path, max_bytes)
            return ""

    # Plain folder fallback: preview direct file if present.
    if rel_path and target_path is not None and target_path.is_file():
        return _preview_new_file(rel_path, target_path, max_bytes)
    return ""
