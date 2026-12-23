"""对话与生成计划共用的草稿上下文。只附上用户主动选择的文件。"""

import json

from pydantic_core import from_json

from ..providers import RelayError
from .blueprint import Blueprint
from .pipeline.models import structured
from .pipeline.prompts import COLLABORATION, LANGUAGE_RULE
from .sessions.models import ChatLine, Run
from .turn import checked_files

CONSULT = (
    """You are Relay's session lead agent. The run has not started yet; do only three things:
understand the goal, ask clarifying questions for critical unknowns, and give actionable suggestions. Never claim you have executed steps, modified files, or started nodes.
Output a single JSON object only:
{"message":"Reply to the user","plan":null}
If the user explicitly asks to change the current plan, or you need to provide a complete plan, replace `plan` with the full workflow graph:
{"message":"Explain what changed","plan":{"name":"Workflow name","parallel":3,"nodes":[...]}}
Node rules:
- Use at most 12 nodes, `parallel` between 1 and 4, and acyclic dependencies.
- `mode` must be `read` (analysis with native tools) or `native` (requires authorization to run code or edit the project).
- You may inspect the project and specified attachments read-only via CLI; do not modify files during this drafting stage.
- Choose providers only from the available providers listed below; leave `model` empty so the same agent inherits the current model and others use their defaults.
- Change only what the user asked to change, keeping other nodes and dependencies intact.
Current plan: {plan}
Available providers: {names}
Match length to the question. `message` supports Markdown; use fenced code blocks with language tags.
"""
    + COLLABORATION
    + "\n"
    + LANGUAGE_RULE
)


def preview_message(raw: str) -> str:
    """只预览可识别的对话正文，排除未完成的计划、协议字段和代码围栏。"""
    body = raw.lstrip()
    if body.startswith("```"):
        body = body.partition("\n")[2].lstrip()
    if not body.startswith("{"):
        return ""
    try:
        partial = from_json(body, allow_partial="trailing-strings", cache_strings=False)
    except ValueError:
        return ""
    message = partial.get("message")
    return message.lstrip()[:8000] if isinstance(message, str) else ""


def parse_consult(text: str) -> tuple[str, Blueprint | None]:
    """总控有时只回一句人话，尽量把两种输出都容错。"""
    data = structured(text)
    if not data:
        if preview_message(text):
            raise RelayError("回答的结构不完整，未保存本次回复。请重试或缩短问题")
        return text.strip()[:8000], None
    message = str(data.get("message") or "").strip()[:8000]
    flow = None
    raw = data.get("plan")
    if isinstance(raw, dict):
        try:
            flow = Blueprint.model_validate(raw)
        except ValueError:
            flow = None
    return message or "……", flow


def record_goal(run: Run, text: str):
    text = text.strip()
    if not text or len(text) > 8000:
        raise RelayError("请输入 1 到 8000 个字符")
    if not run.job.question:
        run.job.question = text
    # 服务失败或用户取消时，重试同一句话不重复写入会话。
    if run.chat and run.chat[-1].role == "user" and run.chat[-1].text == text:
        return
    run.add_line(ChatLine(role="user", text=text))


def draft_prompt(run: Run) -> str:
    """最近的对话按原顺序传递，长会话仍保留最初的目标。"""
    history = [line for line in run.chat if line.role != "system"][-12:]
    payload = {
        "initial_goal": run.job.question,
        "recent_messages": [{"role": line.role, "text": line.text} for line in history],
    }
    if run.job.files:
        payload["priority_paths"] = checked_files(run.job.project, run.job.files)
    if run.job.context:
        payload["additional_context"] = run.job.context
    return json.dumps(payload, ensure_ascii=False)
