"""草稿的生命周期，负责会话配置、方案以及总控对话，不启动后台任务。"""

import asyncio
from pathlib import Path

from ...errors import Fault
from ...providers import Providers, RelayError, Target, unavailable
from ..blueprint import Blueprint
from ..drafts import CONSULT, draft_prompt, parse_consult, preview_message, record_goal
from ..pipeline import plan_graph
from ..team.models import Team
from ..turn import Selection, TurnStage, checked_files
from ..workspace import Workspace
from .models import (
    MAX_NODES,
    MAX_PARALLEL,
    MAX_WAKES,
    ChatLine,
    Job,
    Run,
    RunStore,
    Supervision,
)


def _project_root(project: str) -> str:
    path = Path(project).expanduser()
    if not path.is_dir():
        raise RelayError(Fault.WORKSPACE_UNAVAILABLE)
    return str(Workspace(path).root)


def _conversation_context(run: Run) -> str:
    """首条用户消息已作为任务目标，后续约束只追加一次。"""
    turns = [line.text for line in run.chat if line.role == "user"]
    return "\n".join([run.job.context, *turns[1:]])[-60000:]


class Sessions:
    def __init__(self, store: RunStore, providers: Providers):
        self.store = store
        self.providers = providers

    def prepare(self, job: Job) -> None:
        """校验节点、补齐默认模型。启动前和草稿出方案时共用。"""
        targets = []
        if job.flow:
            if len(job.flow.nodes) > MAX_NODES:
                raise RelayError(Fault.NODE_LIMIT, MAX_NODES)
            job.flow.parallel = min(job.flow.parallel, MAX_PARALLEL)
            targets.extend(node.target for node in job.flow.nodes)
        if job.controller:
            targets.append(job.controller)
        targets.extend(job.roles.values())
        for target in targets:
            backend = self.providers.resolve(target)
            target.model = target.model or backend.model

    def create(
        self,
        project: str = "",
        controller: Target | None = None,
        *,
        free: bool = False,
        checkpoint: bool = False,
        supervision: Supervision = "adaptive",
        wake_limit: int = MAX_WAKES,
    ) -> Run:
        """创建一个草稿会话：可以先聊天、选模型，之后绑定工作区再开始。"""
        root = _project_root(project) if project else ""
        job = Job(
            template="draft",
            project=root,
            controller=controller,
            checkpoint=checkpoint,
            supervision=supervision,
            wake_limit=wake_limit,
        )
        self.prepare(job)
        run = Run(job=job, status="draft", team=Team() if free else None)
        self.store.save(run)
        return run

    def fork(self, run_id: str) -> Run:
        """复用输入和当前计划，隔离历史、授权、检查点和文件改动。"""
        original = self.store.get(run_id)
        if not original or not (original.draft or original.job.flow):
            raise RelayError(Fault.NO_SOURCE)
        job = original.job.model_copy(deep=True, update={"template": "draft"})
        if original.draft:
            job.context = _conversation_context(original)
        run = Run(job=job, status="draft", team=Team() if original.team else None)
        if job.question:
            record_goal(run, job.question[:8000])
        self.store.save(run)
        return run

    def bind_workspace(self, run_id: str, project: str) -> Run:
        """给草稿会话绑定工作区；已经开始运行的会话不改工作区。"""
        run = self.store.get(run_id)
        if not (
            run
            and run.team
            and run.draft
            and not run.job.project
            and not run.team.busy
            and not run.team.head
            and not self.store.trashed(run_id)
        ):
            run = self.draft(run_id)
        resolved = _project_root(project)
        if run.job.project != resolved:
            run.job.files.clear()
        run.job.project = resolved
        run.add_line(ChatLine(role="system", text=f"已绑定工作区 {run.job.project}"))
        self.store.save(run)
        return run

    def update_controller(self, run_id: str, target: Target) -> Run:
        """换总控模型，例如换成推理更深的模型再生成计划。"""
        run = self.draft(run_id)
        backend = self.providers.resolve(target)
        target.model = target.model or backend.model
        run.job.controller = target
        name = target.model or backend.label
        run.add_line(ChatLine(role="system", text=f"总控模型已切换为 {backend.label} · {name}"))
        self.store.save(run)
        return run

    def draft(self, run_id: str) -> Run:
        run = self.store.get(run_id)
        if not run:
            raise RelayError(Fault.SESSION_MISSING)
        if run.team or self.store.trashed(run_id):
            raise RelayError(Fault.NOT_EDITABLE)
        if not run.draft:
            raise RelayError(Fault.PLAN_LOCKED)
        return run

    def attach(self, run: Run, flow: Blueprint):
        """把计划挂到草稿会话上；旧版本留在 plans 里可回看。"""
        self.prepare(Job(template="draft", project=run.job.project, flow=flow))
        if run.job.flow is not None:
            run.plans.append(run.job.flow)
            run.plans = run.plans[-12:]
            run.plan_version += 1
        else:
            run.plan_version = 1
        run.job.flow = flow
        return run

    def edit_plan(self, run_id: str, flow: Blueprint, *, version: int | None = None) -> Run:
        run = self.draft(run_id)
        if run.steps:
            raise RelayError(Fault.NODES_STARTED)
        if version is not None and run.plan_version != version:
            raise RelayError(Fault.STALE_REPLY)
        self.attach(run, flow)
        run.add_line(
            ChatLine(
                role="system",
                text=f"计划已手动更新到 v{run.plan_version}，共 {len(flow.nodes)} 个节点。",
            )
        )
        self.store.save(run)
        return run

    def attach_files(self, run_id: str, files: list[str]) -> list[str]:
        """草稿会话补充附件；运行开始后不再改任务输入。"""
        run = self.draft(run_id)
        run.job.files = checked_files(run.job.project, files)
        self.store.save(run)
        return run.job.files

    def configure(self, run_id: str, choice: Selection):
        """单次校验和提交，不能让下一轮的配置抢先改写当前对话。"""
        run = self.draft(run_id)
        if run.job.project != choice.project:
            raise RelayError(Fault.WORKSPACE_CHANGED)
        files = checked_files(choice.project, choice.files)
        target = choice.target.model_copy() if choice.target else None
        if target:
            backend = self.providers.resolve(target)
            target.model = target.model or backend.model
        if run.job.controller != target or run.job.files != files:
            run.job.controller, run.job.files = target, files
            self.store.save(run)

    def prepare_run(self, run_id: str, goal: str = "") -> Run:
        """构造待执行的副本，调度器接纳任务后才保存运行状态。"""
        run = self.store.get(run_id)
        if not run:
            raise RelayError(Fault.SESSION_MISSING)
        if not run.draft:
            raise RelayError(Fault.ALREADY_STARTED)
        if run.team or self.store.trashed(run_id):
            raise RelayError(Fault.INVALID_WORKFLOW)
        if not run.job.flow:
            raise RelayError(Fault.NO_PLAN)
        needs_project = bool(run.job.files) or any(
            node.mode == "native" for node in run.job.flow.nodes
        )
        if needs_project and not run.job.project:
            raise RelayError(Fault.NO_WORKSPACE)
        if goal.strip():
            record_goal(run, goal)
        if not run.job.question.strip():
            run.job.question = run.job.flow.name
        run.job.context = _conversation_context(run)
        run.job.template = "pipeline"
        self.prepare(run.job)
        return run

    async def plan(self, run_id: str, feedback: str = "", *, progress=None) -> Run:
        run = self.draft(run_id)
        if not run.job.controller:
            raise RelayError(Fault.NO_PLANNER)
        if feedback.strip():
            record_goal(run, feedback)
            self.store.save(run)
        serial = self.store.serial(run_id)
        prompt = await asyncio.to_thread(draft_prompt, run)
        if progress:
            progress(TurnStage.PLANNING)
        flow = await plan_graph(
            self.providers,
            run.job.controller,
            prompt,
            current=run.job.flow,
            folder=Path(run.job.project) if run.job.project else None,
        )
        if progress:
            progress(TurnStage.VALIDATING)
        self._check_draft(run_id, serial)
        self.attach(run, flow)
        run.add_line(
            ChatLine(
                role="system",
                text=f"计划 v{run.plan_version} 已生成，共 {len(flow.nodes)} 个节点。检查后点开始运行。",
            )
        )
        self.store.save(run)
        return run

    def _check_draft(self, run_id: str, serial: int):
        if asyncio.current_task().cancelling():
            raise asyncio.CancelledError
        if self.store.serial(run_id) != serial or self.store.trashed(run_id):
            raise RelayError(Fault.STALE_REPLY)

    async def consult(self, run_id: str, text: str, *, progress=None, preview=None) -> Run:
        run = self.draft(run_id)
        controller = run.job.controller
        if not controller:
            raise RelayError(Fault.NO_LEAD)
        record_goal(run, text)
        self.store.save(run)
        serial = self.store.serial(run_id)
        names = [
            name
            for name, backend in self.providers.backends.items()
            if name != "offline" and not unavailable(backend)
        ]
        plan_text = run.job.flow.model_dump_json() if run.job.flow is not None else "none"
        system = CONSULT.replace("{plan}", plan_text).replace(
            "{names}", ", ".join(names) or "none"
        )
        body = await asyncio.to_thread(draft_prompt, run)
        if progress:
            progress(TurnStage.WAITING)

        def display(partial):
            if message := preview_message(partial):
                preview(message)

        raw = await self.providers.ask(
            controller,
            system,
            body,
            seconds=180,
            preview=display if preview else None,
            folder=Path(run.job.project) if run.job.project else None,
            log=progress,
        )
        if progress:
            progress(TurnStage.POLISHING)
        self._check_draft(run_id, serial)
        message, flow = parse_consult(raw)
        actions = []
        if flow is not None:
            flow.inherit_selection(controller)
            self.attach(run, flow)
            actions = [f"计划已更新到 v{run.plan_version}"]
        run.add_line(ChatLine(role="controller", text=message, actions=actions))
        self.store.save(run)
        return run
