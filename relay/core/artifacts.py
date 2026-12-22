"""将运行记录与可复算文件打包到内存，不写用户项目目录。"""

import io
import json
import time
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from ..legacy import experiment
from ..legacy.workflow import get_spec
from .results import report_markdown
from .sessions.models import Run


def bundle(run: Run) -> bytes:
    data = io.BytesIO()
    with ZipFile(data, "w", compression=ZIP_DEFLATED) as archive:
        archive.writestr("run.json", run.model_dump_json(indent=2))
        archive.writestr("question.txt", run.job.question)
        if run.job.attachment:
            archive.writestr("attachment.txt", run.job.attachment)
        records = [
            "# AI usage log",
            "",
            "Local trace for verification. Review before sharing.",
            "",
        ]
        for name, step in run.steps.items():
            if step.text:
                archive.writestr(f"steps/{name}.md", step.text)
            if step.source != "Python":
                records.extend(
                    [
                        f"## {step.title} · {step.source}",
                        "",
                        step.prompt,
                        "",
                        step.context,
                        "",
                        step.text or step.error,
                        "",
                    ]
                )
        archive.writestr("usage.md", "\n".join(records))
        if run.chat:
            lines = ["# 总控对话", ""]
            for line in run.chat:
                stamp = time.strftime("%Y-%m-%d %H:%M", time.localtime(line.created))
                marker = " · 已停止" if line.stopped else ""
                lines.extend([f"## {line.role} · {stamp}{marker}", "", line.text, ""])
                for action in line.actions:
                    lines.append(f"- {action}")
                lines.append("")
            archive.writestr("chat.md", "\n".join(lines))
        if run.checkpoint:
            archive.writestr("checkpoint.txt", run.checkpoint)
        if run.job.flow:
            archive.writestr("report.md", report_markdown(run))
            archive.writestr("workflow.json", run.job.flow.model_dump_json(indent=2))
            for key, step in run.steps.items():
                for index, change in enumerate(step.changes, start=1):
                    archive.writestr(f"changes/{key}/{index}.diff", change.diff())
        elif "final" in run.steps and run.steps["final"].state == "completed":
            archive.writestr("paper.md", run.steps["final"].text)
        if (
            not run.job.flow
            and "experiment" in run.steps
            and run.steps["experiment"].state == "completed"
        ):
            spec = get_spec(run.steps["spec"].text)
            summary, rows = experiment.solve(spec)
            csv_text = io.StringIO()
            experiment.write_csv(csv_text, rows)
            archive.writestr("results.csv", csv_text.getvalue().encode("utf-8-sig"))
            archive.writestr(
                "experiment.py", Path(experiment.__file__).with_suffix(".py").read_bytes()
            )
            archive.writestr("experiment.json", json.dumps(spec, ensure_ascii=False, indent=2))
            archive.writestr("results.json", json.dumps(summary, indent=2))
        if run.job.template == "demo":
            archive.writestr(
                "DEMO.txt", "离线练习。角色文案和论文为预置样例，实验值由程序计算。"
            )
    return data.getvalue()
