import asyncio
import json

import pytest

from relay.core.recovery import omit_failed, omittable
from relay.core.results import report_markdown
from relay.core.review import review_flow
from relay.core.runtime import Runtime
from relay.core.state import Job, Run, Step, Store
from relay.providers import Backend, RelayError, Target


class RecordingTeam:
    backends = {"mock": Backend(kind="codex", label="Mock")}

    def __init__(self):
        self.calls = []

    def resolve(self, target):
        return self.backends[target.provider]

    async def ask(self, target, system, user, **kwargs):
        body = json.loads(user)
        self.calls.append((target.model, body))
        if target.model == "A" and not body["upstream"]:
            kwargs["usage"](17)
            raise RelayError("A failed")
        kwargs["usage"](10)
        return "output-" + target.model


def review_job():
    a, b, c = (Target(provider="mock", model=x) for x in "ABC")
    return Job(template="pipeline", question="compare", flow=review_flow([a, b], c))


def test_review_can_continue_using_remaining_evidence(tmp_path):
    async def check():
        team = RecordingTeam()
        rt = Runtime(Store(tmp_path / "db"), team)
        run = rt.start(review_job())
        await rt.active[run.id]
        assert run.status == "failed"
        assert omittable(run, "idea_1") == ("idea_1", "review_2")
        assert len(team.calls) == 3
        recovered = await rt.change(run, "omit", node="idea_1")
        await rt.active[run.id]
        saved = rt.store.get(recovered.id)
        assert saved.status == "completed"
        assert len(team.calls) == 4
        assert saved.tokens == 47
        assert saved.previous["idea_1"][0].error == "A failed"
        assert saved.steps["review_2"].state == "skipped"
        assert set(team.calls[-1][1]["upstream"]) == {"idea_2", "review_1"}
        assert set(team.calls[-1][1]["skipped_upstream"]) == {"idea_1", "review_2"}
        assert "未参与汇总的分支" in report_markdown(saved)

    asyncio.run(check())


@pytest.mark.parametrize("edit", ["edit", "native"])
def test_write_capable_workflows_cannot_bypass_a_failure(edit):
    run = Run(job=review_job(), status="failed")
    run.steps["idea_1"] = Step(title="A", state="failed", source="mock")
    run.steps["idea_2"] = Step(title="B", state="completed", source="mock", text="ready")
    run.job.flow.nodes[-1].mode = edit
    assert not omittable(run, "idea_1")
    with pytest.raises(RelayError):
        omit_failed(run, "idea_1")
    assert not run.previous


def test_no_skipping_when_every_branch_failed():
    run = Run(job=review_job(), status="failed")
    run.steps["idea_1"] = Step(title="A", state="failed", source="mock")
    run.steps["idea_2"] = Step(title="B", state="failed", source="mock")
    assert not omittable(run, "idea_1")
    assert not omittable(run, "idea_2")


def test_empty_completed_response_cannot_support_partial_review():
    run = Run(job=review_job(), status="failed")
    run.steps["idea_1"] = Step(title="A", state="failed", source="mock")
    run.steps["idea_2"] = Step(title="B", state="completed", source="mock", text="  ")
    assert not omittable(run, "idea_1")
    run.steps["idea_2"].report.summary = "已验证的结果"
    assert omittable(run, "idea_1") == ("idea_1", "review_2")


def test_skip_waiting_does_not_count_cost_twice(tmp_path, monkeypatch):
    run = Run(job=review_job(), status="waiting")
    run.steps["idea_1"] = Step(title="A", state="waiting", source="mock", tokens=25)
    rt = Runtime(Store(tmp_path / "d"), RecordingTeam())
    monkeypatch.setattr(rt, "launch", lambda _: None)
    rt.transition(run, "skip", "", "idea_1")
    assert run.tokens == 25
