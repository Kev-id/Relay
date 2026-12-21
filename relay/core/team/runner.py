"""一个成员一次执行。Git 操作不强杀，暂停只中止当前 CLI，保留工作树供续接。"""

import asyncio
import time
from pathlib import Path

from ...providers import RelayError
from ..sessions.models import ChatLine, Run
from ..turn import checked_files
from . import protocol
from .git import Branches
from .models import PHASES, Work


class Worker:
    def __init__(self, service, run: Run, item: Work):
        self.service = service
        self.run = run
        self.item = item
        self.git = Branches(run.job.project, run.id) if run.job.project else None
        self.last_log = 0.0
        self.stopping = False
        self.cli = None

    def pause(self):
        if self.item.phase == "merging":
            raise RelayError("正在完成集成，请稍候")
        self.stopping = True
        if self.cli:
            self.cli.cancel()

    def check(self):
        if self.stopping:
            raise asyncio.CancelledError

    def save(self):
        self.service.save(self.run)

    def log(self, text):
        if text[:140] != self.item.activity and time.monotonic() - self.last_log >= 0.65:
            self.last_log = time.monotonic()
            self.item.activity = text[:140]
            self.service.store.save(self.run)

    def usage(self, count):
        self.run.supervisor_tokens += count

    async def ask(self, target, system, prompt, path: Path, *, write=False):
        self.check()
        async with self.service.runtime.pool:
            self.check()
            self.cli = asyncio.create_task(
                self.service.runtime.providers.ask(
                    target,
                    system,
                    prompt,
                    folder=path,
                    writable=write,
                    seconds=1200 if write else 480,
                    log=self.log,
                    usage=self.usage,
                )
            )
            try:
                return await self.cli
            finally:
                self.cli = None

    async def read(self):
        item = self.item
        folder = Path(self.run.job.project) if self.run.job.project else None
        if self.run.team.head and self.run.team.head != self.run.team.base:
            folder = await asyncio.to_thread(self.git.verify, 0, self.run.team.head, clean=True)
        if item.files:
            await asyncio.to_thread(checked_files, str(folder), item.files)
        item.report = (
            await self.ask(
                item.author,
                protocol.READ,
                protocol.encode(task=item.spec.model_dump(), files=item.files),
                folder,
            )
        )[:16000]
        self.check()
        item.phase = "delivered"

    async def develop(self):
        item = self.item
        async with self.service.git_gate:
            self.check()
            await asyncio.to_thread(self.git.checkout, 0, self.run.team.head)
            path = await asyncio.to_thread(
                self.git.checkout, item.number, item.commit or item.base
            )
        self.check()
        if item.files:
            await asyncio.to_thread(checked_files, str(path), item.files)
        prompt = protocol.encode(
            task=item.spec.model_dump(),
            files=item.files,
            base=item.base,
            feedback=item.reviews[-1].evidence if item.reviews else "",
            previous=item.report[:1200],
        )
        result = await self.ask(item.author, protocol.AUTHOR, prompt, path, write=True)
        self.check()
        item.report = result[:4000]
        self.log("检查变更范围并记录提交")
        previous = item.commit
        item.commit = await asyncio.to_thread(self.git.snapshot, item)
        if item.commit == previous:
            raise RelayError("返工后提交没有变化，未重新送审")
        item.phase = "reviewing"
        item.activity = ""
        self.save()

    async def review(self):
        item = self.item
        item.stat, patch, complete = await asyncio.to_thread(self.git.evidence, item)
        self.log("核对实际差异 · " + item.commit[:8])
        prompt = protocol.encode(
            task=item.spec.model_dump(),
            base=item.base,
            commit=item.commit,
            author_report=item.report,
            stat=item.stat,
            patch=patch,
            patch_complete=complete,
        )
        raw = await self.ask(
            item.reviewer, protocol.REVIEW, prompt, self.git.folder(item.number)
        )
        self.check()
        review = protocol.verdict(raw, item)
        item.reviews.append(review)
        if review.decision == "changes":
            item.phase = "changes"
            return
        self.save()
        async with self.service.git_gate:
            self.check()
            item.phase = "merging"
            item.activity = "验证版本并合入集成分支"
            self.save()
            head = await asyncio.to_thread(self.git.integrate, item, self.run.team.head)
            item.integrated = self.run.team.head = head
            item.phase = "done"

    async def execute(self):
        item = self.item
        try:
            if item.spec.mode == "read":
                await self.read()
                return
            if item.phase == "working":
                await self.develop()
            self.check()
            await self.review()
        except asyncio.CancelledError:
            item.phase = "paused"
        except Exception as exc:
            item.phase = "blocked"
            item.error = (
                str(exc)[:600]
                if isinstance(exc, RelayError)
                else "执行异常，请检查工作树与本机 CLI"
            )
        finally:
            item.activity = ""
            self.finish()

    def finish(self):
        item = self.item
        detail = item.error or (
            "随时可以继续。" if item.spec.mode == "read" else "工作树已保留，可随时继续。"
        )
        if item.phase == "delivered":
            detail = f"{item.author.provider} · 只读\n\n" + item.report[:7600]
        if item.phase in {"done", "changes"}:
            detail = f"Reviewer · {item.reviewer.provider}\n\n" + item.reviews[-1].evidence
        text = f"**#{item.number} {item.spec.title} · {PHASES[item.phase]}**\n\n{detail}"
        if item.phase == "done":
            text += f"\n\n`{item.commit[:8]}` → `{self.git.branch()}` · `{item.integrated[:8]}`"
            if not self.run.team.busy:
                text += "\n\n原分支未变。可继续提要求，或让总控检查集成结果。"
        self.run.add_line(ChatLine(role="controller", text=text))
        self.save()
