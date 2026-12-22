"""负责启动、暂停与回收。所有状态转换在同一个事件循环内完成。"""

import asyncio
from pathlib import Path

from ..errors import Fault
from ..legacy.workflow import Workflow, prepare_legacy_action
from ..providers import Providers, RelayError, Target
from .blueprint import Blueprint
from .pipeline import Pipeline, transitions
from .pipeline.reply import Reply
from .sessions.models import (
    MAX_WAKES,
    ChatLine,
    Job,
    Run,
    RunStore,
    Supervision,
)
from .sessions.service import Sessions
from .team.service import Teams
from .turn import Selection, TurnStage


def describe(exc: Exception) -> str:
    if isinstance(exc, ExceptionGroup):
        return "；".join(describe(e) for e in exc.exceptions)
    return str(exc) if isinstance(exc, RelayError) else "调度失败，请核对本地运行环境"


class Runtime:
    """桌面端的统一入口，拥有运行中的任务、项目锁、追问回执与调度生命周期。"""

    def __init__(self, store: RunStore, providers: Providers):
        self.store = store
        self.providers = providers
        self.active: dict[str, asyncio.Task] = {}
        self.pool = asyncio.Semaphore(6)
        self.locks: dict[str, asyncio.Lock] = {}
        self.pipelines: dict[str, Pipeline] = {}
        self.replies: dict[str, Reply] = {}
        self.live: dict[str, Run] = {}
        self.sessions = Sessions(store, providers)
        self.teams = Teams(store, providers, pool=self.pool, project_busy=self.project_busy)

    def project_lock(self, project: str) -> asyncio.Lock:
        """同一项目内的原生执行与写盘互斥，不同项目互不影响。"""
        key = str(Path(project).resolve()) if project else ""
        lock = self.locks.get(key)
        if lock is None:
            lock = self.locks[key] = asyncio.Lock()
        return lock

    def start(self, job: Job) -> Run:
        self.sessions.prepare(job)
        run = Run(job=job)
        self.launch(run)
        return run

    def session(
        self,
        project: str = "",
        controller: Target | None = None,
        *,
        free: bool = False,
        checkpoint: bool = False,
        supervision: Supervision = "adaptive",
        wake_limit: int = MAX_WAKES,
    ) -> Run:
        return self.sessions.create(
            project,
            controller,
            free=free,
            checkpoint=checkpoint,
            supervision=supervision,
            wake_limit=wake_limit,
        )

    def fork(self, run_id: str) -> Run:
        return self.sessions.fork(run_id)

    def bind_workspace(self, run_id: str, project: str) -> Run:
        return self.sessions.bind_workspace(run_id, project)

    def update_controller(self, run_id: str, target: Target) -> Run:
        return self.sessions.update_controller(run_id, target)

    def edit_plan(self, run_id: str, flow: Blueprint, *, version: int | None = None) -> Run:
        return self.sessions.edit_plan(run_id, flow, version=version)

    def attach_files(self, run_id: str, files: list[str]) -> list[str]:
        return self.sessions.attach_files(run_id, files)

    def configure(self, run_id: str, choice: Selection) -> None:
        self.sessions.configure(run_id, choice)

    async def plan(self, run_id: str, feedback: str = "", *, progress=None) -> Run:
        return await self.sessions.plan(run_id, feedback, progress=progress)

    async def consult(self, run_id: str, text: str, *, progress=None, preview=None) -> Run:
        return await self.sessions.consult(run_id, text, progress=progress, preview=preview)

    def begin(self, run_id: str, goal: str = "") -> Run:
        run = self.sessions.prepare_run(run_id, goal)
        self.launch(run)
        return run

    def project_busy(self, project: str, *, ignore_lock: bool = False) -> bool:
        if not project:
            return False
        root = Path(project).resolve()
        if not ignore_lock and self.project_lock(project).locked():
            return True
        for run in (*self.live.values(), *self.teams.live.values()):
            if run.job.project:
                other = Path(run.job.project).resolve()
                if root.is_relative_to(other) or other.is_relative_to(root):
                    return True
        return False

    def launch(self, run: Run):
        if run.id in self.active:
            raise RelayError(Fault.RUNNING)
        if len(self.active) >= 3:
            raise RelayError(Fault.RUN_LIMIT)
        if self.project_busy(run.job.project):
            raise RelayError(Fault.PROJECT_BUSY)
        run.status, run.error = "running", ""
        self.store.save(run)
        self.live[run.id] = run
        self.active[run.id] = asyncio.create_task(self.execute(run))

    async def execute(self, run: Run):
        try:
            if run.job.flow:
                pipeline = Pipeline(
                    run,
                    self.providers,
                    self.store.save,
                    self.pool,
                    self.project_lock(run.job.project),
                )
                self.pipelines[run.id] = pipeline
                pipeline.reply = self.replies.get(run.id)
                try:
                    await pipeline.execute()
                finally:
                    self.pipelines.pop(run.id, None)
                return
            workflow = Workflow(run, self.providers, self.store.save)
            if run.approved is None:
                await workflow.plan()
            else:
                await workflow.write()
        except asyncio.CancelledError:
            run.interrupt("已停止任务，保留已完成的步骤。")
        except Exception as exc:
            run.status, run.error = "failed", describe(exc)
        finally:
            self._finish(run)

    def _finish(self, run: Run) -> None:
        self.active.pop(run.id, None)
        self.live.pop(run.id, None)
        run.native_grant = ""
        if reply := self.replies.get(run.id):
            reply.resolve(run.error or "本次运行已结束，追问未获回复")
        self.store.save(run)

    async def _stop(self, tasks: dict[str, asyncio.Task]) -> None:
        """单项取消和退出共用收尾路径，先通知所有任务，再等写盘结束。"""
        for task in tasks.values():
            if not task.cancelling():
                task.cancel()
        await asyncio.gather(*tasks.values(), return_exceptions=True)
        for key, task in tasks.items():
            # 首次调度前收到取消，协程不会进入 execute 的 finally。
            # 只处理同一个任务，避免误关此时已经启动的重试。
            if self.active.get(key) is task:
                run = self.live[key]
                run.interrupt("已取消")
                self._finish(run)

    async def ask_supervisor(self, run_id: str, text: str, progress) -> Run:
        """工作流仍可执行其他节点。调用方等待的是这条插话对应的回复。"""
        # 必须在登记新回执之前等旧调度器落库，否则旧任务的 finally 会误唤醒它。
        if (live := self.live.get(run_id)) and live.status != "running":
            if task := self.active.get(run_id):
                await asyncio.shield(task)
        if run_id in self.replies:
            raise RelayError(Fault.REPLY_PENDING)
        reply = Reply(progress)
        self.replies[run_id] = reply
        try:
            run = await self.message(run_id, text)
            if run.draft:
                return run
            line = run.chat[-1]
            reply.line = line
            if pipeline := self.pipelines.get(run_id):
                pipeline.reply = reply
            progress(TurnStage.HANDOFF)
            try:
                await reply.wait()
            except asyncio.CancelledError:
                reply.cancel()
                if reply.done.is_set() or run_id not in self.live:
                    raise
                if reply.request is None:
                    # 还没有进入模型请求，撤销这条插话，保留并发节点的进度。
                    run.pending_user = max(0, run.pending_user - 1)
                    run.chat = [item for item in run.chat if item is not line]
                    if pipeline := self.pipelines.get(run_id):
                        pipeline.reply = None
                else:
                    # 原调用已发出。保留记录，但不能让后续总控将它当作有效指令。
                    line.stopped = True
                self.store.save(run)
                raise
            return run
        finally:
            self.replies.pop(run_id, None)

    async def message(self, run_id: str, text: str) -> Run:
        """运行中或结束后都可以和总控说话；结束后会启动一轮补充执行。"""
        run = self.live.get(run_id) or self.store.get(run_id)
        if not run:
            raise RelayError(Fault.RUN_MISSING)
        if run.draft:
            return await self.consult(run_id, text)
        if not run.job.flow:
            raise RelayError(Fault.LEGACY_CHAT)
        if not run.job.controller:
            raise RelayError(Fault.NO_CHAT)
        if run.wakes >= run.job.wake_limit:
            raise RelayError(Fault.WAKE_LIMIT, run.job.wake_limit)
        text = text.strip()
        if not text or len(text) > 8000:
            raise RelayError(Fault.TEXT_LENGTH)
        run.add_line(ChatLine(role="user", text=text))
        run.pending_user += 1
        if run.id in self.live:
            # 新启动的 Pipeline 会在第一次调度时检查 pending_user。
            self.store.save(run)
            if pipeline := self.pipelines.get(run.id):
                pipeline.wake.set()
            return run
        if run.status in {"waiting", "completed", "failed", "cancelled"}:
            self.launch(run)
            return run
        raise RelayError(Fault.CANNOT_SEND)

    async def change(
        self, run: Run | str, action: str, feedback: str = "", node: str = ""
    ) -> Run:
        run_id = run if isinstance(run, str) else run.id
        run = self.store.get(run_id)
        if not run:
            raise RelayError(Fault.RUN_MISSING)
        if action == "cancel":
            if run.status == "running":
                task = self.active.get(run.id)
                if task:
                    await self._stop({run.id: task})
                    return self.store.get(run.id) or run
            if run.status == "waiting":
                run.interrupt("已放弃等待中的任务，保留已完成的步骤。")
                self.store.save(run)
                return run
        if run.job.flow:
            if action == "remove":
                return self.remove_node(run, node)
            return self.transition(run, action, feedback, node)
        prepare_legacy_action(run, self.providers, action, feedback)
        self.launch(run)
        return run

    def remove_node(self, run: Run, node_id: str) -> Run:
        transitions.remove_node(run, node_id)
        self.store.save(run)
        return run

    def retry_with(self, run_id: str, node_id: str, target: Target) -> Run:
        run = self.store.get(run_id)
        if not run:
            raise RelayError(Fault.CANNOT_RETRY)
        transitions.replace_failed_target(run, node_id, target, self.providers)
        return self.transition(run, "retry", "", node_id)

    def transition(self, run: Run, action: str, feedback: str, node: str) -> Run:
        transitions.transition(run, action, feedback, node)
        self.launch(run)
        return run

    async def shutdown(self):
        await self.teams.shutdown()
        await self._stop(self.active.copy())
