"""对话与生成计划共用的草稿上下文。只附上用户主动选择的文件。"""

import json

from pydantic_core import from_json

from ..providers import RelayError
from .blueprint import Blueprint
from .pipeline.models import structured
from .pipeline.prompts import COLLABORATION
from .sessions.models import ChatLine, Run
from .turn import checked_files

CONSULT = (
    """你是 Relay 的会话总控。用户还没有开始运行，你只做三件事：
理解目标、问清关键信息、给出可执行建议。不要声称已经执行、改过文件或启动节点。
只输出一个 JSON 对象：
{"message":"给用户的回复","plan":null}
如果用户明确要求修改当前计划，或你需要给出一份完整计划，把 plan 换成完整的流程图：
{"message":"说明改了什么","plan":{"name":"流程名","parallel":3,"nodes":[...]}}
节点规则：
- 节点不超过 12 个；parallel 取 1 到 4；依赖必须无环。
- mode 只能是 read（用原生工具分析）、native（需授权，运行代码或改项目）。
- 可通过 CLI 自主查阅项目和指定附件，当前对话阶段不改动文件。
- 服务只能从给出的可用服务里选择；模型留空时同一 Agent 沿用当前模型，其余使用各自默认模型。
- 只改用户要求的部分，保留其他节点和依赖。
当前计划：{plan}
可用服务：{names}
默认用中文，按问题需要控制篇幅。message 支持 Markdown，代码用围栏并标明语言。
"""
    + COLLABORATION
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
        "最初目标": run.job.question,
        "最近对话": [{"role": line.role, "text": line.text} for line in history],
    }
    if run.job.files:
        payload["优先查阅的项目路径"] = checked_files(run.job.project, run.job.files)
    if run.job.context:
        payload["补充要求"] = run.job.context
    return json.dumps(payload, ensure_ascii=False)
