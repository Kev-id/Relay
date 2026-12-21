"""负责启动、暂停与回收。所有状态转换在同一个事件循环内完成。"""

import asyncio
import time
from pathlib import Path

from ..legacy.workflow import Workflow
from ..providers import Providers, RelayError, Target, unavailable
from .blueprint import Blueprint
from .drafts import CONSULT, draft_prompt, parse_consult, preview_message, record_goal
from .pipeline import Pipeline, plan_graph
from .pipeline.reply import Reply
from .recovery import omit_failed
from .sessions.models import (
    MAX_NODES,
    MAX_PARALLEL,
    MAX_WAKES,
    ChatLine,
    Job,
    Run,
    RunStore,
    Supervision,
)
from .team.models import Team
from .team.service import Teams
from .turn import Selection, checked_files
from .workspace import Workspace


def describe(exc: Exception) -> str:
    if isinstance(exc, ExceptionGroup):
        return "；".join(describe(e) for e in exc.exceptions)
    return str(exc) if isinstance(exc, RelayError) else "调度失败，请核对本地运行环境"


class Runtime:
    def __init__(self, store: RunStore, providers: Providers):
        self.store = store
        self.providers = providers
        self.active: dict[str, asyncio.Task] = {}
        self.pool = asyncio.Semaphore(6)
        self.locks: dict[str, asyncio.Lock] = {}
        self.pipelines: dict[str, Pipeline] = {}
        self.replies: dict[str, Reply] = {}
        self.live: dict[str, Run] = {}
        self.teams = Teams(self)

    def project_lock(self, project: str) -> asyncio.Lock:
        """同一项目内的原生执行与写盘互斥，不同项目互不影响。"""
        key = str(Path(project).resolve()) if project else ""
        lock = self.locks.get(key)
        if lock is None:
            lock = self.locks[key] = asyncio.Lock()
        return lock

    def prepare(self, job: Job):
        """校验节点、补齐默认模型。启动前和草稿出方案时共用。"""
        if job.flow:
            if len(job.flow.nodes) > MAX_NODES:
                raise RelayError(f"节点不能超过 {MAX_NODES} 个，请精简流程")
            job.flow.parallel = min(job.flow.parallel, MAX_PARALLEL)
            for node in job.flow.nodes:
                backend = self.providers.resolve(node.target)
                node.target.model = node.target.model or backend.model
        if job.controller:
            backend = self.providers.resolve(job.controller)
            job.controller.model = job.controller.model or backend.model
        for target in job.roles.values():
            backend = self.providers.resolve(target)
            target.model = target.model or backend.model

    def start(self, job: Job) -> Run:
        self.prepare(job)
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
        """创建一个草稿会话：可以先聊天、选模型，之后绑定工作区再开始。"""
        root = ""
        if project:
            path = Path(project).expanduser()
            if not path.is_dir():
                raise RelayError("工作区文件夹不存在或不可访问")
            root = str(Workspace(path).root)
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
            raise RelayError("没有可复用的会话")
        job = original.job.model_copy(deep=True, update={"template": "draft"})
        if original.draft:
            turns = [line.text for line in original.chat if line.role == "user"]
            job.context = "\n".join([job.context, *turns[1:]])[-60000:]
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
        root = Path(project).expanduser()
        if not root.is_dir():
            raise RelayError("工作区文件夹不存在或不可访问")
        resolved = str(Workspace(root).root)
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
            raise RelayError("找不到这个会话，可能已被删除")
        if run.team or self.store.trashed(run_id):
            raise RelayError("自由协作或已删除的会话不能作为普通工作流编辑")
        if not run.draft:
            raise RelayError("这个会话已经开始运行，计划不能直接改；可以跟总控说")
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

    def edit_plan(self, run_id: str, flow: Blueprint) -> Run:
        run = self.draft(run_id)
        if run.steps:
            raise RelayError("已经有节点开始运行，计划不能再直接改")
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
            raise RelayError("工作区已改变，请撤回并检查附件后再发送")
        files = checked_files(choice.project, choice.files)
        target = choice.target.model_copy() if choice.target else None
        if target:
            backend = self.providers.resolve(target)
            target.model = target.model or backend.model
        if run.job.controller != target or run.job.files != files:
            run.job.controller, run.job.files = target, files
            self.store.save(run)

    def begin(self, run_id: str, goal: str = "") -> Run:
        run = self.store.get(run_id)
        if not run:
            raise RelayError("找不到这个会话，可能已被删除")
        if not run.draft:
            raise RelayError("这个会话已经开始运行")
        if not run.job.flow:
            raise RelayError("先生成或选择一个计划，再开始运行")
        needs_project = bool(run.job.files) or any(
            node.mode == "native" for node in run.job.flow.nodes
        )
        if needs_project and not run.job.project:
            raise RelayError("先绑定工作区，再开始运行")
        if goal.strip():
            record_goal(run, goal)
        if not run.job.question.strip():
            run.job.question = run.job.flow.name
        # 运行节点也需要知道首条消息之后用户补充的约束。
        turns = [line.text for line in run.chat if line.role == "user"]
        if len(turns) > 1:
            run.job.context = "\n".join([run.job.context, *turns[1:]])[-60000:]
        run.job.template = "pipeline"
        self.prepare(run.job)
        self.launch(run)
        return run

    async def plan(self, run_id: str, feedback: str = "", *, progress=None) -> Run:
        run = self.draft(run_id)
        if not run.job.controller:
            raise RelayError("这个会话没有配置总控，不能生成计划")
        if feedback.strip():
            record_goal(run, feedback)
            self.store.save(run)
        serial = self.store.serial(run_id)
        prompt = await asyncio.to_thread(draft_prompt, run)
        if progress:
            progress("等待方案")
        flow = await plan_graph(
            self.providers,
            run.job.controller,
            prompt,
            current=run.job.flow,
            folder=Path(run.job.project) if run.job.project else None,
        )
        if progress:
            progress("校验方案")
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
        if self.store.serial(run_id) != serial:
            raise RelayError("会话已被修改或删除，未用较早的回复覆盖它")

    async def consult(self, run_id: str, text: str, *, progress=None, preview=None) -> Run:
        run = self.draft(run_id)
        controller = run.job.controller
        if not controller:
            raise RelayError("这个会话没有配置总控，不能对话")
        record_goal(run, text)
        self.store.save(run)
        serial = self.store.serial(run_id)
        names = [
            name
            for name, backend in self.providers.backends.items()
            if name != "offline" and not unavailable(backend)
        ]
        plan_text = run.job.flow.model_dump_json() if run.job.flow is not None else "无"
        system = CONSULT.replace("{plan}", plan_text).replace(
            "{names}", "、".join(names) or "无"
        )
        body = await asyncio.to_thread(draft_prompt, run)
        if progress:
            progress("等待响应")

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
            progress("整理回复")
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

    def project_busy(self, project: str) -> bool:
        if not project:
            return False
        root = Path(project).resolve()
        if self.project_lock(project).locked():
            return True
        for run in (*self.live.values(), *self.teams.live.values()):
            if run.job.project:
                other = Path(run.job.project).resolve()
                if root.is_relative_to(other) or other.is_relative_to(root):
                    return True
        return False

    def launch(self, run: Run):
        if run.id in self.active:
            raise RelayError("任务正在运行")
        if len(self.active) >= 3:
            raise RelayError("已有 3 个运行中的任务，请等待其中一个结束")
        if self.project_busy(run.job.project):
            raise RelayError("这个项目已有运行中的任务，请等待它结束或先停止")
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
            self.active.pop(run.id, None)
            self.live.pop(run.id, None)
            run.native_grant = ""
            if reply := self.replies.get(run.id):
                reply.resolve(run.error or "本次运行已结束，追问未获回复")
            self.store.save(run)

    async def ask_supervisor(self, run_id: str, text: str, progress) -> Run:
        """工作流仍可执行其他节点。调用方等待的是这条插话对应的回复。"""
        # 必须在登记新回执之前等旧调度器落库，否则旧任务的 finally 会误唤醒它。
        if (live := self.live.get(run_id)) and live.status != "running":
            if task := self.active.get(run_id):
                await asyncio.shield(task)
        if run_id in self.replies:
            raise RelayError("上一条总控回复尚未结束")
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
            progress("已交给总控")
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
            raise RelayError("找不到这次运行，可能已被删除")
        if run.draft:
            return await self.consult(run_id, text)
        if not run.job.flow:
            raise RelayError("旧版任务不支持对话，请新建任务")
        if not run.job.controller:
            raise RelayError("这次运行没有配置总控，不能对话；请在新建任务时选择总控模型")
        if run.wakes >= run.job.wake_limit:
            raise RelayError(f"总控唤醒已达 {run.job.wake_limit} 次上限，请新建任务继续")
        text = text.strip()
        if not text or len(text) > 8000:
            raise RelayError("请输入 1 到 8000 个字符")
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
        raise RelayError("当前状态不能发送消息")

    async def change(
        self, run: Run | str, action: str, feedback: str = "", node: str = ""
    ) -> Run:
        run_id = run if isinstance(run, str) else run.id
        current = self.store.get(run_id)
        if not current:
            raise RelayError("找不到这次运行，可能已被删除")
        run = current
        if action == "cancel":
            if run.status == "running":
                task = self.active.get(run.id)
                if task:
                    if not task.cancelling():
                        task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
                    # 尚未获得首次调度的任务不会进入 execute 的 finally。
                    if self.active.get(run.id) is task:
                        self.active.pop(run.id)
                        self.live.pop(run.id, None)
                        run.interrupt("已取消")
                        self.store.save(run)
                    return self.store.get(run.id) or run
            if run.status == "waiting":
                run.interrupt("已放弃等待中的任务，保留已完成的步骤。")
                self.store.save(run)
                return run
        if run.job.flow:
            if action == "remove":
                return self.remove_node(run, node)
            return self.transition(run, action, feedback, node)
        if action == "approve" and run.status == "waiting":
            run.approved = time.time()
        elif action == "revise" and run.status == "waiting":
            if run.job.template == "demo" or run.feedback or not feedback.strip():
                raise RelayError("真实任务支持一次带意见的退回")
            run.feedback = feedback.strip()
            for name in ("plan", "spec"):
                if name in run.steps:
                    run.steps["first_" + name] = run.steps.pop(name)
        elif action == "retry" and run.status in {"failed", "cancelled"}:
            for target in run.job.roles.values():
                self.providers.resolve(target)
            # 同一份错误公式重算必定失败。保留旧定义，退回生成步骤并重新确认。
            if "experiment" in run.steps and run.steps["experiment"].state == "failed":
                run.steps["invalid_spec"] = run.steps.pop("spec")
                run.steps["invalid_experiment"] = run.steps.pop("experiment")
                run.approved = None
        else:
            raise RelayError("操作与当前任务状态不符，请刷新后重试")
        self.launch(run)
        return run

    def remove_node(self, run: Run, node_id: str) -> Run:
        """撤销总控新增但尚未运行的节点。"""
        if run.status == "running":
            raise RelayError("请先停止运行，再移除新增节点")
        if node_id not in run.spawned:
            raise RelayError("只能移除总控新增的节点")
        if node_id in run.steps:
            raise RelayError("节点已经开始运行，不能移除；可以撤销本次运行")
        flow = run.job.flow
        nodes = [item for item in flow.nodes if item.id != node_id]
        if any(node_id in item.needs for item in nodes):
            raise RelayError("已有节点依赖它，不能移除")
        run.job.flow = Blueprint(
            name=flow.name,
            nodes=nodes,
            parallel=min(flow.parallel, MAX_PARALLEL),
        )
        run.spawned.remove(node_id)
        run.plan_version += 1
        self.store.save(run)
        return run

    def retry_with(self, run_id: str, node_id: str, target: Target) -> Run:
        """只替换失效服务，保持角色指令、依赖、写入范围和其他分支原样。"""
        run = self.store.get(run_id)
        if not run or not run.job.flow or run.status not in {"failed", "cancelled"}:
            raise RelayError("只能为失败或已停止的工作流更换模型")
        step = run.steps.get(node_id)
        node = next((n for n in run.job.flow.nodes if n.id == node_id), None)
        if not node or not step or step.state not in {"failed", "cancelled"}:
            raise RelayError("该节点无需重试，请刷新")
        backend = self.providers.resolve(target)
        run.plans = [*run.plans, run.job.flow.model_copy(deep=True)][-12:]
        node.target = target.model_copy(
            update={
                "instruction": node.target.instruction,
                "model": target.model or backend.model,
            }
        )
        run.plan_version += 1
        return self.transition(run, "retry", "", node_id)

    def transition(self, run: Run, action: str, feedback: str, node: str) -> Run:
        if run.status == "running":
            raise RelayError("请先停止运行")

        def archive(key):
            if key in run.steps:
                run.previous.setdefault(key, []).append(run.steps.pop(key))

        step = run.steps.get(node)
        gate = bool(step and step.state == "waiting" and step.reason == "原生执行确认")
        if gate:
            if action == "approve":
                run.native_grant = node
                archive(node)
            elif action == "skip":
                archive(node)
                run.steps[node] = step.model_copy(
                    update={"state": "skipped", "changes": [], "text": "", "question": ""}
                )
            else:
                raise RelayError("请先确认或跳过原生执行")
            self.launch(run)
            return run
        if action == "omit":
            omit_failed(run, node)
        elif action == "retry" and run.status in {"failed", "cancelled"}:
            if node and (not step or step.state not in {"failed", "cancelled"}):
                raise RelayError("该节点无需重试，请刷新")
            for key, item in list(run.steps.items()):
                if item.state in {"failed", "cancelled"} and (not node or node == key):
                    archive(key)
        elif step and step.state == "waiting" and action in {"approve", "skip"}:
            if action == "skip":
                archive(node)
                run.steps[node] = step.model_copy(
                    update={"state": "skipped", "question": "", "tokens": 0}
                )
            elif step.question:
                raise RelayError("请先回答节点的问题")
            else:
                step.state = "completed"
                step.log.append(time.strftime("%H:%M:%S") + "  用户已确认")
        elif step and action == "revise" and feedback.strip():
            old = run.notes.get(node, "")
            run.notes[node] = "\n".join(filter(None, (old, feedback.strip())))[-8000:]
            archive(node)
            for other in run.job.flow.nodes:
                if any(parent.id == node for parent in run.job.flow.ancestors(other)):
                    archive(other.id)
        else:
            raise RelayError("操作与节点状态不符")
        self.launch(run)
        return run

    async def shutdown(self):
        await self.teams.shutdown()
        tasks = list(self.active.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
