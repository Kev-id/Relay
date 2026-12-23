"""后台线程运行 asyncio 事件循环，界面线程只通过信号接收结果。"""

import asyncio
import itertools
import threading
from pathlib import Path
from typing import get_args

from PySide6.QtCore import QCoreApplication, QObject, Signal

from .. import config
from ..core import delivery
from ..core.artifacts import bundle
from ..core.deliverables import Deliverable, pack_delivery
from ..core.runtime import Runtime
from ..core.sessions.models import MAX_WAKES, Job, Run, Supervision
from ..core.team.changes import inspect_changes as _inspect_changes
from ..core.team.changes import read_diff as _read_diff
from ..core.turn import Turn, TurnStage
from ..errors import Fault
from ..model_catalog import refresh_models
from ..providers import Backend, Providers, RelayError, Target
from ..storage.runs import Store
from .diagnostics import describe_error


def message(exc: BaseException) -> str:
    if isinstance(exc, RelayError):
        return describe_error(exc)
    text = str(exc).strip() or type(exc).__name__
    return text[:300]


class Bridge(QObject):
    """一次任务的所有 CLI 子进程调用都在这里排队执行。"""

    finished = Signal(int, str, object)
    failed = Signal(int, str)
    progress = Signal(int, str)
    preview = Signal(int, str)

    def __init__(self, store: Store, backends: dict[str, Backend], parent=None):
        super().__init__(parent)
        self.store = store
        self.backends = backends
        self.loop: asyncio.AbstractEventLoop | None = None
        self.runtime: Runtime | None = None
        self.seq = itertools.count(1)
        self.tasks: dict[int, asyncio.Task] = {}
        self.ready = threading.Event()
        self.closed = False
        self.thread = threading.Thread(target=self._run, name="relay-loop", daemon=True)
        self.thread.start()
        if not self.ready.wait(10):
            raise RelayError(
                QCoreApplication.translate(
                    "errors", "The background event loop failed to start"
                )
            )

    def _run(self):
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self.loop = loop
        self.runtime = Runtime(self.store, Providers(self.backends))
        self.ready.set()
        try:
            loop.run_forever()
        finally:
            loop.close()

    def call(self, kind: str, coro) -> int:
        """协程交给循环线程执行，结果通过信号回到界面线程。"""
        request = next(self.seq)
        asyncio.run_coroutine_threadsafe(self._guard(request, kind, coro), self.loop)
        return request

    async def _guard(self, request: int, kind: str, coro):
        self.tasks[request] = asyncio.current_task()
        self.tasks[request].set_name(kind)
        try:
            result = await coro
        except asyncio.CancelledError:
            self.failed.emit(
                request, QCoreApplication.translate("errors", "The operation was cancelled")
            )
            return
        except Exception as exc:  # 统一在界面提示，不打印调用栈到用户
            self.failed.emit(request, message(exc))
            return
        finally:
            self.tasks.pop(request, None)
        # 运行中的对象仍会被调度器更新。Qt 只能拿到当时的快照。
        self.finished.emit(
            request, kind, result.model_copy(deep=True) if isinstance(result, Run) else result
        )

    def cancel(self, request: int):
        """取消仍在后台执行的请求，例如测试连接或生成流程。"""
        if not self.loop or self.closed:
            return

        def stop():
            task = self.tasks.get(request)
            if task is not None and not task.done():
                task.cancel()

        self.loop.call_soon_threadsafe(stop)

    # —— 具体操作 ——

    async def _start(self, job: Job) -> Run:
        return self.runtime.start(job)

    def start(self, job: Job) -> int:
        return self.call("start", self._start(job))

    def change(self, run_id: str, action: str, feedback: str = "", node: str = "") -> int:
        return self.call("change", self.runtime.change(run_id, action, feedback, node))

    def retry_with(self, run_id: str, node_id: str, target: Target) -> int:
        async def retry():
            return self.runtime.retry_with(run_id, node_id, target)

        return self.call("retry_with", retry())

    def message(self, run_id: str, text: str) -> int:
        return self.call("message", self.runtime.message(run_id, text))

    async def _session(self, project: str, controller: Target | None, free=False) -> Run:
        prefs = config.load_state()
        mode = prefs.get("supervision", "milestone")
        limit = prefs.get("wake_limit", MAX_WAKES)
        return self.runtime.session(
            project,
            controller,
            free=free,
            checkpoint=bool(prefs.get("checkpoint")),
            supervision=mode if mode in get_args(Supervision) else "milestone",
            wake_limit=limit
            if isinstance(limit, int) and 1 <= limit <= MAX_WAKES
            else MAX_WAKES,
        )

    def session(self, project: str, controller: Target | None, *, free=False) -> int:
        return self.call("session", self._session(project, controller, free))

    def fork(self, run_id: str) -> int:
        async def copy_session():
            return self.runtime.fork(run_id)

        return self.call("fork", copy_session())

    async def _bind(self, run_id: str, project: str) -> Run:
        return self.runtime.bind_workspace(run_id, project)

    def bind(self, run_id: str, project: str) -> int:
        return self.call("bind", self._bind(run_id, project))

    async def _controller(self, run_id: str, target: Target) -> Run:
        return self.runtime.update_controller(run_id, target)

    def update_controller(self, run_id: str, target: Target) -> int:
        return self.call("controller", self._controller(run_id, target))

    def approve_team(self, key, revision, edits):
        return self.call("approve_team", self.runtime.teams.approve(key, revision, edits))

    def team_patch(self, key: str, number: int, commit: str):
        async def patch():
            from ..core.team.git import Branches

            run = self.runtime.teams.load(key)
            item = next(
                (
                    w
                    for w in (run.team.work if run.team else ())
                    if w.number == number and w.commit == commit
                ),
                None,
            )
            if not item:
                raise RelayError(
                    QCoreApplication.translate(
                        "errors", "The branch was updated; choose it again"
                    )
                )
            project = run.job.project
            snapshot = item.model_copy(deep=True)
            result = await asyncio.to_thread(Branches(project, key).patch, snapshot)
            latest = self.runtime.teams.load(key)
            if not latest.team or not any(
                w.number == number and w.commit == commit for w in latest.team.work
            ):
                raise RelayError(
                    QCoreApplication.translate(
                        "errors", "The branch was updated; choose it again"
                    )
                )
            return result

        return self.call("team_patch", patch())

    def team_action(
        self,
        run_id: str,
        revision: int,
        action: str,
        numbers: list[int],
        target: Target | None = None,
    ) -> int:
        async def execute():
            return self.runtime.teams.control(run_id, revision, action, numbers, target)

        return self.call("team_action", execute())

    def inspect_changes(self, project: str | None, run: Run | None) -> int:
        snapshot = run.model_copy(deep=True) if isinstance(run, Run) else None
        return self.call(
            "inspect_changes",
            asyncio.to_thread(_inspect_changes, project, snapshot),
        )

    def file_diff(
        self,
        project: str,
        file_path: str = "",
        commit: str | None = None,
        base: str | None = None,
    ) -> int:
        return self.call(
            "file_diff",
            asyncio.to_thread(
                _read_diff,
                project,
                file_path=file_path,
                commit=commit,
                base=base,
            ),
        )

    def submit_turn(self, run_id: str, turn: Turn) -> int:
        """progress 与结果共用请求编号，切会话后也能路由到原请求。"""
        request = next(self.seq)

        def progress(stage: TurnStage):
            self.progress.emit(request, stage.value)

        async def execute():
            if turn.kind == "team":
                return await self.runtime.teams.talk(
                    run_id, turn, progress, lambda text: self.preview.emit(request, text)
                )
            if turn.kind == "message":
                return await self.runtime.ask_supervisor(run_id, turn.text, progress)
            self.runtime.configure(run_id, turn.selection)
            if turn.kind == "begin":
                return self.runtime.begin(run_id, turn.text)
            progress(TurnStage.CONTEXT)
            if turn.kind == "plan":
                return await self.runtime.plan(run_id, turn.text, progress=progress)
            return await self.runtime.consult(
                run_id,
                turn.text,
                progress=progress,
                preview=lambda text: self.preview.emit(request, text),
            )

        asyncio.run_coroutine_threadsafe(self._guard(request, turn.kind, execute()), self.loop)
        return request

    def consult(self, run_id: str, text: str) -> int:
        return self.call("consult", self.runtime.consult(run_id, text))

    def plan(self, run_id: str, feedback: str = "") -> int:
        return self.call("plan", self.runtime.plan(run_id, feedback))

    async def _edit_plan(self, run_id: str, flow, version: int | None = None) -> Run:
        return self.runtime.edit_plan(run_id, flow, version=version)

    def edit_plan(self, run_id: str, flow, *, version: int | None = None) -> int:
        return self.call("edit_plan", self._edit_plan(run_id, flow, version))

    async def _attach(self, run_id: str, files: list[str]) -> list[str]:
        return self.runtime.attach_files(run_id, files)

    def attach(self, run_id: str, files: list[str]) -> int:
        return self.call("attach", self._attach(run_id, files))

    async def _begin(self, run_id: str, goal: str) -> Run:
        return self.runtime.begin(run_id, goal)

    def begin(self, run_id: str, goal: str = "") -> int:
        return self.call("begin", self._begin(run_id, goal))

    async def _export(self, run_id: str) -> bytes:
        run = self.store.get(run_id)
        if not run:
            raise RelayError(QCoreApplication.translate("errors", "This run cannot be found"))
        return await asyncio.to_thread(bundle, run)

    def export_delivery(self, items: tuple[Deliverable, ...]) -> int:
        return self.call("delivery", asyncio.to_thread(pack_delivery, items))

    def export(self, run_id: str) -> int:
        return self.call("export", self._export(run_id))

    async def _probe(self, backend: Backend) -> str:
        providers = Providers({**self.runtime.providers.backends, "probe": backend})
        return await providers.ask(
            Target(provider="probe"), "这是一次连通性测试。", "只回复 OK。", seconds=60
        )

    def probe(self, backend: Backend) -> int:
        return self.call("probe", self._probe(backend))

    async def _models(self, backend: Backend) -> list[str]:
        return await refresh_models(backend)

    def models(self, backend: Backend) -> int:
        return self.call("models", self._models(backend))

    async def _reload(self, backends: dict[str, Backend]):
        self.backends = backends
        self.runtime.providers.backends = backends
        return True

    def reload(self, backends: dict[str, Backend]) -> int:
        return self.call("reload", self._reload(backends))

    @staticmethod
    def _same_project_path(left: str, right: str) -> bool:
        if not left or not right:
            return left == right
        try:
            return Path(left).resolve() == Path(right).resolve()
        except OSError:
            return left == right

    def _restorable(
        self,
        run_id: str,
        *,
        serial: int | None = None,
        project: str | None = None,
        checkpoint: str | None = None,
        locked: bool = False,
    ) -> Run:
        run = self.store.get(run_id)
        if not run or self.store.trashed(run_id):
            raise RelayError(QCoreApplication.translate("errors", "This run cannot be found"))
        if run.status in {"running", "waiting"} or self.runtime.project_busy(
            run.job.project, ignore_lock=locked
        ):
            raise RelayError(
                QCoreApplication.translate(
                    "errors", "The project is busy; finish the task before restoring"
                )
            )
        if serial is not None and run.saved_serial != serial:
            raise RelayError(Fault.STALE_REPLY)
        if project is not None and not self._same_project_path(run.job.project, project):
            raise RelayError(Fault.STALE_REPLY)
        if checkpoint is not None and run.checkpoint != checkpoint:
            raise RelayError(Fault.STALE_REPLY)
        return run

    async def _undo(
        self,
        run_id: str,
        paths: list[str] | None = None,
        serial: int | None = None,
        project: str | None = None,
    ) -> dict:
        run = self._restorable(run_id, serial=serial, project=project)
        async with self.runtime.project_lock(run.job.project):
            run = self._restorable(run_id, serial=serial, project=project, locked=True)
            before = len(run.applied)
            try:
                result = await asyncio.to_thread(delivery.undo, run, None, paths)
            finally:
                if len(run.applied) != before:
                    self.store.save(run)
        return {"done": [c.path for c in result.done], "skipped": result.skipped}

    def undo(
        self,
        run_id: str,
        paths: list[str] | None = None,
        *,
        serial: int | None = None,
        project: str | None = None,
    ) -> int:
        return self.call("undo", self._undo(run_id, paths, serial, project))

    async def _restore(
        self,
        run_id: str,
        serial: int | None = None,
        project: str | None = None,
        checkpoint: str | None = None,
    ) -> str:
        run = self._restorable(run_id, serial=serial, project=project, checkpoint=checkpoint)
        async with self.runtime.project_lock(run.job.project):
            run = self._restorable(
                run_id, serial=serial, project=project, checkpoint=checkpoint, locked=True
            )
            return await asyncio.to_thread(delivery.restore, run)

    def restore(
        self,
        run_id: str,
        *,
        serial: int | None = None,
        project: str | None = None,
        checkpoint: str | None = None,
    ) -> int:
        return self.call("restore", self._restore(run_id, serial, project, checkpoint))

    @property
    def has_running_tasks(self):
        return bool(self.runtime and (self.runtime.active or self.runtime.teams.tasks)) or any(
            task.get_name() in {"consult", "plan", "begin", "message", "team"}
            for task in self.tasks.copy().values()
        )

    async def _shutdown(self):
        # 等待正在写盘的操作收尾，取消剩余的CLI 请求。
        pending = list(self.tasks.values())
        for task in pending:
            if task.get_name() not in {"undo", "restore"}:
                task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
        await self.runtime.shutdown()

    def close(self):
        if self.closed or not self.loop or not self.ready.is_set():
            return
        self.closed = True
        try:
            future = asyncio.run_coroutine_threadsafe(self._shutdown(), self.loop)
            future.result(65)
        except Exception:
            pass
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join(6)
