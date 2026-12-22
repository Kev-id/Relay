"""只修改调用方传入的工作流快照。何时提交与启动由调度器决定。"""

import time

from ...providers import Providers, RelayError, Target
from ..blueprint import Blueprint
from ..recovery import omit_failed
from ..sessions.models import MAX_PARALLEL, Run


def remove_node(run: Run, node_id: str) -> None:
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


def replace_failed_target(run: Run, node_id: str, target: Target, providers: Providers) -> None:
    """只替换失效服务，保持角色指令、依赖、写入范围和其他分支原样。"""
    if not run.job.flow or run.status not in {"failed", "cancelled"}:
        raise RelayError("只能为失败或已停止的工作流更换模型")
    step = run.steps.get(node_id)
    node = next((n for n in run.job.flow.nodes if n.id == node_id), None)
    if not node or not step or step.state not in {"failed", "cancelled"}:
        raise RelayError("该节点无需重试，请刷新")
    backend = providers.resolve(target)
    run.plans = [*run.plans, run.job.flow.model_copy(deep=True)][-12:]
    node.target = target.model_copy(
        update={
            "instruction": node.target.instruction,
            "model": target.model or backend.model,
        }
    )
    run.plan_version += 1


def transition(run: Run, action: str, feedback: str, node: str) -> None:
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
        return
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
