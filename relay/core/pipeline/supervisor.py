"""运行总控：对话记录、唤醒、动作（新增/关闭/修订/回答/停止）与上下文。"""

import asyncio
import json
import time
from pathlib import Path
from typing import Literal

from pydantic import ValidationError

from ...providers import RelayError, Target, unavailable
from ..blueprint import Blueprint, Node
from ..sessions.models import MAX_NODES, MAX_PARALLEL, ChatLine, Step
from .models import (
    ACTIONS,
    CloseNode,
    ReplyNode,
    ReviseNode,
    Spawn,
    StopRun,
    parse_supervisor,
)
from .prompts import SUPERVISOR


class SupervisorMixin:
    def chat(
        self,
        role: Literal["user", "controller", "system"],
        text: str,
        actions: list[str] | None = None,
    ):
        text = text.strip()[:8000]
        if not text:
            return
        self.run.add_line(
            ChatLine(
                role=role,
                text=text,
                actions=(actions or [])[:8],
            )
        )
        self.save(self.run)

    async def supervise(self):
        controller = self.run.job.controller
        if controller is None:
            self.events.clear()
            return
        events, self.events = self.events, []
        # 只有包含该用户消息的调用才能完成回执。此前正在进行的自动汇报不能推进队列。
        reply = self.reply if self.run.pending_user else None
        if reply:
            self.reply = None
        self.run.wakes += 1
        context = self.supervisor_context(events)
        self.run.pending_user = 0

        def usage(count: int):
            self.run.supervisor_tokens += count

        try:
            call = self.providers.ask(
                controller,
                SUPERVISOR,
                json.dumps(context, ensure_ascii=False),
                folder=Path(self.run.job.project) if self.run.job.project else None,
                seconds=240,
                usage=usage,
            )
            answer = await reply.ask(call) if reply else await call
            if asyncio.current_task().cancelling():
                raise asyncio.CancelledError
        except asyncio.CancelledError:
            if reply and reply.line:
                reply.line.stopped = True
            if reply and not asyncio.current_task().cancelling():
                self.chat("system", "已停止本次总控回复，其他步骤继续。")
                reply.resolve("已停止回复")
                return
            raise
        except Exception as exc:
            detail = str(exc) if isinstance(exc, RelayError) else type(exc).__name__
            self.chat("system", f"总控暂时不可用：{detail}")
            if reply:
                reply.resolve(f"总控暂时不可用 · {detail}")
            return
        message, actions = parse_supervisor(answer)
        notes = []
        for raw in actions:
            try:
                notes.append(self.act(raw))
            except (ValidationError, RelayError) as exc:
                kind = raw.get("type", "未知") if isinstance(raw, dict) else "未知"
                reason = (
                    exc.errors()[0]["msg"] if isinstance(exc, ValidationError) else str(exc)
                )
                notes.append(f"{kind} 动作未执行：{reason}"[:400])
        self.chat("controller", message or ("流程已调整。" if notes else "总控已了解。"), notes)
        if reply:
            reply.resolve()

    def act(self, raw: dict) -> str:
        try:
            action = ACTIONS.validate_python(raw)
        except ValidationError as exc:
            raise RelayError("动作格式不完整或字段无效") from exc
        if isinstance(action, Spawn):
            return self.spawn(action)
        if isinstance(action, CloseNode):
            return self.close(action)
        if isinstance(action, ReviseNode):
            return self.revise(action)
        if isinstance(action, ReplyNode):
            return self.answer(action)
        return self.stop(action)

    def spawn(self, action: Spawn) -> str:
        if len(self.flow.nodes) >= MAX_NODES:
            raise RelayError(f"节点已达 {MAX_NODES} 个上限")
        backend = self.providers.backends.get(action.provider)
        if not backend or unavailable(backend):
            raise RelayError(f"服务不可用：{action.provider}")
        if action.mode != "read" and all(n.mode == "read" for n in self.flow.nodes):
            raise RelayError("该方案只读，不能自动添加写入节点")
        if action.mode == "native" and not self.run.job.project:
            raise RelayError("原生节点需要先打开项目")
        ids = {node.id for node in self.flow.nodes}
        missing = [key for key in action.needs if key not in ids]
        if missing:
            raise RelayError("依赖不存在：" + " ".join(missing))
        index = len(self.run.spawned) + 1
        while f"s{index}" in ids:
            index += 1
        key = f"s{index}"
        node = Node(
            id=key,
            name=action.name,
            target=Target(provider=action.provider, model=action.model or backend.model),
            instruction=action.instruction,
            needs=action.needs,
            mode=action.mode,
        )
        try:
            updated = Blueprint(
                name=self.flow.name,
                nodes=[*self.flow.nodes, node],
                parallel=min(self.flow.parallel, MAX_PARALLEL),
            )
        except ValidationError as exc:
            raise RelayError("新增节点会让流程成环或依赖无效") from exc
        self.run.job.flow = updated
        self.flow = updated
        self.run.spawned.append(key)
        self.run.plan_version += 1
        if action.reason:
            self.run.notes[f"spawn:{key}"] = action.reason[:400]
        return f"新增节点「{action.name}」"

    def close(self, action: CloseNode) -> str:
        node = next((item for item in self.flow.nodes if item.id == action.node), None)
        if node is None:
            raise RelayError("找不到这个节点")
        step = self.run.steps.get(node.id)
        if step and step.state == "running":
            raise RelayError("节点正在运行，请先停止运行")
        if step and step.state == "completed":
            raise RelayError("已完成节点保留历史，不能关闭")
        if step and step.state == "closed":
            raise RelayError("节点已经关闭")
        if step is None:
            self.run.steps[node.id] = Step(
                title=node.name,
                source="总控",
                state="closed",
                finished=time.time(),
                origin="controller" if node.id in self.run.spawned else "plan",
            )
        else:
            step.state = "closed"
            step.finished = step.finished or time.time()
        self.run.steps[node.id].reason = action.reason[:400]
        self.run.plan_version += 1
        return f"关闭节点「{node.name}」"

    def revise(self, action: ReviseNode) -> str:
        feedback = action.feedback.strip()
        if not feedback:
            raise RelayError("缺少修改意见")
        node = next((item for item in self.flow.nodes if item.id == action.node), None)
        if node is None:
            raise RelayError("找不到这个节点")
        step = self.run.steps.get(node.id)
        if step and step.state == "running":
            raise RelayError("节点正在运行，请先停止运行")
        if step and step.state == "waiting" and step.reason == "原生执行确认":
            raise RelayError("原生执行确认留给用户，总控不能代为确认")
        if step and step.quota_exhausted:
            raise RelayError("额度已耗尽，请由用户选择换模型或稍后重试")
        used = self.run.supervisor_revisions.get(node.id, 0)
        if used >= 2:
            raise RelayError("该节点已由总控修订多次，请直接向用户说明剩余问题")
        descendants = {
            other.id
            for other in self.flow.nodes
            if any(parent.id == node.id for parent in self.flow.ancestors(other))
        }
        if any(
            self.run.steps.get(key) and self.run.steps[key].state == "running"
            for key in descendants
        ):
            raise RelayError("下游节点正在运行，请先停止运行")
        if step:
            self.run.previous.setdefault(node.id, []).append(self.run.steps.pop(node.id))
        old = self.run.notes.get(node.id, "")
        self.run.notes[node.id] = "\n".join(
            filter(None, (old, "Supervisor request: " + feedback))
        )[-8000:]
        for key in descendants:
            other = self.run.steps.get(key)
            if other and other.state != "closed":
                self.run.previous.setdefault(key, []).append(self.run.steps.pop(key))
        self.run.supervisor_revisions[node.id] = used + 1
        self.run.plan_version += 1
        return f"修订节点「{node.name}」"

    def answer(self, action: ReplyNode) -> str:
        answer = action.answer.strip()
        if not answer:
            raise RelayError("缺少回答内容")
        node = next((item for item in self.flow.nodes if item.id == action.node), None)
        if node is None:
            raise RelayError("找不到这个节点")
        step = self.run.steps.get(node.id)
        if not step or step.state != "waiting":
            raise RelayError("节点不在等待回答的状态")
        if not step.question:
            raise RelayError("这是人工确认节点，请由用户确认")
        self.run.notes[node.id] = "\n".join(
            filter(None, (self.run.notes.get(node.id, ""), "Supervisor answer: " + answer))
        )[-8000:]
        self.run.previous.setdefault(node.id, []).append(self.run.steps.pop(node.id))
        return f"回答节点「{node.name}」"

    def stop(self, action: StopRun) -> str:
        self.stop_reason = action.reason.strip()[:300] or "总控已停止任务"
        return "停止运行"

    def _conversation(self):
        # 已处理的历史只摘取开头。保留当前追问的结尾，尤其是长引用之后的要求。
        pending = self.run.pending_user
        history = []
        for line in reversed(self.run.chat):
            if line.stopped:
                continue
            current = line.role == "user" and pending > 0
            if current:
                pending -= 1
            if current or len(history) < 8:
                history.append(
                    {"role": line.role, "content": line.text if current else line.text[:1200]}
                )
            if not pending and len(history) >= 8:
                break
        return history[::-1]

    def supervisor_context(self, events: list[str]) -> dict:
        nodes = []
        for node in self.flow.nodes:
            step = self.run.steps.get(node.id)
            item = {
                "id": node.id,
                "name": node.name,
                "state": step.state if step else "pending",
                "provider": node.target.provider,
                "model": node.target.model or "default",
                "mode": node.mode,
                "needs": node.needs,
            }
            if step:
                if step.report.model_dump(exclude_defaults=True):
                    item["report"] = step.report.brief()
                if step.error:
                    item["error"] = step.error[:400]
                if step.quota_exhausted:
                    item["quota_exhausted"] = True
                if step.question:
                    item["question"] = step.question[:800]
                if step.reason:
                    item["reason"] = step.reason[:400]
            nodes.append(item)
        usage = self.run.tokens
        return {
            "task": self.run.job.question,
            "plan_version": self.run.plan_version,
            "total_nodes": len(self.flow.nodes),
            "parallel_limit": min(self.flow.parallel, MAX_PARALLEL),
            "wakes": f"{self.run.wakes}/{self.run.job.wake_limit}",
            "events": events,
            "nodes": nodes,
            "recent_messages": self._conversation(),
            "usage": f"{usage:,} tokens (no hard limit)",
        }
