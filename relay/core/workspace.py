"""项目读写边界、文件差异与原生执行前的项目快照。"""

import difflib
import os
import shutil
import stat
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path, PureWindowsPath

from pydantic import BaseModel, ConfigDict

from ..providers import RelayError

EXCLUDED = {
    ".git",
    ".hg",
    ".svn",
    ".relay",
    ".reference",
    ".venv",
    "venv",
    ".uv-cache",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    ".mypy_cache",
    ".ssh",
    ".aws",
    ".gnupg",
    ".npmrc",
    ".pypirc",
    ".netrc",
    ".codex",
    ".claude",
    ".gemini",
    "models.local.toml",
    "agents.local.toml",
    "id_rsa",
    "id_ed25519",
    "credentials.json",
}
LIMIT = 8 * 1024 * 1024
SNAPSHOT_BUDGET = 96 * 1024 * 1024
CHANGE_LIMIT = 100
CHANGE_BYTES = 16 * 1024 * 1024


@dataclass
class Snapshot:
    """项目在某一刻的内存副本。skipped 中的文件不参与撤销。"""

    files: dict[str, bytes] = field(default_factory=dict)
    skipped: set[str] = field(default_factory=set)


def allowed(name: str) -> bool:
    key = name.casefold()
    return bool(
        name
        and not name.endswith((" ", "."))
        and key not in EXCLUDED
        and not key.startswith((".env", "~$"))
        and not key.endswith((".key", ".pem", ".pfx", ".p12", ".pyc"))
        and not any(c in '<>:"\\|?*/' or ord(c) < 32 for c in name)
        and not PureWindowsPath(name).is_reserved()
    )


def linked(path: Path) -> bool:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def encode_text(text: str, original: bytes | None) -> bytes:
    """编辑时保留已有文件的 BOM 和换行风格。"""
    source = original or b""
    text = text.replace("\r\n", "\n")
    if b"\r\n" in source:
        text = text.replace("\n", "\r\n")
    return text.encode("utf-8-sig" if source.startswith(b"\xef\xbb\xbf") else "utf-8")


class Change(BaseModel):
    model_config = ConfigDict(ser_json_bytes="base64", val_json_bytes="base64")
    path: str
    before: bytes | None
    after: bytes | None

    @property
    def operation(self) -> str:
        if self.before is None:
            return "新增"
        return "删除" if self.after is None else "修改"

    def diff(self) -> str:
        left, right = self.before or b"", self.after or b""
        try:
            if b"\0" not in left + right:
                return (
                    "".join(
                        difflib.unified_diff(
                            left.decode().splitlines(True),
                            right.decode().splitlines(True),
                            fromfile="a/" + self.path,
                            tofile="b/" + self.path,
                        )
                    )
                    or "空文件"
                )
        except UnicodeError:
            pass
        return f"二进制文件   {len(left):,} → {len(right):,} 字节"

    def reversed(self):
        return Change(path=self.path, before=self.after, after=self.before)


class Workspace:
    def __init__(self, root: Path):
        self.root = root.resolve(strict=True)
        if not self.root.is_dir() or self.root == self.root.parent:
            raise RelayError("请选择具体项目文件夹")

    def path(self, name: str) -> Path:
        parts = name.split("/")
        if not all(allowed(part) for part in parts):
            raise RelayError(f"不允许的项目路径 · {name}")
        current = self.root
        for part in parts:
            current /= part
            if linked(current):
                raise RelayError(f"不处理符号链接和目录联接 · {name}")
        resolved = current.resolve()
        if not resolved.is_relative_to(self.root) or resolved != current:
            raise RelayError("项目路径越界或使用了路径别名")
        if current.exists() and (not current.is_file() or current.stat().st_nlink > 1):
            raise RelayError(f"仅处理独立普通文件 · {name}")
        return current

    def files(self) -> list[str]:
        result = []
        for folder, dirs, files in os.walk(self.root):
            base = Path(folder)
            dirs[:] = sorted(d for d in dirs if allowed(d) and not linked(base / d))
            for file in sorted(files):
                path = base / file
                if (
                    allowed(file)
                    and not linked(path)
                    and path.is_file()
                    and path.stat().st_nlink == 1
                ):
                    result.append(path.relative_to(self.root).as_posix())
                if len(result) > 6000:
                    raise RelayError("项目超过 6000 个文件，请选择更具体的子目录")
        return result

    def read(self, name: str) -> bytes | None:
        path = self.path(name)
        if not path.exists():
            return None
        if path.stat().st_size > LIMIT:
            raise RelayError(f"单文件上限 8 MB · {name}")
        return path.read_bytes()

    def _replace(self, change: Change):
        path = self.path(change.path)
        if self.read(change.path) != change.before:
            raise RelayError(f"{change.path} 已被其他程序修改，请先核对磁盘版本")
        if change.after is None:
            path.unlink()
            return
        if len(change.after) > LIMIT:
            raise RelayError("写入文件超过 8 MB")
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temp:
            tmp = Path(temp.name)
            temp.write(change.after)
        try:
            if path.exists():
                shutil.copymode(path, tmp)
            if self.read(change.path) != change.before:
                raise RelayError(f"保存时检测到外部修改 · {change.path}")
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)

    def apply(self, changes: list[Change]):
        if len({c.path.casefold() for c in changes}) != len(changes):
            raise RelayError("不能重复写入同一路径")
        for change in changes:
            if self.read(change.path) != change.before:
                raise RelayError(f"磁盘版本已变化，未覆盖 · {change.path}")
        done = []
        try:
            for change in changes:
                self._replace(change)
                done.append(change)
        except Exception:
            for change in reversed(done):
                self._replace(change.reversed())
            raise

    def capture(self, budget: int = SNAPSHOT_BUDGET) -> Snapshot:
        """在字节预算内读取项目，供原生执行前后对比。

        敏感路径、符号链接、超过单文件上限或超出预算的文件只记录文件名，
        不进入快照，也不会在撤销时被误删。
        """
        result, skipped, total = {}, set(), 0
        for name in self.files():
            try:
                data = self.read(name)
            except RelayError:
                skipped.add(name)
                continue
            if data is None or len(data) > budget - total:
                skipped.add(name)
                continue
            result[name] = data
            total += len(data)
        return Snapshot(files=result, skipped=skipped)


def compare(
    before: dict[str, bytes],
    after: dict[str, bytes],
    ignored: set[str] | frozenset[str] = frozenset(),
    strict: bool = True,
) -> list[Change]:
    """对比两份快照。ignored 里的路径缺少可信内容，一律跳过。"""
    changes = [
        Change(path=key, before=before.get(key), after=after.get(key))
        for key in sorted((before.keys() | after.keys()) - set(ignored))
        if before.get(key) != after.get(key)
    ]
    if strict and (
        len(changes) > CHANGE_LIMIT
        or sum(len(c.before or b"") + len(c.after or b"") for c in changes) > CHANGE_BYTES
    ):
        raise RelayError("节点改动超过 100 个文件或 16 MB，请拆分任务")
    return changes


def git_output(root: Path, *args: str) -> tuple[bool, str]:
    binary = shutil.which("git")
    if not binary:
        return False, ""
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    try:
        proc = subprocess.run(
            [binary, "-c", "core.hooksPath=" + os.devnull, "-c", "core.fsmonitor=false", *args],
            cwd=root,
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            timeout=60,
        )
        return proc.returncode == 0, proc.stdout.decode("utf-8", "replace").strip()
    except (OSError, subprocess.TimeoutExpired):
        return False, ""


def git(root: Path, *args: str) -> bool:
    return git_output(root, *args)[0]


def checkpoint(root: Path, ref: str) -> str:
    """记录 Git 工作区的当前状态，不移动 HEAD、不改文件或索引。

    只覆盖已跟踪文件；未跟踪的新文件不在检查点内，由 Relay 自己的快照撤销。
    """
    if not (root / ".git").exists():
        return ""
    ok, head = git_output(root, "rev-parse", "--verify", "HEAD")
    if not ok or not head:
        return ""
    ok, sha = git_output(
        root,
        "-c",
        "user.name=Relay",
        "-c",
        "user.email=relay@local.invalid",
        "stash",
        "create",
    )
    if not ok:
        return ""
    sha = sha or head
    ok, _ = git_output(root, "update-ref", f"refs/relay/checkpoints/{ref}", sha)
    return sha if ok else ""


def restore_checkpoint(root: Path, sha: str) -> bool:
    """把已跟踪文件还原到检查点，不删除检查点之后新建的未跟踪文件。"""
    return git(root, "restore", f"--source={sha}", "--worktree", "--", ".")
