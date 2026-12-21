"""从本地运行快照提取短复盘。计数来自调度记录，评价来自节点自述。"""

from .blueprint import ReviewTrigger
from .progress import Progress
from .sessions.models import Run


def _short(text: str, limit: int = 180) -> str:
    line = " ".join(text.split())
    return line if len(line) <= limit else line[:limit] + "…"


def retrospective(run: Run) -> str:
    flow = run.job.flow
    if not flow:
        return ""
    progress = Progress.of(run)
    steps = run.steps
    completed = [steps[key] for key in progress.finished]
    # 授权请求也保存在 previous，不能把它们算作模型执行或重试。
    previous = [s for history in run.previous.values() for s in history]
    gates = sum(
        s.reason == "原生执行确认" and s.state != "skipped"
        for s in [*previous, *steps.values()]
    )
    seconds = round(sum(max(0, (s.finished or s.started) - s.started) for s in completed))
    skipped = f"　·　跳过或关闭 {len(progress.skipped)} 个" if progress.skipped else ""
    lines = [
        "## 协作复盘",
        "",
        f"完成 **{len(completed)} / {len(flow.nodes)}** 个节点{skipped}　·　"
        f"总控唤醒 {run.wakes} 次　·　原生授权请求 {gates} 次",
        "",
        f"当前成功节点累计用时 {seconds // 60} 分 {seconds % 60} 秒（并行分别计时）"
        f"　·　含历史尝试已报告 {run.tokens:,} tokens",
    ]
    finals = [steps[key] for key in progress.final_outputs]
    if finals:
        lines.extend(["", "### 最终取舍", ""])
        for step in finals[:3]:
            lines.append(f"**{step.title}**　{_short(step.report.summary or step.text)}")
            lines.extend(f"- {_short(value)}" for value in step.report.decisions[:3])
            lines.append("")
    issues = []
    seen = set()
    # 先看终审与下游复核。相同主张在不同节点可能有相反结论，保留来源。
    for step in reversed(completed):
        for check in step.report.checks:
            if check.status != "支持" and check.describe() not in seen:
                seen.add(check.describe())
                issues.append(f"- **{step.title}**　{check.describe()}")
    if issues:
        lines.extend(["", "### 反例与待核项 · 各阶段记录，可能已处理", "", *issues[:6]])
        if len(issues) > 6:
            lines.append(f"\n另有 {len(issues) - 6} 项，详见各节点汇报。")
    elif completed:
        sources = [s for s in finals if s.report.risks] or list(reversed(completed))
        risks = []
        for step in sources:
            for value in step.report.risks:
                if value.strip() and value not in seen:
                    seen.add(value)
                    risks.append(f"- **{step.title}**　{_short(value)}")
        if risks:
            lines.extend(["", "### 节点提示的风险", "", *risks[:5]])
    responses = [
        steps[n.id] for n in flow.nodes if isinstance(n.when, ReviewTrigger) and n.id in steps
    ]
    if responses:
        lines.extend(["", "### 质疑与回应", ""])
        for step in responses:
            if step.state == "completed":
                note = _short(step.report.summary or step.text)
            elif step.state == "skipped":
                note = step.reason or "已跳过"
            else:
                note = "尚无完成的回应"
            lines.append(f"- **{step.title}**　{note}")
    lines.extend(["", "以上结论来自 Agent 汇报。复盘只整理本地记录，未重新验证证据。"])
    return "\n".join(lines)
