"""只读并行任务允许人明确放弃一条失败分支，再用其余已有结果汇总。"""

import time

from ..providers import RelayError
from .sessions.models import ChatLine, Run, Step

OMITTED = "用户选择不采用失败分支"


def omittable(run: Run, key: str) -> tuple[str, ...]:
    flow = run.job.flow
    failed = run.steps.get(key)
    if not flow or run.status != "failed" or not failed or failed.state != "failed":
        return ()
    if any(node.mode != "read" for node in flow.nodes):
        return ()
    # 仅在后续确有其他已完成选项时允许继续。没有上游材料的复核不能空跑。
    omitted = [key]
    merge = False
    for layer in flow.layers():
        for node in layer:
            if node.id in run.steps or not set(node.needs).intersection(omitted):
                continue
            others = [dep for dep in node.needs if dep not in omitted]
            if not others or all(
                run.steps.get(dep) and run.steps[dep].state == "skipped" for dep in others
            ):
                omitted.append(node.id)
            elif any(
                (step := run.steps.get(dep))
                and step.state == "completed"
                and (step.text.strip() or step.report.model_dump(exclude_defaults=True))
                for dep in others
            ):
                merge = True
    return tuple(omitted) if merge else ()


def omit_failed(run: Run, key: str):
    keys = omittable(run, key)
    if not keys:
        raise RelayError("只能略过有其他已完成结果可用的只读失败分支")
    nodes = {node.id: node for node in run.job.flow.nodes}
    failed = run.steps.pop(key)
    run.previous.setdefault(key, []).append(failed)
    now = time.time()
    for name in keys:
        node = nodes[name]
        run.steps[name] = Step(
            title=node.name,
            source=node.target.provider,
            state="skipped",
            finished=now,
            reason=OMITTED,
            origin="controller" if name in run.spawned else "plan",
        )
    run.add_line(
        ChatLine(
            role="system",
            text="已略过失败分支 · "
            + "、".join(nodes[name].name for name in keys)
            + "。汇总仅使用其余结果。",
        )
    )
