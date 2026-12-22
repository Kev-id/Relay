"""总控随对话分配任务。只在明确授权后启动工作者，不轮询模型。"""

import asyncio
from collections.abc import Callable
from pathlib import Path

from ...providers import Providers, RelayError, Target, unavailable
from ..drafts import preview_message, record_goal
from ..sessions.models import ChatLine, Run, RunStore
from ..turn import Turn, TurnStage, checked_files
from . import protocol
from .git import Branches
from .models import ACTIVE, Approval, Assignment, Team, Work, overlaps
from .runner import Worker


class Teams:
    def __init__(
        self,
        store: RunStore,
        providers: Providers,
        *,
        pool: asyncio.Semaphore,
        project_busy: Callable[[str], bool],
    ):
        self.store = store
        self.providers = providers
        self.pool = pool
        self.project_busy = project_busy
        self.live: dict[str, Run] = {}
        self.workers: dict[tuple[str, int], Worker] = {}
        self.tasks: set[asyncio.Task] = set()
        self.git_gate = asyncio.Lock()

    def load(self, key):
        run = self.live.get(key) or self.store.get(key)
        if not run or self.store.trashed(key) or not run.draft or run.job.flow:
            raise RelayError("请使用未删除且没有固定工作流的会话")
        return run

    def save(self, run: Run):
        run.team.revision += 1
        self.store.save(run)

    def resolve(self, target):
        backend = self.providers.resolve(target)
        return target.model_copy(update={"model": target.model or backend.model})

    async def talk(self, key: str, turn: Turn, progress=None, preview=None):
        run = self.load(key)
        selection = turn.selection
        if not selection.target or selection.project != run.job.project:
            raise RelayError("请选择总控，并确认工作区没有改变")
        files = checked_files(selection.project, selection.files)
        target = self.resolve(selection.target)
        if not run.team:
            run.team = Team()
            if turn.roster:  # 0.10 保存的队列固定使用原仓库基线。
                repo = Branches(selection.project, key)
                run.team.head = run.team.base = await asyncio.to_thread(repo.baseline)
        team = run.team
        head = team.head
        if progress:
            progress(TurnStage.BRIEF if turn.brief or team.brief else TurnStage.THINKING)
        if turn.verify_head and (turn.verify_head != head or team.busy):
            raise RelayError("集成版本正在变化，请稍后重新验收")
        folder = Path(selection.project) if selection.project else None
        if head and head != team.base:
            repo = Branches(selection.project, key)
            folder = await asyncio.to_thread(repo.verify, 0, head, clean=True)
            if files:
                await asyncio.to_thread(checked_files, str(folder), files)
        catalog = getattr(self.providers, "backends", {})
        available = {
            name: backend.label
            for name, backend in catalog.items()
            if name != "offline" and not unavailable(backend)
        }
        brief = turn.brief or team.brief
        prior = None
        if turn.refine:
            prior = next(
                (w for w in team.work if w.number == turn.refine and w.phase == "proposed"),
                None,
            )
            if not prior:
                raise RelayError("原指派已发生变化，请重新查看")
        prompt = protocol.context(
            run,
            available,
            turn.text,
            files,
            brief,
            (turn.proposal or prior.spec).model_dump() if prior else None,
        )

        def stream(partial):
            if preview and (text := preview_message(partial)):
                preview(text)

        usage = []
        async with self.pool:
            raw = await self.providers.ask(
                target,
                protocol.LEAD,
                prompt,
                folder=folder,
                writable=False,
                seconds=360,
                log=progress,
                preview=stream,
                usage=usage.append,
            )
        plan = protocol.dispatch(raw)
        if turn.verify_head:
            plan.tasks = []
            plan.pause = []
        # 允许其他分支在总控思考期间推进。重新读取，避免用过时快照覆盖其评审。
        latest = self.load(key)
        if latest.job.project != selection.project or (
            latest.team and latest.team.head != head
        ):
            raise RelayError("集成版本已更新，请重新发送，让总控基于新版本判断")
        run = latest
        if not run.team:
            run.team = team
        team = run.team
        if prior and not any(
            w.number == prior.number and w.phase == "proposed" for w in team.work
        ):
            raise RelayError("原任务已经启动或取消，未替换原指派")
        if (brief or prior) and len(plan.tasks) > 1:
            raise RelayError("这次指派只针对一个成员，请让总控合并为一张指派卡")
        protocol.validate_plan(plan, team.work, turn.refine)
        proposals = []
        for spec in plan.tasks:
            if turn.roster and spec.member:
                if spec.member > len(turn.roster.members):
                    raise RelayError("旧队列中未配置该成员，无法指派")
                author = turn.roster.members[spec.member - 1]
                reviewer = turn.roster.reviewer
            else:
                name = (
                    brief.provider
                    if brief
                    else spec.provider or (prior.author.provider if prior else target.provider)
                )
                try:
                    model = spec.model if not spec.provider or spec.provider == name else ""
                    author = Target(provider=name, model=model, reasoning=spec.reasoning)
                    reviewer = Target(provider=spec.reviewer) if spec.reviewer else target
                except ValueError as exc:
                    raise RelayError("总控给出的 CLI 或模型 ID 无效，请重新指定") from exc
            assignment = Assignment.model_validate(
                spec.model_dump(exclude={"provider", "model", "reasoning", "reviewer"})
            )
            proposals.append(
                Work(
                    number=len(team.work) + len(proposals) + 1,
                    spec=assignment,
                    base=head,
                    author=author,
                    reviewer=reviewer,
                    files=files,
                )
            )
        paused = [w for w in team.work if w.number in plan.pause]
        if any(w.phase == "merging" for w in paused):
            raise RelayError("目标分支正在完成集成，请稍后再调整")
        record_goal(run, turn.text)
        run.job.controller, run.job.files = target, files
        if not turn.verify_head:
            team.brief = None if proposals else brief
        if prior and proposals:
            next(w for w in team.work if w.number == prior.number).phase = "shelved"
        run.supervisor_tokens += sum(usage)
        for item in paused:
            if item.active:
                self.workers[key, item.number].pause()
            elif item.phase == "proposed":
                item.phase = "shelved"
        team.work.extend(proposals)
        run.add_line(ChatLine(role="controller", text=plan.message))
        self.save(run)
        return run

    async def approve(self, key: str, revision: int, edits: dict[int, Approval]):
        """只确认用户实际看过的提案。可能阻塞的 Git 检查之后再核对版本。"""
        run = self.load(key)
        if not edits or not run.team or run.team.revision != revision:
            raise RelayError("指派已变化，请重新核对")
        base = run.team.head
        if any(edit.spec.mode == "write" for edit in edits.values()) and not base:
            if not run.job.project:
                raise RelayError("开发任务需要绑定 Git 项目，也可以改为只读分析")
            base = await asyncio.to_thread(Branches(run.job.project, key).baseline)
            run = self.load(key)
        if run.team.revision != revision:
            raise RelayError("检查工作区期间分工已变化，请重新确认")
        candidates = []
        for item in run.team.work:
            if edit := edits.get(item.number):
                if item.phase != "proposed":
                    raise RelayError("该任务已经启动或取消")
                if edit.spec.mode == "write" and not edit.spec.paths:
                    raise RelayError("开发任务需要明确的文件或目录范围")
                copy = item.model_copy(deep=True)
                copy.spec = edit.spec
                copy.author = self.resolve(edit.author)
                copy.reviewer = (
                    self.resolve(edit.reviewer) if edit.spec.mode == "write" else edit.reviewer
                )
                copy.base = base
                candidates.append(copy)
        if len(candidates) != len(edits):
            raise RelayError("找不到原指派")
        self._start(run, candidates, "start", base)
        return run

    def control(
        self,
        key: str,
        revision: int,
        action: str,
        numbers: list[int],
        target: Target | None = None,
    ):
        run = self.load(key)
        team = run.team
        if not team or team.revision != revision:
            raise RelayError("团队状态已更新，请核对当前分工后重试")
        if action == "dismiss":
            team.brief = None
            self.save(run)
            return run
        items = [item for item in team.work if item.number in numbers]
        if not items or len(items) != len(numbers):
            raise RelayError("找不到指定的任务")
        if action in {"author", "reviewer"}:
            if not target or len(items) != 1 or items[0].active or items[0].closed:
                raise RelayError("请先暂停任务再移交")
            item = items[0]
            old = item.author if action == "author" else item.reviewer
            new = self.resolve(target)
            role = "开发" if action == "author" else "评审"
            item.handoffs.append(
                f"{role} · {old.provider} {old.model} → {new.provider} {new.model}"
            )
            if action == "author":
                item.author = new
            else:
                item.reviewer = new
            self.save(run)
            return run
        if action == "pause":
            if any(w.phase not in {"working", "reviewing"} for w in items):
                raise RelayError("只能暂停正在开发或评审的任务")
            for item in items:
                self.workers[key, item.number].pause()
            return run
        if action == "shelve":
            if any(w.active or w.closed for w in items):
                raise RelayError("请先暂停任务")
            for item in items:
                item.phase = "shelved"
            self.save(run)
            return run
        if action not in {"start", "review"} or any(w.active or w.closed for w in items):
            raise RelayError("指定任务当前不可启动")
        if any(not w.attempt and w.spec.member is None for w in items):
            raise RelayError("请在聊天中确认指派卡")
        self._start(run, items, action, team.head)
        return run

    def _start(self, run, items, action, base):
        key = run.id
        team = run.team
        if key not in self.live and self.project_busy(run.job.project):
            raise RelayError("该项目已有运行中的任务，请稍后再试")
        active = [w for w in team.work if w.phase in ACTIVE]
        for item in items:
            if item.spec.mode == "write":
                if not run.job.project or not item.base or not item.spec.paths:
                    raise RelayError("开发任务需要先确认 Git 基线和文件范围")
                if any(
                    w.spec.mode == "write" and overlaps(w.spec.paths, item.spec.paths)
                    for w in active
                ):
                    raise RelayError("写入范围已占用，请先暂停冲突的任务")
                self.resolve(item.reviewer)
            elif action == "review":
                raise RelayError("只读任务没有分支提交")
            if (
                action == "review"
                and item.reviews
                and item.reviews[-1].commit == item.commit
                and not item.approved
            ):
                raise RelayError("此提交已被退回，请先返工生成新提交")
            if action == "review" and not item.commit:
                raise RelayError("没有可重审的提交")
            if action == "start":
                if item.attempt >= 4:
                    raise RelayError("该分支已达到 4 次开发上限，请让总控重新分工")
                self.resolve(item.author)
            active.append(item)
        if not team.head and base:
            team.head = team.base = base
        replacements = {w.number: w for w in items}
        team.work = [replacements.get(w.number, w) for w in team.work]
        for item in items:
            item.phase = "working" if action == "start" else "reviewing"
            item.error = ""
            item.activity = (
                "正在准备只读会话"
                if item.spec.mode == "read"
                else "准备独立工作树"
                if action == "start"
                else "复核已有提交"
            )
            item.attempt += int(action == "start")
        self.save(run)
        self.live[key] = run
        for item in items:
            worker = Worker(self, run, item)
            self.workers[key, item.number] = worker
            task = asyncio.create_task(self._run(worker))
            self.tasks.add(task)
            task.add_done_callback(self.tasks.discard)
        return run

    async def _run(self, worker):
        key = worker.run.id
        try:
            await worker.execute()
        finally:
            self.workers.pop((key, worker.item.number), None)
            if not any(k == key for k, _ in self.workers):
                self.live.pop(key, None)

    async def shutdown(self):
        for worker in list(self.workers.values()):
            if worker.item.phase != "merging":
                worker.pause()
        await asyncio.gather(*self.tasks, return_exceptions=True)
