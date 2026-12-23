"""把用户需求编译成节点图，并解析节点的交接报告。"""

import json
from pathlib import Path

from pydantic import ValidationError

from ...providers import Providers, RelayError, Target, unavailable
from ..blueprint import Blueprint
from ..sessions.models import MAX_NODES, MAX_PARALLEL, Report
from .models import structured
from .prompts import COLLABORATION, LANGUAGE_RULE


def split_report(text: str) -> tuple[str, Report]:
    """分离正文与给总控的汇报；格式不对时退化为截断摘要。"""
    # 引用的交接示例不能提前触发下游执行。只接收末尾的报告。
    body, marker, tail = text.rstrip().rpartition("<report>")
    payload, end, suffix = tail.partition("</report>")
    if not marker or not end or suffix.strip() not in {"", "```"}:
        return text, Report(summary=text.strip()[:400])
    if suffix.strip():
        before_fence, _, fence = body.rstrip().rpartition("\n")
        if not fence.lstrip().startswith("```"):
            return text, Report(summary=text.strip()[:400])
        body = before_fence
    try:
        report = Report.model_validate(json.loads(payload))
    except (ValueError, ValidationError):
        report = Report(summary=body.strip()[:400])
    return body.strip(), report


async def plan_graph(
    providers: Providers,
    target: Target,
    goal: str,
    current: Blueprint | None = None,
    feedback: str = "",
    folder: Path | None = None,
) -> Blueprint:
    names = [
        name
        for name, backend in providers.backends.items()
        if name != "offline" and not unavailable(backend)
    ]
    if not names:
        raise RelayError("没有可用的模型服务，请先在「模型」里配置并测试连接")
    default = target.provider if target.provider in names else names[0]
    system = (
        "You are Relay's multi-agent workflow planner. Compile the user's request into an "
        "executable directed acyclic graph (DAG).\n"
        "Available providers (choose only from this list; never invent names): "
        + json.dumps(names, ensure_ascii=False)
        + "\nRules:\n"
        "1. Turn explicit counts in the user's request into separate parallel nodes "
        '(e.g., "two Gemini agents discuss" -> 2 independent nodes).\n'
        f"2. {COLLABORATION}\n"
        "3. You may use CLI tools to inspect the project and specified materials read-only; "
        "do not modify files while planning. "
        "`mode` must be `read` (analysis) or `native` (requires user approval to run code or "
        "edit files).\n"
        "4. Set `confirm: true` on key decision points requiring user sign-off (at most 2).\n"
        "5. Use at most 12 nodes, `parallel` between 1 and 4, and acyclic dependencies.\n"
        f"6. Default to `{default}` when the user does not specify a provider. Leave `model` "
        "empty so the same agent inherits the current model and others use their defaults.\n"
        'Output a single JSON object only, for example: {"name":"Option Evaluation","parallel":3,"nodes":['
        '{"id":"a","name":"Option A","target":{"provider":"'
        + default
        + '","model":""},"instruction":"Analyze requirements and compare options",'
        '"needs":[],"mode":"read","confirm":false,"when":""}]}\n'
        "Use short ASCII alphanumeric IDs for `id`, upstream IDs in `needs`, and empty `when` "
        "to always run.\n" + LANGUAGE_RULE
    )
    if current is not None:
        system += (
            "\nExisting plan to modify—preserve nodes, dependencies, and models the user did "
            "not ask to change, and output the complete updated plan JSON:\n"
            + current.model_dump_json()
        )
    if feedback:
        system += "\nUser revision request: " + feedback[:4000]
    raw = await providers.ask(target, system, goal, folder=folder)
    try:
        plan = Blueprint.model_validate(structured(raw))
    except ValidationError as exc:
        raise RelayError("总控没有返回有效的流程图，请重试或手动编辑") from exc
    if len(plan.nodes) > MAX_NODES:
        raise RelayError(f"总控生成了 {len(plan.nodes)} 个节点，超过 {MAX_NODES} 个上限")
    plan.parallel = min(plan.parallel, MAX_PARALLEL)
    for node in plan.nodes:
        if node.target.provider not in names:
            raise RelayError(f"总控使用了不可用的服务 {node.target.provider}，请重试")
    plan.inherit_selection(target)
    return plan
