"""从已确认的文字与真实写盘快照生成可选交付清单。不会重新读取用户项目。"""

import codecs
import io
from dataclasses import dataclass
from zipfile import ZIP_DEFLATED, ZipFile

from ..providers import RelayError
from .progress import Progress
from .sessions.models import Run
from .workspace import allowed


@dataclass(frozen=True)
class Deliverable:
    name: str
    path: str
    data: bytes
    recommended: bool = False

    @property
    def preview(self):
        if b"\x00" in self.data[:8192]:
            return None
        try:
            # 截取字节可能恰好落在多字节字符中间。
            head = self.data[:65536]
            decoder = codecs.getincrementaldecoder("utf-8-sig")()
            text = decoder.decode(head, final=len(head) == len(self.data))
        except UnicodeError:
            return None
        return text + (
            "\n\n…预览到此处，导出时保留完整文件" if len(head) < len(self.data) else ""
        )


def safe_path(path: str):
    return all(allowed(part) for part in path.split("/")) and len(path.encode("utf-8")) < 4096


def deliverables(run: Run) -> list[Deliverable]:
    progress = Progress.of(run)
    result = []
    if run.job.flow:
        for index, key in enumerate(progress.order, 1):
            step = run.steps.get(key)
            if not step or step.state != "completed" or not step.text.strip():
                continue
            result.append(
                Deliverable(
                    step.title,
                    f"answers/{index:02d}-{key}.md",
                    step.text.encode("utf-8"),
                    key in progress.final_outputs,
                )
            )
    # 同一路径可能多次修改。删除、已撤销、净变化为零或敏感路径不进入清单。
    first = {}
    last = {}
    for change in run.applied:
        key = change.path.casefold()
        first.setdefault(key, change.before)
        last[key] = change
    for key, item in sorted(last.items()):
        if item.after is None or item.after == first[key] or not safe_path(item.path):
            continue
        result.append(Deliverable(item.path, "files/" + item.path, item.after))
    return sorted(result, key=lambda item: not item.recommended)


def pack_delivery(chosen: tuple[Deliverable, ...]) -> bytes:
    if not chosen:
        raise RelayError("请至少选择一项交付内容")
    names = set()
    for item in chosen:
        name = item.path.casefold()
        if (
            not item.path.startswith(("answers/", "files/"))
            or not safe_path(item.path)
            or name in names
        ):
            raise RelayError("交付清单含有无效或重复路径")
        names.add(name)
    output = io.BytesIO()
    with ZipFile(output, "w", compression=ZIP_DEFLATED, compresslevel=4) as archive:
        for item in chosen:
            archive.writestr(item.path, item.data)
    return output.getvalue()
