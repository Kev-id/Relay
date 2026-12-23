"""原生事件流只发布有效交付，不泄漏工具参数。"""

import pytest

from relay.core.drafts import parse_consult, preview_message
from relay.providers import RelayError
from relay.providers.events import EventStream


@pytest.mark.parametrize("kind", ["codex", "claude", "opencode"])
def test_no_incomplete_stream_may_commit(kind):
    stream = EventStream(kind)
    with pytest.raises(RelayError):
        stream.result()
    stream.receive({"type": "error", "error": {"data": {"message": "额度不足"}}})
    with pytest.raises(RelayError, match="额度不足"):
        stream.result()


def test_opencode_collects_tokens_and_reports_only_last_turn():
    tokens, log = [], []
    stream = EventStream("opencode", tokens.append, log.append)
    for tag, part in [
        ("step_start", {}),
        ("tool_use", {"tool": "read", "input": "private data"}),
        ("text", {"text": "draft"}),
        ("step_finish", {"reason": "tool-calls", "tokens": {"input": 10, "output": 2}}),
        ("step_start", {}),
        ("text", {"text": "done"}),
        ("step_finish", {"reason": "stop", "tokens": {"input": 5, "output": 2}}),
    ]:
        stream.receive({"type": tag, "part": part})
    assert stream.result() == "done" and sum(tokens) == 19
    assert log == ["opencode · using read"]


def test_claude_tools_are_not_part_of_the_answer():
    log, preview = [], []
    stream = EventStream("claude", log=log.append, preview=preview.append)
    stream.receive(
        {
            "type": "assistant",
            "message": {
                "content": [
                    {"type": "tool_use", "name": "Bash", "input": "secret"},
                    {"type": "text", "text": "progress"},
                ]
            },
        }
    )
    stream.receive({"type": "result", "subtype": "success", "result": "done"})
    assert log == ["claude · using Bash"]
    assert preview == ["progress", "done"] and stream.result() == "done"


def test_preview_cannot_leak_plan_or_render_partial_json_as_final_message():
    raw = '{"message":"首行\\n下一行\\u4e2d'
    assert preview_message("```json\n" + raw) == "首行\n下一行中"
    assert preview_message('{"plan":{"message":"隐藏"}}') == ""
    assert preview_message('{"message": {"nested": "secret"}}') == ""
    assert preview_message('{"message":"尚未解码\\u4e') in ("", "尚未解码")
    with pytest.raises(RelayError):
        parse_consult(raw)
    assert parse_consult("普通文本") == ("普通文本", None)
