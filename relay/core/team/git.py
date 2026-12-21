"""只在 Relay 的工作树里提交。所有 Git 参数由应用生成，不执行模型返回的脚本。"""

import os
import re
import subprocess
from pathlib import Path

from ...providers import RelayError
from ..workspace import CHANGE_BYTES, CHANGE_LIMIT, allowed, linked
from .models import Work


def git(root: Path, *args: str, trim: bool = True) -> str:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0", GIT_LITERAL_PATHSPECS="1")
    cmd = [
        "git",
        "-c",
        "core.hooksPath=NUL" if os.name == "nt" else "core.hooksPath=/dev/null",
        "-c",
        "core.quotepath=false",
        "-c",
        "commit.gpgSign=false",
        "-c",
        "user.name=Relay",
        "-c",
        "user.email=relay@localhost",
        *args,
    ]
    try:
        result = subprocess.run(
            cmd,
            cwd=root,
            env=env,
            capture_output=True,
            stdin=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            timeout=90,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RelayError("Git 不可用或操作超时，请检查 Git 安装和工作树目录") from exc
    if result.returncode:
        detail = (result.stderr or result.stdout).decode("utf-8", "replace").strip()
        raise RelayError(f"Git {args[0]} 未完成 · {detail[:360]}")
    output = result.stdout.decode("utf-8", "strict")
    return output.rstrip("\r\n") if trim else output


class Branches:
    def __init__(self, project: str, session: str):
        if not project or not re.fullmatch("[0-9a-f]{32}", session):
            raise RelayError("自由协作需要绑定 Git 项目")
        self.root = Path(project).resolve()
        self.prefix = f"relay/{session[:12]}"
        self.home = self.root.parent / ".relay-worktrees" / session[:12]

    def branch(self, number: int = 0):
        return self.prefix + ("/integration" if not number else f"/task-{number}")

    def folder(self, number: int = 0):
        return self.home / (f"task-{number}" if number else "integration")

    def baseline(self) -> str:
        if Path(git(self.root, "rev-parse", "--show-toplevel")).resolve() != self.root:
            raise RelayError("请绑定 Git 仓库的根目录")
        head = git(self.root, "rev-parse", "--verify", "HEAD")
        if git(self.root, "status", "--porcelain", "-uno"):
            raise RelayError(
                "项目有未提交的跟踪文件。请先自行保存为提交，Relay 不会覆盖或暂存这些修改。"
            )
        return head

    def verify(self, number: int, head: str, *, clean=False):
        path = self.folder(number)
        if any(linked(p) for p in (self.home.parent, self.home, path)) or not path.is_dir():
            raise RelayError("工作树目录已移动或为链接，请检查项目旁的 .relay-worktrees")
        common = git(path, "rev-parse", "--path-format=absolute", "--git-common-dir")
        source = git(self.root, "rev-parse", "--path-format=absolute", "--git-common-dir")
        if (
            Path(common).resolve() != Path(source).resolve()
            or Path(git(path, "rev-parse", "--show-toplevel")).resolve() != path
            or git(path, "symbolic-ref", "HEAD") != "refs/heads/" + self.branch(number)
            or git(path, "rev-parse", "HEAD") != head
        ):
            raise RelayError("工作树、分支或提交已在外部改变，已停止自动操作")
        if clean and git(path, "status", "--porcelain", "-uall"):
            raise RelayError("已核定的工作树出现新修改，未继续集成")
        return path

    def checkout(self, number: int, head: str) -> Path:
        path = self.folder(number)
        if any(linked(p) for p in (self.home.parent, self.home, path)):
            raise RelayError("工作树目录不能是链接")
        if not path.exists():
            self.home.mkdir(parents=True, exist_ok=True)
            git(self.root, "worktree", "add", "-b", self.branch(number), str(path), head)
        return self.verify(number, head, clean=number == 0)

    def snapshot(self, item: Work) -> str:
        path = self.verify(item.number, item.commit or item.base)
        tracked = git(path, "diff", "--no-renames", "--name-only", "-z", item.base, "--")
        new = git(path, "ls-files", "--others", "--exclude-standard", "-z")
        names = sorted(set(filter(None, (tracked + new).split("\0"))))
        if not names or len(names) > CHANGE_LIMIT:
            raise RelayError("没有代码差异或变更文件过多，请检查工作树")
        total = 0
        for name in names:
            if not any(name == p or name.startswith(p + "/") for p in item.spec.paths):
                raise RelayError(f"超出分工范围 · {name}。修改留在工作树，未提交")
            current = path
            for part in name.split("/"):
                current = current / part
                if not allowed(part) or linked(current):
                    raise RelayError(f"不自动提交敏感文件或链接 · {name}")
            if current.exists():
                if not current.is_file():
                    raise RelayError("不自动提交子仓库或特殊文件")
                total += current.stat().st_size
        if total > CHANGE_BYTES:
            raise RelayError("分支改动文件超过 16 MiB，已保留在工作树")
        # 从真实文件重建暂存区，避免夹带 CLI 暂存但工作树已还原的内容。
        git(path, "add", "-A", "--", ".")
        staged = git(
            path, "diff", "--cached", "--no-renames", "--name-only", "-z", item.base, "--"
        )
        if set(filter(None, staged.split("\0"))) != set(names):
            raise RelayError("暂存区与检测结果不一致，请检查分支")
        git(path, "diff", "--cached", "--check", item.base, "--")
        if git(path, "diff", "--cached", "--name-only", "HEAD", "--"):
            git(path, "commit", "-m", f"Relay #{item.number} {item.spec.title}")
        return git(path, "rev-parse", "HEAD")

    def patch(self, item: Work):
        if not item.commit:
            raise RelayError("该分支尚无提交")
        patch = git(
            self.root,
            "diff",
            "--no-ext-diff",
            "--no-textconv",
            "--no-color",
            item.base,
            item.commit,
            "--",
        )
        limit = 100000
        if len(patch) > limit:
            return patch[:limit] + "\n… 预览已截断，请在成员目录查看完整提交"
        return patch

    def evidence(self, item: Work) -> tuple[str, str, bool]:
        """只有小型、未截断的文本差异才能作为完整的内联审查依据。"""
        path = self.verify(item.number, item.commit, clean=True)
        args = [
            "--no-ext-diff",
            "--no-textconv",
            "--no-renames",
            "--ignore-submodules=none",
            item.base,
            item.commit,
            "--",
        ]
        stat = git(path, "diff", "--stat", *args)
        if len(stat) > 3000:
            return stat[:3000], "", False
        counts = git(path, "diff", "--numstat", *args).splitlines()
        lines = 0
        for row in counts:
            added, removed, _ = row.split("\t", 2)
            if not (added.isdigit() and removed.isdigit()):
                return stat, "", False
            lines += int(added) + int(removed)
        if not counts or lines > 160:
            return stat, "", False
        patch = git(path, "diff", "--no-color", "--full-index", *args, trim=False)
        return stat, patch[:3600], bool(patch) and len(patch) <= 3600

    def integrate(self, item: Work, head: str):
        if not item.approved:
            raise RelayError("尚未获得对应提交的评审通过记录")
        self.verify(item.number, item.commit, clean=True)
        target = self.verify(0, head, clean=True)
        # 先在对象库中做三方合并。冲突不会污染集成目录，也无需 reset 或 stash。
        tree = git(target, "merge-tree", "--write-tree", head, item.commit).splitlines()[0]
        merged = git(
            target,
            "commit-tree",
            tree,
            "-p",
            head,
            "-p",
            item.commit,
            "-m",
            f"Integrate Relay #{item.number}",
        )
        self.verify(0, head, clean=True)
        git(target, "merge", "--ff-only", "--no-overwrite-ignore", merged)
        return merged
