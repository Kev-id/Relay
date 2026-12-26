"""Extract progress, usage, and final replies from structured CLI events.

Never execute tool calls or log their arguments.
"""

import re

from ..errors import Fault
from .base import QuotaExceeded, RelayError, nonempty

_QUOTA = re.compile(
    r"insufficient_quota|(?:exceeded (?:your )?(?:current )?|out of )(?:usage limit|quota|credits)"
    r"|(?:hit|reached) (?:your |the )?(?:usage limit|quota)"
    r"|quota (?:has been |is )?(?:exceeded|exhausted|depleted)"
    r"|(?:用量|额度|配额)已(?:用完|耗尽|超出|达上限)",
    re.IGNORECASE,
)


def check_quota(kind: str, diagnostic: str) -> None:
    """Check only failure events and exit diagnostics for quota errors.

    A successful reply may discuss quotas without indicating a failure.
    """
    if _QUOTA.search(diagnostic):
        raise QuotaExceeded(kind)


class EventStream:
    def __init__(self, kind, usage=None, log=None, preview=None):
        self.kind = kind
        self.usage = usage
        self.log = log
        self.preview = preview
        self.message = ""
        self.error = ""
        self.completed = False

    def _text(self, value):
        self.message = value or ""
        if self.preview and self.message:
            self.preview(self.message)

    def _tokens(self, data):
        if self.usage and data:
            self.usage(
                sum(
                    int(data.get(k) or 0)
                    for k in ("input_tokens", "output_tokens", "input", "output")
                )
            )

    def _tool(self, name):
        if self.log and name:
            self.log(f"{self.kind} · using {str(name)[:80]}")

    def receive(self, event):
        if not isinstance(event, dict):
            raise RelayError(Fault.INVALID_EVENT, self.kind)
        tag = event.get("type")
        if tag in {"error", "turn.failed"}:
            detail = event.get("error") or event.get("message")
            if isinstance(detail, dict):
                detail = (
                    (detail.get("data") or {}).get("message")
                    or detail.get("message")
                    or detail.get("name")
                )
            self.error = str(detail or "Execution failed")[:240]
            return
        if self.kind == "codex":
            item = event.get("item") or {}
            if tag == "item.started" and item.get("type") not in {"reasoning", "agent_message"}:
                self._tool(item.get("type"))
            elif tag == "item.completed" and item.get("type") == "agent_message":
                self._text(item.get("text"))
            elif tag == "turn.completed":
                self.completed = True
                self.error = ""  # Codex can finish successfully after reconnecting.
                self._tokens(event.get("usage"))
        elif self.kind == "claude":
            if tag == "assistant":
                for block in event.get("message", {}).get("content", []):
                    if block.get("type") == "tool_use":
                        self._tool(block.get("name"))
                    elif block.get("type") == "text":
                        self._text(block.get("text"))
            if tag == "result" or "result" in event:
                if event.get("is_error") or event.get("subtype") != "success":
                    self.error = str(
                        event.get("result") or event.get("error") or "Execution failed"
                    )[:240]
                else:
                    self.completed = True
                    self._text(event.get("result"))
                    self._tokens(event.get("usage"))
        elif self.kind == "opencode":
            part = event.get("part") or {}
            if tag == "step_start":
                self.completed = False
                self.message = ""
            elif tag == "tool_use":
                self._tool(part.get("tool"))
            elif tag == "text":
                self._text(self.message + (part.get("text") or ""))
            elif tag == "step_finish":
                self._tokens(part.get("tokens"))
                self.completed = part.get("reason") == "stop"

    def result(self):
        if self.error:
            check_quota(self.kind, self.error)
            raise RelayError(Fault.CLI_FAILED, self.kind, self.error)
        if not self.completed:
            raise RelayError(Fault.INCOMPLETE_STREAM, self.kind)
        return nonempty(self.message)
