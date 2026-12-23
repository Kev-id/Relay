"""草稿会话：先聊、出方案、手改、开始运行与运行后追问。"""

import asyncio
import sys
from pathlib import Path

import pytest

from relay.core.blueprint import Blueprint, Node, presets
from relay.core.runtime import Runtime
from relay.core.state import Store
from relay.providers import Backend, Providers, RelayError, Target


def prepare(tmp_path, monkeypatch):
    script = tmp_path / "fake.py"
    script.write_text(
        """import json, sys
payload = sys.stdin.buffer.read().decode("utf-8", "replace")
def emit(text):
    print(json.dumps({"type": "item.completed",
                      "item": {"type": "agent_message", "text": text}}))
    print(json.dumps({"type": "turn.completed",
                      "usage": {"input_tokens": 5, "output_tokens": 2}}))
if "session lead agent" in payload:
    emit(json.dumps({"message": "我先看项目结构。要连测试一起跑吗？",
                     "plan": None}, ensure_ascii=False))
elif "workflow planner" in payload:
    plan = {"name": "修复流程", "parallel": 2, "nodes": [
        {"id": "look", "name": "排查",
         "target": {"provider": "fake", "model": ""},
         "instruction": "读代码定位问题", "needs": [],
         "mode": "read", "confirm": False, "when": ""}]}
    emit(json.dumps(plan, ensure_ascii=False))
elif "run supervisor" in payload:
    emit(json.dumps({"message": "进度正常。", "actions": []}, ensure_ascii=False))
else:
    emit("排查完成：问题在 auth.py")
""",
        encoding="utf-8",
    )

    def command(kind):
        return [sys.executable, str(script)]

    monkeypatch.setattr("relay.providers.base.cli_command", command)
    monkeypatch.setattr("relay.providers.cli.cli_command", command)


def test_draft_session_lifecycle(tmp_path, monkeypatch):
    prepare(tmp_path, monkeypatch)
    root = tmp_path / "项目"
    root.mkdir()
    store = Store(tmp_path / "runs.sqlite3")
    backends = {"fake": Backend(label="Fake", kind="codex")}

    async def main():
        runtime = Runtime(store, Providers(backends))
        try:
            run = runtime.session("", Target(provider="fake"))
            assert run.status == "draft"
            assert run.job.project == ""
            assert run.job.flow is None
            assert store.get(run.id).status == "draft"

            bound = runtime.bind_workspace(run.id, str(root))
            assert Path(bound.job.project) == root.resolve()
            assert bound.chat[-1].role == "system"
            assert str(root.resolve()) in bound.chat[-1].text

            told = await runtime.consult(run.id, "库存页要加导出 CSV，补测试")
            assert told.chat[-1].role == "controller"
            assert "测试" in told.chat[-1].text
            assert told.job.question == "库存页要加导出 CSV，补测试"
            assert told.job.flow is None

            planned = await runtime.plan(run.id)
            assert planned.job.flow is not None
            assert [node.id for node in planned.job.flow.nodes] == ["look"]
            assert planned.plan_version == 1

            edited = planned.job.flow.model_copy(deep=True)
            edited.name = "手改后的流程"
            manual = runtime.edit_plan(run.id, edited)
            assert manual.plan_version == 2
            assert len(manual.plans) == 1
            assert manual.job.flow.name == "手改后的流程"

            runtime.begin(run.id)
            task = runtime.active[run.id]
            await task
            done = store.get(run.id)
            assert done.status == "completed", done.error
            assert done.steps["look"].text == "排查完成：问题在 auth.py"
            assert done.job.template == "pipeline"

            await runtime.message(run.id, "再加一个复核节点")
            task = runtime.active.get(run.id)
            if task:
                await task
            after = store.get(run.id)
            assert after.status == "completed", after.error
            assert any(line.role == "user" and "复核" in line.text for line in after.chat)
        finally:
            await runtime.shutdown()

    asyncio.run(main())


def test_draft_survives_restart(tmp_path, monkeypatch):
    prepare(tmp_path, monkeypatch)
    store = Store(tmp_path / "runs.sqlite3")
    backends = {"fake": Backend(label="Fake", kind="codex")}

    async def main():
        runtime = Runtime(store, Providers(backends))
        run = runtime.session(str(tmp_path), Target(provider="fake"))
        await runtime.shutdown()
        return run.id

    run_id = asyncio.run(main())
    reopened = Store(tmp_path / "runs.sqlite3")
    assert reopened.get(run_id).status == "draft"


def test_session_requires_workspace(tmp_path, monkeypatch):
    prepare(tmp_path, monkeypatch)

    async def main():
        runtime = Runtime(
            Store(tmp_path / "runs.sqlite3"),
            Providers({"fake": Backend(label="Fake", kind="codex")}),
        )
        try:
            with pytest.raises(RelayError):
                runtime.session(str(tmp_path / "missing"), Target(provider="fake"))
        finally:
            await runtime.shutdown()

    asyncio.run(main())


def test_template_can_be_attached_before_run(tmp_path, monkeypatch):
    prepare(tmp_path, monkeypatch)
    store = Store(tmp_path / "runs.sqlite3")
    backends = {"fake": Backend(label="Fake", kind="codex")}

    async def main():
        runtime = Runtime(store, Providers(backends))
        try:
            run = runtime.session(str(tmp_path), Target(provider="fake"))
            flow = presets("fake", "fake", "fake")[0]
            attached = runtime.edit_plan(run.id, flow)
            assert attached.job.flow is not None
            assert attached.steps == {}
            assert attached.plan_version == 1
        finally:
            await runtime.shutdown()

    asyncio.run(main())


def test_message_after_completion_continues(tmp_path, monkeypatch):
    prepare(tmp_path, monkeypatch)
    store = Store(tmp_path / "runs.sqlite3")
    backends = {"fake": Backend(label="Fake", kind="codex")}

    async def main():
        runtime = Runtime(store, Providers(backends))
        try:
            run = runtime.session(str(tmp_path), Target(provider="fake"))
            await runtime.plan(run.id)
            runtime.begin(run.id)
            await runtime.active[run.id]
            first = store.get(run.id)
            assert first.status == "completed"
            await runtime.message(run.id, "继续补充边界情况")
            task = runtime.active.get(run.id)
            if task:
                await task
            second = store.get(run.id)
            assert second.status == "completed", second.error
            assert second.chat[-1].role in {"controller", "system"}
            assert any(line.role == "user" for line in second.chat)
        finally:
            await runtime.shutdown()

    asyncio.run(main())


def test_draft_without_workspace_then_bind(tmp_path, monkeypatch):
    prepare(tmp_path, monkeypatch)
    root = tmp_path / "项目"
    root.mkdir()
    store = Store(tmp_path / "runs.sqlite3")

    async def main():
        runtime = Runtime(store, Providers({"fake": Backend(label="Fake", kind="codex")}))
        try:
            run = runtime.session()
            assert run.status == "draft"
            assert run.job.project == ""
            assert run.job.controller is None
            assert store.get(run.id).job.project == ""

            with pytest.raises(RelayError):
                runtime.bind_workspace(run.id, str(tmp_path / "missing"))

            bound = runtime.bind_workspace(run.id, str(root))
            assert Path(bound.job.project) == root.resolve()
            assert bound.chat[-1].role == "system"
            assert str(root.resolve()) in bound.chat[-1].text
            assert store.get(run.id).job.project == str(root.resolve())
        finally:
            await runtime.shutdown()

    asyncio.run(main())


def test_update_controller_model(tmp_path, monkeypatch):
    prepare(tmp_path, monkeypatch)
    store = Store(tmp_path / "runs.sqlite3")
    backends = {"fake": Backend(label="Fake", kind="codex", model="gpt-5.2")}

    async def main():
        runtime = Runtime(store, Providers(backends))
        try:
            run = runtime.session()
            assert run.job.controller is None
            with pytest.raises(RelayError):
                await runtime.consult(run.id, "在吗")
            with pytest.raises(RelayError):
                await runtime.plan(run.id)

            chosen = Target(provider="fake", model="gpt-5.3", reasoning="high")
            updated = runtime.update_controller(run.id, chosen)
            assert updated.job.controller.model == "gpt-5.3"
            assert updated.job.controller.reasoning == "high"
            assert updated.chat[-1].role == "system"

            defaulted = runtime.update_controller(run.id, Target(provider="fake"))
            assert defaulted.job.controller.model == "gpt-5.2"
            assert store.get(run.id).job.controller.model == "gpt-5.2"

            with pytest.raises(RelayError):
                runtime.update_controller(run.id, Target(provider="not-exist"))
        finally:
            await runtime.shutdown()

    asyncio.run(main())


def test_begin_requires_workspace_for_edit_and_native(tmp_path, monkeypatch):
    prepare(tmp_path, monkeypatch)
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    store = Store(tmp_path / "runs.sqlite3")
    backends = {"fake": Backend(label="Fake", kind="codex")}
    reading = Blueprint(
        name="只读排查",
        nodes=[
            Node(
                id="look",
                name="排查",
                target=Target(provider="fake"),
                instruction="只读检查现有配置",
                mode="read",
            )
        ],
    )

    async def main():
        runtime = Runtime(store, Providers(backends))
        try:
            editing = runtime.session()
            runtime.edit_plan(editing.id, presets("fake", "fake")[0])
            with pytest.raises(RelayError, match="Bind a workspace"):
                runtime.begin(editing.id)
            assert editing.id not in runtime.active

            native = runtime.session()
            runtime.edit_plan(native.id, presets("fake", "fake", "fake")[2])
            with pytest.raises(RelayError, match="Bind a workspace"):
                runtime.begin(native.id)

            files = runtime.session()
            runtime.edit_plan(files.id, reading)
            with pytest.raises(RelayError, match="Bind a workspace"):
                runtime.attach_files(files.id, ["a.py"])

            runtime.bind_workspace(files.id, str(tmp_path))
            runtime.attach_files(files.id, ["a.py"])
            runtime.begin(files.id)
            await runtime.active[files.id]
            done = store.get(files.id)
            assert done.status == "completed", done.error
        finally:
            await runtime.shutdown()

    asyncio.run(main())
