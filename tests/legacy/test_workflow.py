"""以假服务覆盖完整流程，不需要模型账号。"""

import asyncio
import io
import json
import subprocess
import sys
from zipfile import ZipFile

import pytest

from relay.core.artifacts import bundle
from relay.core.runtime import Runtime
from relay.core.state import Job, Run, Step, Store
from relay.legacy.demo import PLAN
from relay.providers import Backend, RelayError, Target


class FakeModels:
    def __init__(self):
        self.requests = []
        self.fail_once = ""
        self.spec = PLAN

    def resolve(self, target):
        return Backend(label="test", kind="codex")

    async def ask(self, target, prompt, user):
        self.requests.append((target.provider, prompt, json.loads(user)))
        await asyncio.sleep(0)
        if self.fail_once and self.fail_once in prompt:
            self.fail_once = ""
            raise RelayError("模拟限流")
        if "JSON 对象" in prompt:
            return json.dumps(self.spec)
        return f"output-{target.provider}"


@pytest.fixture
def runtime(tmp_path):
    return Runtime(Store(tmp_path / "runs.db"), FakeModels())


def question(template="research"):
    roles = {role: Target(provider=role) for role in ("a", "b", "editor")}
    return Job(template=template, question="如何分配？", roles=roles)


async def settled(runtime, run):
    await runtime.active[run.id]
    return runtime.store.get(run.id)


@pytest.mark.parametrize("template", ["optimization", "research", "mcm"])
def test_approval_and_independent_proposals(runtime, template):
    async def check():
        run = await settled(runtime, runtime.start(question(template)))
        requests = runtime.providers.requests
        assert run.status == "waiting" and "draft" not in run.steps
        assert "experiment" not in run.steps
        assert requests[0][2] == requests[1][2] == {"任务": "如何分配？"}
        assert requests[2][2]["B · 备选方案"] == "output-b"
        assert requests[3][2]["A · 基线方案"] == "output-a"
        assert requests[4][0] == "editor"
        await runtime.change(run, "approve")
        with pytest.raises(RelayError):
            await runtime.change(runtime.store.get(run.id), "approve")
        run = await settled(runtime, run)
        assert run.status == "completed" and run.approved
        assert {"review_a", "review_b", "check_a", "check_b", "final"} <= run.steps.keys()
        assert "B · 审稿" in json.loads(run.steps["final"].context)
        assert len(requests) == (12 if template == "optimization" else 11)
        if template == "optimization":
            assert "枚举与可行性检验" in json.loads(run.steps["draft"].context)
        else:
            assert "experiment" not in run.steps

    asyncio.run(check())


def test_no_feasible_solution_stops_before_writing(runtime):
    async def check():
        runtime.providers.spec = {**PLAN, "constraints": ["worst <= 24"]}
        run = await settled(runtime, runtime.start(question("optimization")))
        await runtime.change(run, "approve")
        run = await settled(runtime, run)
        assert run.status == "infeasible"
        assert "draft" not in run.steps
        assert len(runtime.providers.requests) == 6

    asyncio.run(check())


def test_restart_approval_and_retry_skips_paid_work(runtime):
    async def check():
        run = await settled(runtime, runtime.start(question()))
        store = Store(runtime.store.file)
        run = store.get(run.id)
        assert run.status == "waiting"
        runtime.providers.fail_once = "综合两份"
        await runtime.change(run, "approve")
        run = await settled(runtime, run)
        assert run.status == "failed" and "模拟限流" in run.error
        previous = len(runtime.providers.requests)
        await runtime.change(run, "retry")
        run = await settled(runtime, run)
        assert run.status == "completed"
        assert len(runtime.providers.requests) == previous + 3

    asyncio.run(check())


def test_cancel_and_recover(runtime):
    async def check():
        run = runtime.start(Job(template="demo"))
        await asyncio.sleep(0.02)
        cancelled = await runtime.change(run, "cancel")
        assert cancelled.status == "cancelled"
        assert not runtime.active
        assert all(s.state == "cancelled" for s in cancelled.steps.values())

    asyncio.run(check())
    crashed = Run(job=question(), steps={"idea_a": Step(title="A", source="test")})
    runtime.store.save(crashed)
    recovered = Store(runtime.store.file).get(crashed.id)
    assert recovered.status == "cancelled"
    assert recovered.steps["idea_a"].state == "cancelled"


def test_export_reproduces_results(runtime, tmp_path):
    async def check():
        run = await settled(runtime, runtime.start(question("optimization")))
        await runtime.change(run, "approve")
        ready = await settled(runtime, run)
        return bundle(ready)

    with ZipFile(io.BytesIO(asyncio.run(check()))) as archive:
        assert {"paper.md", "results.csv", "usage.md", "run.json"} <= set(archive.namelist())
        for filename in ("experiment.json", "experiment.py"):
            (tmp_path / filename).write_bytes(archive.read(filename))
        completed = subprocess.run(
            [sys.executable, "experiment.py"],
            cwd=tmp_path,
            capture_output=True,
            check=True,
            timeout=10,
        )
        assert json.loads(completed.stdout) == json.loads(archive.read("results.json"))
        assert (tmp_path / "results.csv").read_bytes() == archive.read("results.csv")
