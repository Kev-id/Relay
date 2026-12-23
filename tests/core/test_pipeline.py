import asyncio
import json
import shutil
import subprocess
import sys
import time

import pytest
from pydantic import ValidationError

from relay.core.blueprint import Blueprint, Node, presets
from relay.core.delivery import undo
from relay.core.pipeline import parse_supervisor, plan_graph
from relay.core.runtime import Runtime
from relay.core.state import MAX_WAKES, Job, Run, Step, Store
from relay.core.workspace import (
    Workspace,
    checkpoint,
    compare,
    encode_text,
    restore_checkpoint,
)
from relay.providers import Backend, Providers, QuotaExceeded, RelayError, Target
from relay.providers.cli import cli_flags


@pytest.mark.parametrize(
    "kind,flag,read,write",
    [
        ("codex", "--sandbox", "read-only", "workspace-write"),
        ("claude", "--permission-mode", "plan", "acceptEdits"),
        ("agy", "--mode", "plan", "accept-edits"),
        ("gemini", "--approval-mode", "plan", "auto_edit"),
        ("opencode", "--agent", "plan", "build"),
    ],
)
def test_cli_permissions_are_scoped_by_mode(kind, flag, read, write):
    for writable, expected in ((False, read), (True, write)):
        flags = cli_flags(kind, writable=writable)
        assert flags[flags.index(flag) + 1] == expected
        assert not {
            "--dangerously-skip-permissions",
            "danger-full-access",
            "--auto",
            "--ignore-user-config",
            "--safe-mode",
            "--tools",
            "--strict-mcp-config",
        } & set(flags)


class Agent:
    def __init__(self, respond):
        self.respond = respond
        self.backends = {"mock": Backend(kind="codex", label="test")}

    def resolve(self, target):
        return self.backends["mock"]

    async def ask(self, target, system, user, **kwargs):
        await asyncio.sleep(0)
        return self.respond(system, json.loads(user), kwargs)


def node(key, *deps, **kwargs):
    return Node(
        id=key,
        needs=list(deps),
        name=key,
        target=Target(provider="mock"),
        instruction=f"[{key}]",
        **kwargs,
    )


def job(*nodes, root="", files=None):
    return Job(
        template="pipeline",
        question="test",
        project=str(root),
        files=files or [],
        flow=Blueprint(name="test", nodes=list(nodes)),
    )


async def settle(runtime, run):
    await asyncio.wait_for(runtime.active[run.id], 12)
    return runtime.store.get(run.id)


def test_native_confirmation_does_not_spend_controller_calls(tmp_path):
    calls = []

    def reply(system, ctx, opts):
        if "run supervisor" in system:
            calls.append("总控")
            return '{"message":"已收到","actions":[]}'
        calls.append("执行")
        return "done"

    async def check():
        root = tmp_path / "project"
        root.mkdir()
        runtime = Runtime(Store(tmp_path / "db"), Agent(reply))
        task = job(node("a", mode="native"), node("b", mode="native"), root=root)
        task.controller = Target(provider="mock")
        task.supervision = "milestone"
        run = await settle(runtime, runtime.start(task))
        assert run.status == "waiting" and not calls
        run = await settle(runtime, await runtime.message(run.id, "目前到哪里了"))
        assert run.status == "waiting" and calls == ["总控"]
        run = await settle(runtime, await runtime.change(run, "approve", node="a"))
        assert run.steps["b"].reason == "原生执行确认"
        assert calls == ["总控", "执行"]
        run = await settle(runtime, await runtime.change(run, "approve", node="b"))
        assert run.status == "completed" and run.wakes == 2
        assert calls == ["总控", "执行", "执行", "总控"]

    asyncio.run(check())


def test_quota_pauses_same_model_but_preserves_other_results_and_retry(tmp_path):
    calls = []

    def reply(system, ctx, opts):
        calls.append(next((key for key in "abc" if f"[{key}]" in system), "总控"))
        if len(calls) == 1:
            raise QuotaExceeded("mock")
        return "ok"

    async def check():
        runtime = Runtime(Store(tmp_path / "db"), Agent(reply))
        task = job(node("a", retries=3), node("b"), node("c"))
        task.flow.nodes[2].target.model = "other"
        task.flow.parallel = 1
        task.controller = Target(provider="mock")
        run = await settle(runtime, runtime.start(task))
        assert run.status == "failed" and run.steps["a"].quota_exhausted
        assert calls == ["a", "c"] and "b" not in run.steps
        run = await settle(runtime, await runtime.change(run, "retry", node="a"))
        assert run.status == "completed" and run.previous["a"][0].quota_exhausted
        assert calls.count("c") == 1 and calls.count("b") == 1 and calls.count("a") == 2

    asyncio.run(check())


def test_presets_include_multi_round_review():
    flows = presets("codex", "claude", "codex")
    review = next(flow for flow in flows if flow.name == "深度评审")
    assert [node.name for node in review.nodes][:2] == ["方案 A", "方案 B"]
    assert next(node for node in review.nodes if node.id == "revision").mode == "native"
    for flow in flows:
        assert flow.layers()


def test_graph_rules():
    for nodes in (
        (node("a", "b"), node("b", "a")),
        (node("a", "missing"),),
        (node("a"), node("a")),
        (node("a", when="x"),),
    ):
        with pytest.raises(ValidationError):
            job(*nodes)


def test_parallel_gate_and_revision(tmp_path):
    calls = []

    def reply(system, inputs, _):
        calls.append(inputs)
        return "yes"

    async def check():
        runtime = Runtime(Store(tmp_path / "db"), Agent(reply))
        run = runtime.start(
            job(
                node("a", confirm=True),
                node("b"),
                node("c", "b"),
                node("d", "a", "b"),
                node("e", "d", when="no"),
            )
        )
        run = await settle(runtime, run)
        assert set(run.steps) == {"a", "b", "c"} and run.status == "waiting"
        assert list(calls[2]["upstream"]) == ["b"]
        run = await settle(runtime, await runtime.change(run, "revise", "修订", "a"))
        assert len(calls) == 4 and calls[-1]["user_notes"] == "修订"
        assert run.previous["a"][0].text == "yes"
        run = await settle(runtime, await runtime.change(run, "approve", node="a"))
        assert run.status == "completed" and run.steps["e"].state == "skipped"
        assert set(calls[-1]["upstream"]) == {"a", "b"}
        run = await settle(runtime, await runtime.change(run, "revise", "再问", "b"))
        assert len(calls) == 8 and "a" not in run.notes["b"]

    asyncio.run(check())


def test_question_answer_and_retry(tmp_path):
    attempts = []

    def reply(_, ctx, opts):
        attempts.append(1)
        if len(attempts) == 1:
            raise RelayError("error")
        if not ctx["user_notes"]:
            return '{"question":"需要什么颜色？"}'
        return ctx["user_notes"]

    async def check():
        runtime = Runtime(Store(tmp_path / "db"), Agent(reply))
        run = await settle(runtime, runtime.start(job(node("a"))))
        assert run.status == "failed"
        run = await settle(runtime, await runtime.change(run, "retry"))
        assert run.status == "waiting"
        with pytest.raises(RelayError):
            await runtime.change(run, "approve", node="a")
        run = await settle(runtime, await runtime.change(run, "revise", "蓝色", "a"))
        assert run.status == "completed" and run.steps["a"].text == "蓝色"

    asyncio.run(check())


def test_cancel_waiting_run(tmp_path):
    async def check():
        runtime = Runtime(Store(tmp_path / "db"), Agent(lambda *_: "ok"))
        run = await settle(runtime, runtime.start(job(node("a", confirm=True))))
        assert run.status == "waiting" and run.steps["a"].state == "waiting"
        run = await runtime.change(run, "cancel")
        assert run.status == "cancelled"
        assert run.steps["a"].state == "cancelled"

    asyncio.run(check())


def test_skip_waiting_node(tmp_path):
    async def check():
        runtime = Runtime(Store(tmp_path / "db"), Agent(lambda *_: "ok"))
        run = await settle(runtime, runtime.start(job(node("a", confirm=True))))
        run = await settle(runtime, await runtime.change(run, "skip", node="a"))
        assert run.status == "completed" and run.steps["a"].state == "skipped"

    asyncio.run(check())


def test_native_read_uses_real_cwd_and_does_not_inject_contents(tmp_path):
    root = tmp_path / "项目"
    root.mkdir()
    (root / "AGENTS.md").write_text("private rules")
    (root / "large.bin").write_bytes(b"\\0" * (9 * 1024 * 1024))
    seen = []

    def reply(system, ctx, opts):
        assert opts["folder"] == root and not opts["writable"]
        assert "private rules" not in str(ctx) and "项目清单" not in ctx
        assert ctx["priority_paths"] == ["large.bin"]
        seen.append(ctx)
        return '{"read":["AGENTS.md"]}'

    async def check():
        rt = Runtime(Store(tmp_path / "db"), Agent(reply))
        return await settle(rt, rt.start(job(node("a"), root=root, files=["large.bin"])))

    result = asyncio.run(check())
    assert result.status == "completed" and len(seen) == 1
    assert result.steps["a"].text == '{"read":["AGENTS.md"]}'


def test_legacy_proposal_cannot_write_files(tmp_path):
    root = tmp_path / "项目"
    root.mkdir()
    original = root / "one.md"
    original.write_bytes(b"old")
    answer = '{"message":"ok","files":[{"path":"one.md","content":"oops"}]}'

    async def check():
        rt = Runtime(Store(tmp_path / "db"), Agent(lambda *_: answer))
        legacy = node("a", mode="edit")
        assert legacy.mode == "native"
        run = await settle(rt, rt.start(job(legacy, root=root)))
        assert run.status == "waiting" and run.steps["a"].reason == "原生执行确认"
        return await settle(rt, await rt.change(run, "approve", node="a"))

    run = asyncio.run(check())
    assert original.read_bytes() == b"old" and not run.applied
    assert run.steps["a"].text == answer


@pytest.mark.parametrize(
    "name",
    [
        "../x",
        "d:/x",
        "x\\a",
        "/etc",
        "foo/.git/config",
        "nUL.txt",
        "folder./a",
        "a:b",
        "x/.env.local",
        ".relay/state",
        "bad//name",
        "x.key",
    ],
)
def test_blocked(tmp_path, name):
    with pytest.raises(RelayError):
        Workspace(tmp_path).read(name)


def test_editor_preserves_line_endings():
    assert encode_text("x\n", b"y\r\n") == b"x\r\n"


def test_native_runs_directly_in_project(tmp_path, monkeypatch):
    root = tmp_path / "project"
    root.mkdir()
    (root / "input.txt").write_bytes(b"uncommitted")
    (root / ".env").write_bytes(b"secret")
    child = tmp_path / "fake.py"
    child.write_text(
        """import json,sys,pathlib
p=pathlib.Path
sys.stdin.buffer.read()
root=p(__file__).parent/'project'
assert 'workspace-write' in sys.argv and 'danger-full-access' not in sys.argv
assert p.cwd()==root
assert p('input.txt').read_bytes()==b'uncommitted' and p('.env').exists()
p('input.txt').write_bytes(b'changed')
p('chart.png').write_bytes(bytes([0,255]))
p('.env').write_bytes(b'changed-secret')
print(json.dumps(dict(type='item.completed',item=dict(type='agent_message',text='done'))))
print(json.dumps(dict(type='turn.completed',usage=dict(input_tokens=5,output_tokens=2))))
""",
        encoding="utf8",
    )

    def command(_):
        return [sys.executable, str(child)]

    monkeypatch.setattr("relay.providers.base.cli_command", command)
    monkeypatch.setattr("relay.providers.cli.cli_command", command)

    async def check():
        tools = Providers({"mock": Backend(kind="codex", label="mock")})
        rt = Runtime(Store(tmp_path / "db"), tools)
        run = await settle(rt, rt.start(job(node("build", mode="native"), root=root)))
        assert run.status == "waiting"
        assert run.steps["build"].reason == "原生执行确认"
        assert (root / "input.txt").read_bytes() == b"uncommitted"
        return await settle(rt, await rt.change(run, "approve", node="build"))

    run = asyncio.run(check())
    assert run.status == "completed", run.error
    assert run.steps["build"].tokens == 7
    assert (root / "input.txt").read_bytes() == b"changed"
    assert (root / "chart.png").read_bytes() == bytes([0, 255])
    # 敏感文件不在快照内，因此也不在撤销记录里。
    assert {c.path for c in run.applied} == {"input.txt", "chart.png"}
    undo(run)
    assert (root / "input.txt").read_bytes() == b"uncommitted"
    assert not (root / "chart.png").exists()
    assert (root / ".env").read_bytes() == b"changed-secret"


class Slow:
    """记录原生调用是否重叠，并模拟一段耗时。"""

    def __init__(self):
        self.backends = {"mock": Backend(kind="codex", label="test")}
        self.active = 0
        self.peak = 0

    def resolve(self, target):
        return self.backends["mock"]

    async def ask(self, target, system, user, **kwargs):
        self.active += 1
        self.peak = max(self.peak, self.active)
        await asyncio.sleep(0.05)
        self.active -= 1
        return "done"


def test_native_nodes_are_serialized(tmp_path):
    root = tmp_path / "p"
    root.mkdir()
    (root / "a.txt").write_bytes(b"x")
    flow = Blueprint(
        name="two",
        parallel=3,
        nodes=[node("a", mode="native"), node("b", mode="native")],
    )

    async def check():
        tools = Slow()
        runtime = Runtime(Store(tmp_path / "db"), tools)
        run = runtime.start(
            Job(template="pipeline", question="test", project=str(root), flow=flow)
        )
        run = await settle(runtime, run)
        assert run.status == "waiting"
        run = await settle(runtime, await runtime.change(run, "approve", node="a"))
        assert run.status == "waiting"
        assert run.steps["a"].state == "completed"
        assert run.steps["b"].reason == "原生执行确认"
        run = await settle(runtime, await runtime.change(run, "approve", node="b"))
        return run, tools

    run, tools = asyncio.run(check())
    assert run.status == "completed", run.error
    assert tools.peak == 1


def test_failed_native_attempt_requires_new_permission_even_with_retries(tmp_path):
    root = tmp_path / "work"
    root.mkdir()
    invocations = []

    def respond(*args):
        invocations.append(args)
        (root / "progress.txt").write_text("started")
        raise RelayError("partial execution")

    async def check():
        runtime = Runtime(Store(tmp_path / "db"), Agent(respond))
        run = await settle(
            runtime, runtime.start(job(node("build", mode="native", retries=3), root=root))
        )
        assert run.status == "waiting"
        run = await settle(runtime, await runtime.change(run, "approve", node="build"))
        assert run.status == "failed" and len(invocations) == 1
        assert run.steps["build"].attempt == 1
        assert run.applied[0].path == "progress.txt"
        run = await settle(runtime, await runtime.change(run, "retry", node="build"))
        assert run.steps["build"].reason == "原生执行确认"
        assert len(invocations) == 1

    asyncio.run(check())


def test_native_excludes_other_nodes(tmp_path):
    root = tmp_path / "p"
    root.mkdir()
    (root / "a.txt").write_bytes(b"x")
    flow = Blueprint(
        name="mixed",
        parallel=2,
        nodes=[node("a", mode="native"), node("b")],
    )

    async def check():
        tools = Slow()
        runtime = Runtime(Store(tmp_path / "db"), tools)
        run = runtime.start(
            Job(template="pipeline", question="test", project=str(root), flow=flow)
        )
        run = await settle(runtime, run)
        if run.status == "waiting":
            run = await settle(runtime, await runtime.change(run, "approve", node="a"))
        return run, tools

    run, tools = asyncio.run(check())
    assert run.status == "completed", run.error
    # 原生节点运行时，只读节点也不会并发访问项目。
    assert tools.peak == 1


def test_sequential_edits_need_separate_grants_and_undo_in_order(tmp_path):
    root = tmp_path / "p"
    root.mkdir()
    path = root / "a.txt"
    path.write_bytes(b"old")

    def reply(system, ctx, opts):
        assert opts["writable"] and opts["folder"] == root
        if "[a]" in system:
            assert path.read_bytes() == b"old"
            path.write_bytes(b"middle")
        else:
            assert path.read_bytes() == b"middle"
            path.write_bytes(b"last")
        return "done"

    async def check():
        rt = Runtime(Store(tmp_path / "db"), Agent(reply))
        run = await settle(
            rt,
            rt.start(
                job(
                    node("a", mode="edit", confirm=True),
                    node("b", "a", mode="native"),
                    root=root,
                )
            ),
        )
        assert path.read_bytes() == b"old"
        for name, expected in (("a", b"middle"), ("a", b"middle"), ("b", b"last")):
            assert run.status == "waiting"
            run = await settle(rt, await rt.change(run, "approve", node=name))
            assert path.read_bytes() == expected
        return run

    run = asyncio.run(check())
    assert run.status == "completed", run.error
    assert [c.after for c in run.applied] == [b"middle", b"last"]
    undo(run)
    assert path.read_bytes() == b"old"


def test_capture_skips_sensitive_and_oversized(tmp_path):
    root = tmp_path / "p"
    root.mkdir()
    (root / "a.txt").write_bytes(b"a")
    (root / "big.bin").write_bytes(b"x" * 1024)
    (root / ".env").write_bytes(b"secret")
    snap = Workspace(root).capture(budget=16)
    assert set(snap.files) == {"a.txt"}
    assert "big.bin" in snap.skipped
    assert ".env" not in snap.files and ".env" not in snap.skipped
    (root / "big.bin").unlink()
    after = Workspace(root).capture(budget=16)
    assert compare(snap.files, after.files, snap.skipped | after.skipped) == []


def test_supervisor_spawns_followup(tmp_path, monkeypatch):
    monkeypatch.setattr("relay.core.pipeline.supervisor.unavailable", lambda backend: "")
    contexts = []

    def reply(system, ctx, opts):
        if "run supervisor" in system:
            contexts.append(ctx)
            if len(contexts) == 1:
                return json.dumps(
                    {
                        "message": "主任务完成，补一个复核节点。",
                        "actions": [
                            {
                                "type": "spawn",
                                "name": "复核",
                                "instruction": "检查结果是否完整",
                                "provider": "mock",
                                "needs": ["a"],
                                "reason": "补一次独立复核",
                            }
                        ],
                    }
                )
            return json.dumps({"message": "复核也完成了。", "actions": []})
        return "done"

    async def check():
        runtime = Runtime(Store(tmp_path / "db"), Agent(reply))
        return await settle(
            runtime,
            runtime.start(
                Job(
                    template="pipeline",
                    question="test",
                    flow=Blueprint(name="f", nodes=[node("a")]),
                    controller=Target(provider="mock"),
                )
            ),
        )

    run = asyncio.run(check())
    assert run.status == "completed", run.error
    assert {item.id for item in run.job.flow.nodes} == {"a", "s1"}
    assert run.steps["s1"].state == "completed"
    assert run.spawned == ["s1"] and run.wakes == 2
    assert run.chat[0].role == "controller"
    assert "新增节点「复核」" in run.chat[0].actions
    assert contexts[0]["nodes"][0]["report"]["summary"] == "done"
    assert "text" not in contexts[0]["nodes"][0]


def test_user_message_after_completion_spawns_revision(tmp_path, monkeypatch):
    monkeypatch.setattr("relay.core.pipeline.supervisor.unavailable", lambda backend: "")
    contexts = []

    def reply(system, ctx, opts):
        if "run supervisor" in system:
            contexts.append(ctx)
            if len(contexts) == 2:
                return json.dumps(
                    {
                        "message": "收到，加一个修订节点。",
                        "actions": [
                            {
                                "type": "spawn",
                                "name": "修订",
                                "instruction": "按用户意见修订结果",
                                "provider": "mock",
                                "needs": ["a"],
                                "reason": "用户要求再检查",
                            }
                        ],
                    }
                )
            return json.dumps({"message": "当前进度正常。", "actions": []})
        return "done"

    async def check():
        runtime = Runtime(Store(tmp_path / "db"), Agent(reply))
        run = await settle(
            runtime,
            runtime.start(
                Job(
                    template="pipeline",
                    question="test",
                    flow=Blueprint(name="f", nodes=[node("a")]),
                    controller=Target(provider="mock"),
                )
            ),
        )
        assert run.status == "completed"
        run = await runtime.message(run.id, "请再检查一遍")
        assert run.status == "running"
        return await settle(runtime, run)

    run = asyncio.run(check())
    assert run.status == "completed", run.error
    assert "s1" in run.steps and run.steps["s1"].state == "completed"
    assert run.wakes == 3
    assert any(line.role == "user" for line in run.chat)
    assert contexts[1]["events"] == ["User messages ×1"]


def test_supervisor_closes_waiting_node(tmp_path, monkeypatch):
    monkeypatch.setattr("relay.core.pipeline.supervisor.unavailable", lambda backend: "")

    def reply(system, ctx, opts):
        if "run supervisor" in system:
            return json.dumps(
                {
                    "message": "这个确认点不再需要了。",
                    "actions": [{"type": "close", "node": "a", "reason": "目标已经达成"}],
                }
            )
        return "ok"

    async def check():
        runtime = Runtime(Store(tmp_path / "db"), Agent(reply))
        return await settle(
            runtime,
            runtime.start(
                Job(
                    template="pipeline",
                    question="test",
                    flow=Blueprint(name="f", nodes=[node("a", confirm=True)]),
                    controller=Target(provider="mock"),
                )
            ),
        )

    run = asyncio.run(check())
    assert run.status == "cancelled"
    assert run.steps["a"].state == "closed"
    assert run.steps["a"].reason == "目标已经达成"


def test_supervisor_revises_failed_node(tmp_path, monkeypatch):
    monkeypatch.setattr("relay.core.pipeline.supervisor.unavailable", lambda backend: "")
    attempts = {"node": 0}

    def reply(system, ctx, opts):
        if "run supervisor" in system:
            if ctx["nodes"][0]["state"] == "failed":
                return json.dumps(
                    {
                        "message": "让节点修正后重试。",
                        "actions": [
                            {
                                "type": "revise",
                                "node": "a",
                                "feedback": "消掉未定义变量后重试",
                            }
                        ],
                    }
                )
            return json.dumps({"message": "已修正。", "actions": []})
        attempts["node"] += 1
        if attempts["node"] == 1:
            raise RelayError("boom")
        return "fixed"

    async def check():
        runtime = Runtime(Store(tmp_path / "db"), Agent(reply))
        return await settle(
            runtime,
            runtime.start(
                Job(
                    template="pipeline",
                    question="test",
                    flow=Blueprint(name="f", nodes=[node("a")]),
                    controller=Target(provider="mock"),
                )
            ),
        )

    run = asyncio.run(check())
    assert run.status == "completed", run.error
    assert run.previous["a"][0].state == "failed"
    assert run.steps["a"].text == "fixed"
    assert "Supervisor request: 消掉未定义变量" in run.notes["a"]
    assert run.wakes == 2


def test_parse_supervisor_tolerates_surrounding_text():
    message, actions = parse_supervisor(
        '这里是说明：{"message":"ok","actions":[{"type":"stop","reason":"完成"}]} 谢谢'
    )
    assert message == "ok"
    assert actions[0]["type"] == "stop"
    message, actions = parse_supervisor("总控暂时只想说话。")
    assert message == "总控暂时只想说话。" and actions == []


def test_supervisor_ignores_invalid_action(tmp_path, monkeypatch):
    monkeypatch.setattr("relay.core.pipeline.supervisor.unavailable", lambda backend: "")

    def reply(system, ctx, opts):
        if "run supervisor" in system:
            return json.dumps(
                {
                    "message": "想加一个节点。",
                    "actions": [
                        {
                            "type": "spawn",
                            "name": "错误节点",
                            "instruction": "不会执行",
                            "provider": "missing",
                            "needs": [],
                        }
                    ],
                }
            )
        return "done"

    async def check():
        runtime = Runtime(Store(tmp_path / "db"), Agent(reply))
        return await settle(
            runtime,
            runtime.start(
                Job(
                    template="pipeline",
                    question="test",
                    flow=Blueprint(name="f", nodes=[node("a")]),
                    controller=Target(provider="mock"),
                )
            ),
        )

    run = asyncio.run(check())
    assert run.status == "completed", run.error
    assert "spawn 动作未执行" in run.chat[0].actions[0]


def test_remove_unstarted_spawned_node(tmp_path):
    flow = Blueprint(name="f", nodes=[node("a"), node("b")])
    job = Job(template="pipeline", question="test", flow=flow)
    run = Run(job=job, status="completed")
    run.steps["a"] = Step(
        title="a", source="mock", state="completed", text="done", finished=time.time()
    )
    run.spawned = ["b"]
    store = Store(tmp_path / "db")
    store.save(run)

    async def check():
        runtime = Runtime(store, Agent(lambda *_: "ok"))
        updated = await runtime.change(run.id, "remove", node="b")
        with pytest.raises(RelayError):
            await runtime.change(run.id, "remove", node="a")
        return updated

    updated = asyncio.run(check())
    assert {item.id for item in updated.job.flow.nodes} == {"a"}
    assert updated.spawned == []
    assert updated.plan_version == 2


def test_git_checkpoint_keeps_worktree(tmp_path):
    if not shutil.which("git"):
        pytest.skip("需要 git")
    root = tmp_path / "p"
    root.mkdir()
    (root / "a.txt").write_text("one", encoding="utf-8")

    def git(*args):
        return subprocess.run(
            [
                "git",
                "-c",
                "user.name=test",
                "-c",
                "user.email=test@example.invalid",
                *args,
            ],
            cwd=root,
            capture_output=True,
            check=True,
            text=True,
        ).stdout

    git("init")
    git("add", ".")
    git("commit", "-m", "init")
    (root / "a.txt").write_text("two", encoding="utf-8")
    (root / "new.txt").write_text("new", encoding="utf-8")
    head = git("rev-parse", "HEAD").strip()
    sha = checkpoint(root, "run-1")
    assert sha and sha != head
    # 检查点只创建对象，不动工作区、索引或 HEAD。
    assert (root / "a.txt").read_text(encoding="utf-8") == "two"
    assert (root / "new.txt").exists()
    assert git("rev-parse", "HEAD").strip() == head
    assert git("show", f"{sha}:a.txt").strip() == "two"
    (root / "a.txt").write_text("three", encoding="utf-8")
    assert restore_checkpoint(root, sha)
    assert (root / "a.txt").read_text(encoding="utf-8") == "two"
    assert (root / "new.txt").exists()


def test_run_records_checkpoint(tmp_path):
    if not shutil.which("git"):
        pytest.skip("需要 git")
    root = tmp_path / "p"
    root.mkdir()
    (root / "a.txt").write_text("one", encoding="utf-8")

    def git(*args):
        subprocess.run(
            [
                "git",
                "-c",
                "user.name=test",
                "-c",
                "user.email=test@example.invalid",
                *args,
            ],
            cwd=root,
            capture_output=True,
            check=True,
        )

    git("init")
    git("add", ".")
    git("commit", "-m", "init")

    async def check():
        runtime = Runtime(Store(tmp_path / "db"), Agent(lambda *_: "ok"))
        first = job(node("a"), root=root)
        first.checkpoint = True
        return await settle(runtime, runtime.start(first))

    run = asyncio.run(check())
    assert run.status == "completed", run.error
    assert len(run.checkpoint) >= 7


def test_same_project_runs_are_blocked(tmp_path):
    root = tmp_path / "p"
    root.mkdir()

    async def check():
        runtime = Runtime(Store(tmp_path / "db"), Agent(lambda *_: "ok"))
        first = runtime.start(job(node("a"), root=root))
        with pytest.raises(RelayError):
            runtime.start(job(node("b"), root=root))
        return await settle(runtime, first)

    run = asyncio.run(check())
    assert run.status == "completed", run.error


class Batched:
    """两个节点在同一刻完成，验证总控只被唤醒一次。"""

    def __init__(self):
        self.backends = {"mock": Backend(kind="codex", label="test")}
        self.barrier = asyncio.Barrier(2)
        self.controllers = 0

    def resolve(self, target):
        return self.backends["mock"]

    async def ask(self, target, system, user, **kwargs):
        if "run supervisor" in system:
            self.controllers += 1
            return json.dumps({"message": "ok", "actions": []})
        await self.barrier.wait()
        return "node"


def test_simultaneous_nodes_wake_supervisor_once(tmp_path):
    flow = Blueprint(name="batch", parallel=2, nodes=[node("a"), node("b")])

    async def check():
        tools = Batched()
        runtime = Runtime(Store(tmp_path / "db"), tools)
        run = runtime.start(
            Job(
                template="pipeline",
                question="test",
                flow=flow,
                controller=Target(provider="mock"),
            )
        )
        return await settle(runtime, run), tools

    run, tools = asyncio.run(check())
    assert run.status == "completed", run.error
    assert tools.controllers == 1
    assert run.wakes == 1


def test_direct_upstream_is_not_truncated(tmp_path):
    long_text = "长" * 40000
    seen = {}

    def reply(system, ctx, opts):
        if "[b]" in system:
            seen["output"] = ctx["upstream"]["a"]["output"]
            return "ok"
        return long_text

    async def check():
        runtime = Runtime(Store(tmp_path / "db"), Agent(reply))
        return await settle(runtime, runtime.start(job(node("a"), node("b", "a"))))

    run = asyncio.run(check())
    assert run.status == "completed", run.error
    assert len(seen["output"]) == 40000


def test_message_rejected_after_wake_cap(tmp_path):
    flow = Blueprint(name="f", nodes=[node("a")])
    job = Job(
        template="pipeline",
        question="test",
        flow=flow,
        controller=Target(provider="mock"),
    )
    run = Run(job=job, status="completed", wakes=MAX_WAKES)
    store = Store(tmp_path / "db")
    store.save(run)

    async def check():
        runtime = Runtime(store, Agent(lambda *_: "ok"))
        with pytest.raises(RelayError):
            await runtime.message(run.id, "继续")

    asyncio.run(check())


class NativeCancel:
    """原生调用写入文件后一直等待，用于验证取消时仍记录撤销快照。"""

    def __init__(self):
        self.backends = {"mock": Backend(kind="codex", label="test")}
        self.written = asyncio.Event()

    def resolve(self, target):
        return self.backends["mock"]

    async def ask(self, target, system, user, **kwargs):
        folder = kwargs.get("folder")
        (folder / "cancelled.txt").write_bytes(b"partial")
        self.written.set()
        await asyncio.sleep(30)
        return "done"


def test_cancelled_native_still_records_changes(tmp_path):
    root = tmp_path / "p"
    root.mkdir()
    (root / "a.txt").write_bytes(b"x")

    async def check():
        tools = NativeCancel()
        runtime = Runtime(Store(tmp_path / "db"), tools)
        run = await settle(
            runtime,
            runtime.start(job(node("a", mode="native"), root=root)),
        )
        run = await runtime.change(run, "approve", node="a")
        await asyncio.wait_for(tools.written.wait(), 5)
        run = await runtime.change(run, "cancel")
        return run

    run = asyncio.run(check())
    assert run.status == "cancelled"
    assert [c.path for c in run.applied] == ["cancelled.txt"]
    undo(run)
    assert not (root / "cancelled.txt").exists()


def test_planner_checks_native_backend(monkeypatch):
    monkeypatch.setattr("relay.core.pipeline.planner.unavailable", lambda backend: "")

    async def check():
        plan = Blueprint(name="flow", nodes=[node("a", mode="native")])
        coder = Agent(lambda *_: plan.model_dump_json())
        coder.backends = {"mock": Backend(kind="opencode", label="OpenCode")}
        result = await plan_graph(coder, Target(provider="mock"), "{}")
        assert result.nodes[0].mode == "native"

    asyncio.run(check())


def test_selected_agent_only_fills_unspecified_model_choices():
    selected = Target(provider="mock", model="deepseek/selected", reasoning="high")
    graph = Blueprint(name="test", nodes=[node("base"), node("fixed"), node("other")])
    graph.nodes[1].target.model = "other/model"
    graph.nodes[2].target = Target(provider="other")
    graph.inherit_selection(selected)
    assert graph.nodes[0].target == selected
    assert (
        graph.nodes[1].target.model == "other/model" and graph.nodes[1].target.reasoning == ""
    )
    assert graph.nodes[2].target.model == ""


def test_orchestration_prompts_match_user_language(monkeypatch):
    from relay.core.drafts import CONSULT
    from relay.core.pipeline import prompts as pipeline_prompts

    monkeypatch.setattr("relay.core.pipeline.planner.unavailable", lambda backend: "")
    for prompt in (
        CONSULT,
        pipeline_prompts.INSTRUCTIONS,
        pipeline_prompts.READ,
        pipeline_prompts.NATIVE,
        pipeline_prompts.SUPERVISOR,
    ):
        assert "user's language" in prompt
        assert "JSON keys" in prompt
        assert "enum values" in prompt

    captured = []

    def capture(system, ctx, opts):
        captured.append(system)
        return Blueprint(name="flow", nodes=[node("a")]).model_dump_json()

    async def check():
        coder = Agent(capture)
        coder.backends = {"mock": Backend(kind="codex", label="Codex")}
        await plan_graph(coder, Target(provider="mock"), "{}")

    asyncio.run(check())
    assert len(captured) == 1
    assert "workflow planner" in captured[0]
    assert "user's language" in captured[0]
    assert "JSON keys" in captured[0]
