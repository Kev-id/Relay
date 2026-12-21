"""把用户需求编译成节点图，并解析节点的交接报告。"""

import json
from pathlib import Path

from pydantic import ValidationError

from ...providers import Providers, RelayError, Target, unavailable
from ..blueprint import Blueprint
from ..sessions.models import MAX_NODES, MAX_PARALLEL, Report
from .models import structured
from .prompts import COLLABORATION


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
        "你是多 Agent 流程总控。把用户需求编译成可执行的有向无环图。\n"
        "可用服务（只能从中选择，不得虚构）："
        + json.dumps(names, ensure_ascii=False)
        + "\n规则：\n"
        "1. 用户提到的数量词要落实为多个并列节点，例如“两个 Gemini 讨论”是 2 个独立节点。\n"
        f"2. {COLLABORATION}\n"
        "3. 可先使用 CLI 自主查阅项目和指定材料，当前只分析，不改动文件。"
        "mode 只能是 read（分析）、native（需授权，运行代码或修改文件）。\n"
        "4. 需要用户拍板的关键节点设置 confirm=true，最多 2 个。\n"
        "5. 节点总数不超过 12，parallel 取 1 到 4，依赖必须无环。\n"
        f"6. 用户没有指定服务时使用 {default}。模型 ID 留空时同一 Agent 沿用当前模型，其余使用各自默认模型。\n"
        '只输出 JSON 对象，示例：{"name":"方案评估","parallel":3,"nodes":['
        '{"id":"a","name":"思路 A","target":{"provider":"'
        + default
        + '","model":""},"instruction":"分析需求并比较可选方案",'
        '"needs":[],"mode":"read","confirm":false,"when":""}]}\n'
        "id 用英文短编号，needs 填上游 id 数组，when 留空表示总是执行。"
    )
    if current is not None:
        system += (
            "\n这是已有的计划，请在它的基础上修改，保留用户没有要求改动的节点、"
            "依赖和模型，输出完整的新计划 JSON：\n" + current.model_dump_json()
        )
    if feedback:
        system += "\n用户的修改要求：" + feedback[:4000]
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
