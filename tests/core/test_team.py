"""用真 Git 仓库与可控 CLI 检验隔离、协作和回执。"""

import asyncio
import json

import pytest

from relay.core.runtime import Runtime
from relay.core.state import Store
from relay.core.team import protocol
from relay.core.team.git import Branches, git
from relay.core.team.models import Assignment, Roster, Work
from relay.core.turn import Selection, Turn
from relay.providers import Backend, RelayError, Target


def assignment(n):
    return dict(
        member=n,
        title=f"功能{n}",
        goal=f"新增 {n}.txt",
        paths=[f"{n}.txt"],
        acceptance="文件存在",
    )


class Agents:
    def __init__(self):
        self.calls = []
        self.plan = dict(message="可以分别实施", tasks=[assignment(1), assignment(2)])
        self.hold = asyncio.Event()
        self.hold.set()
        self.author_started = asyncio.Event()
        self.reject = False
        self.wrong = False
        self.outside = False

    def resolve(self, target):
        return Backend(kind=target.provider, label=target.provider)

    async def ask(self, target, system, user, *, folder, writable, **kwargs):
        data = json.loads(user)
        self.calls.append((target.provider, folder, writable))
        kwargs["usage"](7)
        if system == protocol.LEAD:
            assert not writable
            return json.dumps(self.plan)
        if system == protocol.AUTHOR:
            assert writable
            n = data["task"]["member"]
            (folder / f"{n}.txt").write_text(
                "fixed" if data["feedback"] else "new", encoding="utf8"
            )
            if self.outside:
                (folder / "extra.txt").write_text("outside", encoding="utf8")
            if n == 1:
                self.author_started.set()
                await self.hold.wait()
            return "作者报告"
        assert system == protocol.REVIEW and not writable
        assert data["commit"] == git(folder, "rev-parse", "HEAD")
        assert "txt" in data["patch"] and data["patch_complete"] is True
        return json.dumps(
            dict(
                decision="changes" if self.reject else "approve",
                commit="0" * 40 if self.wrong else data["commit"],
                evidence="测试证据",
            )
        )


@pytest.fixture()
def world(tmp_path):
    root = tmp_path / "项目 A"
    root.mkdir()
    git(root, "init", "-b", "main")
    (root / "original.txt").write_text("initial", encoding="utf8")
    git(root, "add", ".")
    git(root, "commit", "-m", "base")
    agents = Agents()
    runtime = Runtime(Store(tmp_path / "db.sqlite"), agents)
    lead = Target(provider="codex")
    run = runtime.session(str(root), lead)
    turn = Turn(
        kind="team",
        text="分工",
        selection=Selection.from_run(run),
        roster=Roster(
            members=[lead, Target(provider="agy")], reviewer=Target(provider="claude")
        ),
    )
    return runtime, agents, run.id, turn, Branches(str(root), run.id)


async def wait(rt):
    await asyncio.wait_for(asyncio.gather(*rt.teams.tasks), 90)


def test_parallel_delivery(world):
    rt, agents, key, turn, repo = world

    async def run():
        before = git(repo.root, "rev-parse", "HEAD")
        planned = await rt.teams.talk(key, turn)
        assert len(agents.calls) == 1 and not repo.home.exists()
        rt.teams.control(key, planned.team.revision, "start", [1, 2])
        assert rt.project_busy(str(repo.root))
        await wait(rt)
        saved = rt.store.get(key)
        assert [w.phase for w in saved.team.work] == ["done", "done"], saved.team.work
        assert git(repo.root, "rev-parse", "HEAD") == before
        assert not git(repo.root, "status", "--porcelain")
        assert not (repo.folder(1) / "2.txt").exists()
        for n in [1, 2]:
            assert (repo.folder() / f"{n}.txt").read_text() == "new"
        assert {a for a, _, write in agents.calls if write} == {"codex", "agy"}
        assert saved.tokens == 35
        assert not rt.project_busy(str(repo.root))
        agents.plan = {"message": "集成检查"}
        await rt.teams.talk(key, turn)
        assert agents.calls[-1] == ("codex", repo.folder(), False)

    asyncio.run(run())


def test_pause_only_one_then_resume(world):
    rt, agents, key, turn, repo = world

    async def run():
        agents.hold.clear()
        first = await rt.teams.talk(key, turn)
        rt.teams.control(key, first.team.revision, "start", [1, 2])
        await asyncio.wait_for(agents.author_started.wait(), 15)
        agents.plan = dict(message="暂停第一项", pause=[1])
        await rt.teams.talk(key, turn)
        await wait(rt)
        team = rt.store.get(key).team
        assert [w.phase for w in team.work] == ["paused", "done"]
        assert (repo.folder(1) / "1.txt").exists()
        agents.hold.set()
        updated = rt.teams.control(key, team.revision, "author", [1], Target(provider="claude"))
        assert updated.team.work[0].handoffs
        with pytest.raises(RelayError, match="已更新"):
            rt.teams.control(key, team.revision, "start", [1])
        rt.teams.control(key, updated.team.revision, "start", [1])
        await wait(rt)
        assert all(w.phase == "done" for w in rt.store.get(key).team.work)

    asyncio.run(run())


@pytest.mark.parametrize("failure", ["reject", "wrong", "outside"])
def test_gate_and_rework(world, failure):
    rt, agents, key, turn, repo = world

    async def run():
        setattr(agents, failure, True)
        first = await rt.teams.talk(key, turn)
        rt.teams.control(key, first.team.revision, "start", [1])
        await wait(rt)
        team = rt.store.get(key).team
        item = team.work[0]
        assert item.phase == ("changes" if failure == "reject" else "blocked"), item
        assert git(repo.folder(), "rev-parse", "HEAD") == team.base
        if failure == "outside":
            assert not item.commit and "extra.txt" in item.error
            return
        setattr(agents, failure, False)
        action = "review" if failure == "wrong" else "start"
        rt.teams.control(key, team.revision, action, [1])
        await wait(rt)
        final = rt.store.get(key).team.work[0]
        assert final.phase == "done", final
        assert (final.commit == item.commit) == (action == "review")

    asyncio.run(run())


def test_reject_overlap_and_dirty_baseline(world):
    rt, agents, key, turn, repo = world
    agents.plan["tasks"][1]["paths"] = ["1.txt"]
    with pytest.raises(RelayError, match="overlapping"):
        asyncio.run(rt.teams.talk(key, turn))
    (repo.root / "original.txt").write_text("mine")
    with pytest.raises(RelayError, match="未提交"):
        asyncio.run(rt.teams.talk(key, turn))
    assert not repo.home.exists()


def test_reopen_interrupted_team_never_auto_runs(world):
    rt, agents, key, turn, _ = world
    run = asyncio.run(rt.teams.talk(key, turn))
    run.team.work[0].phase = "working"
    rt.store.save(run)
    reopened = Store(rt.store.file)
    restored = reopened.get(key)
    assert restored.team.work[0].phase == "paused"
    assert restored.team.work[1].phase == "proposed"
    assert reopened.history()[0]["status"] == "waiting"
    assert len(agents.calls) == 1


def test_conflict_does_not_leave_dirty_integration(world):
    from relay.core.team.models import Verdict

    rt, _, key, turn, repo = world
    team = asyncio.run(rt.teams.talk(key, turn)).team
    folder = repo.checkout(0, team.base)
    for item in team.work:
        item.spec.paths = ["original.txt"]
        path = repo.checkout(item.number, item.base)
        (path / "original.txt").write_text(f"version {item.number}\n", encoding="utf8")
        item.commit = repo.snapshot(item)
        item.reviews.append(Verdict(decision="approve", commit=item.commit, evidence="ok"))
    first = repo.integrate(team.work[0], team.base)
    with pytest.raises(RelayError, match="merge-tree"):
        repo.integrate(team.work[1], first)
    assert git(folder, "rev-parse", "HEAD") == first
    assert not git(folder, "status", "--porcelain")
    assert (folder / "original.txt").read_text() == "version 1\n"
    assert (repo.root / "original.txt").read_text() == "initial"


def test_only_read_verified_commit_can_be_integrated(world):
    from relay.core.team.models import Verdict

    rt, _, key, turn, repo = world
    team = asyncio.run(rt.teams.talk(key, turn)).team
    repo.checkout(0, team.base)
    item = team.work[0]
    path = repo.checkout(1, team.base)
    (path / "1.txt").write_text("file")
    item.commit = repo.snapshot(item)
    item.reviews.append(Verdict(decision="approve", commit=item.commit, evidence="ok"))
    (path / "1.txt").write_text("unreviewed")
    with pytest.raises(RelayError, match="新修改"):
        repo.integrate(item, team.head)
    assert git(repo.folder(), "rev-parse", "HEAD") == team.base


@pytest.mark.parametrize(
    ("content", "complete"),
    [(b"small\n", True), (b"x" * 4000, False), (b"x\n" * 161, False), (b"x\0y", False)],
)
def test_review_patch_completeness(world, content, complete):
    _, _, _, turn, repo = world
    base = repo.baseline()
    folder = repo.checkout(1, base)
    target = turn.selection.target
    item = Work(
        number=1,
        base=base,
        author=target,
        reviewer=target,
        spec=Assignment(title="edit", goal="edit", paths=["original.txt"], acceptance="check"),
    )
    (folder / "original.txt").write_bytes(content)
    item.commit = repo.snapshot(item)
    _, patch, is_complete = repo.evidence(item)
    assert is_complete is complete
    assert len(patch) <= 3600
    if complete:
        assert patch.endswith("+small\n")


def test_team_prompts_are_english_and_require_matching_user_language():
    for prompt in (protocol.LEAD, protocol.READ, protocol.AUTHOR, protocol.REVIEW):
        assert "user's language" in prompt
        assert "JSON keys" in prompt
        assert "enum values" in prompt
    assert '"mode":"read"' in protocol.LEAD and "`write`" in protocol.LEAD
    assert "`approve`" in protocol.REVIEW and "`changes`" in protocol.REVIEW
    assert "patch_complete" in protocol.REVIEW
