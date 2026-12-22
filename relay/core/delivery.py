"""撤销一次运行直接写入项目的文件改动。

运行期间每个节点完成后立即写盘，并登记到 run.applied。
撤销按写入的相反顺序还原；被其他程序修改过的文件会跳过，绝不覆盖外部修改。
"""

from dataclasses import dataclass, field
from pathlib import Path

from ..providers import RelayError
from .sessions.models import Run
from .workspace import Change, Workspace, restore_checkpoint


@dataclass
class UndoResult:
    done: list[Change] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)


def undo(
    run: Run,
    root: str | Path | None = None,
    paths: list[str] | None = None,
) -> UndoResult:
    """按相反的写入顺序还原。paths 为空时撤销全部，否则只还原指定文件。"""
    if not run.job.project and not root:
        raise RelayError("这次运行没有打开项目，无法撤销文件")
    ws = Workspace(Path(root or run.job.project))
    if paths is not None:
        for name in paths:
            ws.path(name)
    wanted = {name.casefold() for name in paths} if paths is not None else None
    result = UndoResult()
    remaining = list(run.applied)
    blocked = set()
    index = len(remaining) - 1
    try:
        while index >= 0:
            change = remaining[index]
            if wanted is not None and change.path.casefold() not in wanted:
                index -= 1
                continue
            key = change.path.casefold()
            if key in blocked:
                index -= 1
                continue
            try:
                matches = ws.read(change.path) == change.after
            except (RelayError, OSError):
                matches = False
            if not matches:
                # 文件可能恰好被外部程序改回中间版本，不能接着回滚更早的改动。
                blocked.add(key)
                result.skipped.append(change.path)
                index -= 1
                continue
            ws.apply([change.reversed()])
            remaining.pop(index)
            result.done.append(change)
            index -= 1
    finally:
        run.applied = remaining
    return result


def restore(run: Run, root: str | Path | None = None) -> str:
    """把已跟踪文件还原到运行前的 Git 检查点。未跟踪的新文件会保留。"""
    if not run.checkpoint:
        raise RelayError("这次运行没有 Git 检查点")
    if not run.job.project and not root:
        raise RelayError("这次运行没有打开项目，无法还原")
    if not restore_checkpoint(Path(root or run.job.project), run.checkpoint):
        raise RelayError(
            "Git 检查点还原失败：请确认项目仍是 Git 仓库，且没有进行中的合并或变基"
        )
    return run.checkpoint
