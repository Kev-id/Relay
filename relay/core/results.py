"""只整理可见输出，避免将底层请求、附件原文和文件快照混入交付报告。"""

from dataclasses import dataclass

from .recovery import OMITTED
from .retrospective import retrospective
from .sessions.models import Run, Step


@dataclass(frozen=True)
class Output:
    key: str
    step: Step
    previous: bool = False

    @property
    def name(self):
        suffix = f" · 历史第 {self.step.attempt} 次" if self.previous else ""
        return self.step.title + suffix

    @property
    def text(self):
        return self.step.text or self.step.error or self.step.report.summary


def outputs(run: Run) -> list[Output]:
    """当前成果按依赖次序排列，便于优先对照同一层的并行答案。"""
    order = (
        [n.id for group in run.job.flow.layers() for n in group]
        if run.job.flow
        else list(run.steps)
    )
    current = [Output(k, run.steps[k]) for k in order if k in run.steps]
    earlier = [
        Output(k, s, True)
        for k in order
        for s in reversed(run.previous.get(k, []))
        if s.text or s.error
    ]
    return [item for item in current + earlier if item.text]


def blind_candidates(run: Run, entries: list[Output]) -> list[Output]:
    """优先取第一批可横向比较的回答。排除复跑历史、未完成的输出和后续汇总。"""
    if not run.job.flow:
        return []
    ready = {
        entry.key: entry
        for entry in entries
        if not entry.previous and entry.step.state == "completed" and entry.step.text.strip()
    }
    for layer in run.job.flow.layers():
        candidates = [ready[node.id] for node in layer if node.id in ready]
        if len(candidates) >= 2:
            return candidates
    return []


def report_markdown(run: Run) -> str:
    """按当前版本输出可阅读的 Markdown，只包含有输出的节点。"""
    title = run.job.flow.name if run.job.flow else "任务记录"
    lines = [f"# {title}", "", run.job.question, ""]
    missing = [s.title for s in run.steps.values() if s.reason == OMITTED]
    if missing:
        lines.extend(["**未参与汇总的分支**　" + "、".join(missing), ""])
    if run.job.flow and len(run.job.flow.nodes) > 1:
        lines.extend([retrospective(run), ""])
    states = {
        "failed": "失败",
        "running": "进行中",
        "cancelled": "已停止",
        "waiting": "待确认",
        "skipped": "已跳过",
        "closed": "已关闭",
        "completed": "完成",
    }
    for item in outputs(run):
        if item.previous:
            continue
        step = item.step
        lines.extend(
            [f"## {step.title}", "", f"{step.source} · {states[step.state]}", "", item.text, ""]
        )
        if step.report.checks:
            lines.extend(["### 核查记录 · Agent 提供", ""])
            lines.extend(f"- {check.describe()}" for check in step.report.checks)
            lines.append("")
        if step.report.risks:
            lines.extend(["### 待核实", "", *[f"- {risk}" for risk in step.report.risks], ""])
    return "\n".join(lines)
