"""按请求等到总控真正回复。覆盖自动汇报、取消和独立分支。"""

import asyncio
import json

import pytest

from relay.core.blueprint import Blueprint, Node
from relay.core.runtime import Runtime
from relay.core.state import Job, Store
from relay.providers import Backend, RelayError, Target


class Delayed:
    def __init__(self):
        self.backends = {"mock": Backend(kind="codex", label="Mock")}
        self.node_started = asyncio.Event()
        self.finish_node = asyncio.Event()
        self.messages = asyncio.Queue()
        self.responses = asyncio.Queue()

    def resolve(self, target):
        return self.backends[target.provider]

    async def ask(self, target, system, user, **kwargs):
        body = json.loads(user)
        if "events" in body:
            self.messages.put_nowait(body)
            result = await self.responses.get()
            if isinstance(result, Exception):
                raise result
            return json.dumps({"message": result, "actions": []})
        self.node_started.set()
        await self.finish_node.wait()
        return "node result"


def start(tmp_path, supervision="manual"):
    provider = Delayed()
    runtime = Runtime(Store(tmp_path / "db"), provider)
    target = Target(provider="mock")
    flow = Blueprint(
        name="test", nodes=[Node(id="one", name="one", instruction="test", target=target)]
    )
    run = runtime.start(
        Job(
            template="pipeline",
            question="start",
            flow=flow,
            controller=target,
            supervision=supervision,
        )
    )
    return runtime, run, provider


def test_receipt_is_tied_to_the_user_request_and_not_the_previous_report(tmp_path):
    async def check():
        async with asyncio.timeout(5):
            rt, run, service = start(tmp_path, "milestone")
            service.finish_node.set()
            first = await service.messages.get()
            assert not first["recent_messages"]
            stages = []
            reply = asyncio.create_task(rt.ask_supervisor(run.id, "question", stages.append))
            await asyncio.sleep(0)
            service.responses.put_nowait("auto")
            actual = await service.messages.get()
            assert any(line["content"] == "question" for line in actual["recent_messages"])
            assert not reply.done()
            service.responses.put_nowait("received")
            result = await reply
            assert result.chat[-1].text == "received"
            assert stages == ["handoff", "lead_reply"]
            assert not rt.replies
            await rt.shutdown()

    asyncio.run(check())


def test_stopping_reply_does_not_interrupt_independent_node(tmp_path):
    async def check():
        async with asyncio.timeout(5):
            rt, run, service = start(tmp_path)
            active = rt.active[run.id]
            await service.node_started.wait()
            reply = asyncio.create_task(rt.ask_supervisor(run.id, "stop", lambda _: None))
            await service.messages.get()
            reply.cancel()
            with pytest.raises(asyncio.CancelledError):
                await reply
            assert not rt.replies
            assert run.steps["one"].state == "running"
            service.responses.put_nowait("second response")
            result = await rt.ask_supervisor(run.id, "follow up", lambda _: None)
            assert result.chat[-1].text == "second response"
            messages = (await service.messages.get())["recent_messages"]
            assert not any(item["content"] == "stop" for item in messages)
            assert next(line for line in result.chat if line.text == "stop").stopped
            service.finish_node.set()
            await active
            assert rt.store.get(run.id).status == "completed"

    asyncio.run(check())


def test_service_error_or_workflow_stop_releases_waiter(tmp_path):
    async def check():
        async with asyncio.timeout(5):
            rt, run, service = start(tmp_path)
            await service.node_started.wait()
            service.responses.put_nowait(RelayError("service unavailable"))
            with pytest.raises(RelayError, match="service unavailable"):
                await rt.ask_supervisor(run.id, "A", lambda _: None)
            await service.messages.get()
            reply = asyncio.create_task(rt.ask_supervisor(run.id, "B", lambda _: None))
            await service.messages.get()
            await rt.change(run, "cancel")
            with pytest.raises(RelayError, match="已停止"):
                await reply
            assert not rt.replies and not rt.live

    asyncio.run(check())


def test_current_followup_keeps_its_tail_and_only_older_turns_are_shortened(tmp_path):
    async def check():
        async with asyncio.timeout(5):
            rt, run, service = start(tmp_path)
            await service.node_started.wait()
            original = "引用段落" * 1999 + "不要修改"
            service.responses.put_nowait("收到")
            await rt.ask_supervisor(run.id, original, lambda _: None)
            first = await service.messages.get()
            assert first["recent_messages"][-1]["content"] == original
            service.responses.put_nowait("下一问")
            await rt.ask_supervisor(run.id, "复述", lambda _: None)
            second = await service.messages.get()
            assert len(second["recent_messages"][0]["content"]) == 1200
            assert second["recent_messages"][-1]["content"] == "复述"
            await rt.shutdown()

    asyncio.run(check())


def test_late_stop_action_from_cancelled_model_cannot_halt_other_work(tmp_path):
    async def check():
        async with asyncio.timeout(5):
            rt, run, service = start(tmp_path)
            await service.node_started.wait()
            original = service.ask
            late = asyncio.Event()

            async def stubborn(*args, **kwargs):
                try:
                    return await original(*args, **kwargs)
                except asyncio.CancelledError:
                    late.set()
                    return json.dumps({"message": "late", "actions": [{"type": "stop"}]})

            service.ask = stubborn
            request = asyncio.create_task(rt.ask_supervisor(run.id, "discard", lambda _: None))
            await service.messages.get()
            request.cancel()
            with pytest.raises(asyncio.CancelledError):
                await request
            await late.wait()
            service.finish_node.set()
            await rt.active[run.id]
            saved = rt.store.get(run.id)
            assert saved.status == "completed"
            assert not any(line.text == "late" for line in saved.chat)

    asyncio.run(check())


def test_new_question_while_previous_run_is_finishing_has_own_receipt(tmp_path, monkeypatch):
    from relay.core.runtime import Pipeline

    async def check():
        async with asyncio.timeout(5):
            wrapping = asyncio.Event()
            release = asyncio.Event()
            execute = Pipeline.execute

            async def finishing(self):
                await execute(self)
                wrapping.set()
                await release.wait()

            monkeypatch.setattr(Pipeline, "execute", finishing)
            rt, run, service = start(tmp_path)
            service.finish_node.set()
            await wrapping.wait()
            request = asyncio.create_task(rt.ask_supervisor(run.id, "next", lambda _: None))
            await asyncio.sleep(0)
            release.set()
            service.responses.put_nowait("new response")
            result = await request
            assert result.chat[-1].text == "new response"
            assert len(service.messages.get_nowait()["recent_messages"]) == 1
            await rt.shutdown()

    asyncio.run(check())


def test_restart_does_not_replay_a_pending_question(tmp_path):
    async def check():
        async with asyncio.timeout(5):
            rt, run, service = start(tmp_path)
            await service.node_started.wait()
            await rt.message(run.id, "这条尚未调度")
            assert run.pending_user == 1
            # 模拟进程在本轮事件循环交还调度器之前中断。
            recovered = Store(tmp_path / "db").get(run.id)
            assert recovered.status == "cancelled"
            assert recovered.pending_user == 0 and recovered.chat[-1].stopped
            await rt.shutdown()

    asyncio.run(check())
