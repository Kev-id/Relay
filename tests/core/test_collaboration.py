"""不连接外部模型，检查服务边界、调度次数和重试后的执行范围。"""

import asyncio
import json
import sys
from collections import Counter
from io import BytesIO
from zipfile import ZipFile

import pytest

from relay.core.artifacts import bundle
from relay.core.blueprint import Blueprint, Node, ReviewTrigger
from relay.core.pipeline import split_report
from relay.core.pipeline.runner import skip_reason
from relay.core.results import outputs, report_markdown
from relay.core.retrospective import retrospective
from relay.core.review import review_flow
from relay.core.runtime import Runtime
from relay.core.state import ChatLine, Job, Report, Run, Step, Store
from relay.providers import Backend, Providers, RelayError, Target


def test_three_cli_protocols_arbitrate_in_one_run(tmp_path, monkeypatch):
    """两个独立 CLI 子进程交叉审阅，OpenCode 接收完整终审输入。"""
    script = tmp_path / "模拟协作 cli.py"
    script.write_text(
        """import json, sys
body = sys.stdin.buffer.read().decode("utf-8")
if "run" in sys.argv:
    assert "deepseek/demo" in sys.argv and "plan" in sys.argv
    assert all(value in body for value in ("独立答案A","独立答案B","核查了B","核查了A"))
    print(json.dumps({"type":"text","part":{"text":"保留双方证据"}}))
    print(json.dumps({"type":"step_finish","part":{"reason":"stop"}}))
    sys.exit()
codex = "exec" in sys.argv
name = "A" if codex else "B"
other = "B" if codex else "A"
review = "只根据用户要求" in body
if review:
    assert "独立答案" + other in body and "独立答案" + name not in body
    answer = "核查了" + other
else:
    assert "独立答案" not in body
    answer = "独立答案" + name
if codex:
    print(json.dumps({"type":"item.completed","item":{"type":"agent_message","text":answer}}))
    print(json.dumps({"type":"turn.completed"}))
else:
    print(json.dumps({"subtype":"success","result":answer}))
""",
        encoding="utf-8",
    )

    def command(_):
        return [sys.executable, str(script)]

    monkeypatch.setattr("relay.providers.base.cli_command", command)
    monkeypatch.setattr("relay.providers.cli.cli_command", command)
    backends = {
        "one": Backend(label="Codex", kind="codex"),
        "two": Backend(label="Claude", kind="claude"),
        "judge": Backend(label="OpenCode", kind="opencode", model="deepseek/demo"),
    }

    async def main():
        rt = Runtime(Store(tmp_path / "db"), Providers(backends))
        chair = Target(provider="judge")
        flow = review_flow([Target(provider="one"), Target(provider="two")], chair)
        run = rt.session(controller=chair, supervision="manual")
        rt.edit_plan(run.id, flow)
        return await settle(rt, rt.begin(run.id, "比较技术方案"))

    result = asyncio.run(main())
    assert result.status == "completed", result.error
    assert result.steps["conclusion"].text == "保留双方证据"


class Simulated:
    def __init__(self):
        self.backends = {
            key: Backend(label=key, kind="codex") for key in ("alice", "bob", "chair", "backup")
        }
        self.requests = []
        self.peak = self.in_use = 0
        self.actions = []
        self.fail = set()

    def resolve(self, target):
        return self.backends[target.provider]

    async def ask(self, target, system, user, **opts):
        self.requests.append((target.provider, json.loads(user)))
        self.in_use += 1
        self.peak = max(self.peak, self.in_use)
        await asyncio.sleep(0.005)
        self.in_use -= 1
        if opts.get("usage"):
            opts["usage"](7)
        if target.provider in self.fail:
            raise RelayError("模拟服务超时")
        if "run supervisor" in system:
            return json.dumps({"message": "已核对", "actions": self.actions})
        return f"具体证据 {target.provider}"


def team():
    return review_flow(
        [Target(provider="alice"), Target(provider="bob")], Target(provider="chair")
    )


async def settle(rt, run):
    await asyncio.wait_for(rt.active[run.id], 5)
    return rt.store.get(run.id)


def test_only_the_author_of_a_challenged_claim_responds(tmp_path):
    check = {
        "claim": "排序稳定可以保证名单不变",
        "basis": "两套名次的相关系数为 0.967，但前三换了一项",
        "status": "反例",
        "impact": "单独比较入选名单",
    }

    class Replay(Simulated):
        async def ask(self, target, system, user, **opts):
            answer = await super().ask(target, system, user, **opts)
            upstream = json.loads(user).get("upstream", {})
            if list(upstream) == ["idea_1"]:
                return "质疑 A<report>" + json.dumps({"checks": [check]}) + "</report>"
            if list(upstream) == ["idea_2"]:
                ok = {**check, "status": "支持", "claim": "B 已检验名单"}
                return "支持 B<report>" + json.dumps({"checks": [ok]}) + "</report>"
            if "response_1" in upstream:
                return "保留名单检验"
            return answer

    client = Replay()
    rt = Runtime(Store(tmp_path / "history.db"), client)
    chair = Target(provider="chair")
    members = [Target(provider=name) for name in ("alice", "bob")]
    flow = review_flow(members, chair, respond=True)

    async def main():
        job = Job(
            template="pipeline",
            question="比较",
            flow=flow,
            controller=chair,
            supervision="milestone",
        )
        return await settle(rt, rt.start(job))

    run = asyncio.run(main())
    assert run.status == "completed", run.error
    assert run.steps["response_1"].state == "completed"
    assert run.steps["response_2"].state == "skipped"
    assert len(client.requests) == 7  # 两份方案、两次复核、一次回应、终审、总控汇报
    person, response = client.requests[4]
    assert person == "alice" and set(response["upstream"]) == {"idea_1", "review_2"}
    assert response["upstream"]["review_2"]["report"]["checks"] == [check]
    decision = client.requests[5][1]
    assert set(decision["upstream"]) == {
        "idea_1",
        "idea_2",
        "review_1",
        "review_2",
        "response_1",
    }
    assert "response_2" in decision["skip_reasons"]
    controller = client.requests[6][1]
    assert controller["nodes"][3]["report"]["checks"] == [check]
    assert "0.967" in retrospective(run) and "0.967" in report_markdown(run)
    assert "保留名单检验" in retrospective(run)
    assert "upstream" not in retrospective(run)
    with pytest.raises(ValueError):
        review_flow(members * 2, chair, respond=True)


def test_handoff_ignores_quoted_or_malformed_checks_and_limits_size():
    quoted = '示例 <report>{"summary":"example"}</report> 引用结束'
    check = {"claim": "A", "basis": "原始表", "status": "待核"}
    report = {"summary": "正文摘要", "checks": [{}, check, {"status": "通过"}]}
    body, saved = split_report(quoted + "\n<report>" + json.dumps(report) + "</report>")
    assert body == quoted and saved.summary == "正文摘要"
    assert saved.brief()["checks"] == [check]
    assert split_report(quoted)[0] == quoted
    report["checks"] = [check] * 10
    _, saved = split_report("<report>" + json.dumps(report) + "</report>")
    assert len(saved.checks) == 3


def test_only_explicit_actionable_checks_can_trigger_responses():
    author = Node(id="a", name="A", target=Target(provider="alice"), instruction="propose")
    response = Node(
        id="r",
        name="回应",
        target=author.target,
        needs=["a", "b"],
        when=ReviewTrigger(review="b"),
        instruction="reply",
    )
    check = {"claim": "有效", "basis": "缺少原始材料", "status": "待核"}
    steps = {
        key: Step(title=key, source="stub", state="completed", text="反例与待核均在正文")
        for key in response.needs
    }
    assert skip_reason(response, steps)
    steps["b"].report = Report(checks=[check])
    assert skip_reason(response, steps)
    steps["b"].report = Report(checks=[{**check, "impact": "改变推荐"}])
    assert not skip_reason(response, steps)
    steps["a"].state = "skipped"
    assert skip_reason(response, steps)
    response.needs = ["a"]
    with pytest.raises(ValueError, match="复核节点"):
        Blueprint(name="bad", nodes=[author, response])


def test_distant_evidence_keeps_source_without_cross_branch_leaks(tmp_path):
    class Chain(Simulated):
        async def ask(self, target, system, user, **opts):
            await super().ask(target, system, user, **opts)
            report = {
                "summary": target.model,
                "risks": ["缺少来源"],
                "checks": [{"claim": target.model, "status": "待核", "basis": "缺样本"}],
            }
            return "不必跨层复制" + target.model + "<report>" + json.dumps(report) + "</report>"

    client = Chain()
    rt = Runtime(Store(tmp_path / "db"), client)
    nodes = [
        Node(
            id=key,
            name=key,
            instruction="task",
            needs=deps,
            target=Target(provider="alice", model=key),
        )
        for key, deps in [
            ("original", []),
            ("private", []),
            ("review", ["original"]),
            ("end", ["review"]),
        ]
    ]

    async def main():
        flow = Blueprint(name="chain", nodes=nodes)
        return await settle(rt, rt.start(Job(template="pipeline", flow=flow, question="比较")))

    run = asyncio.run(main())
    ctx = run.steps["end"].context
    assert "private" not in ctx and "不必跨层复制original" not in ctx
    report = json.loads(ctx)["earlier_summaries"]["original"]
    assert report["checks"][0]["basis"] == "缺样本" and report["risks"] == ["缺少来源"]


def test_no_check_no_paid_response_even_if_text_mentions_a_challenge(tmp_path):
    client = Simulated()
    members = [Target(provider="alice"), Target(provider="bob")]
    flow = review_flow(members, Target(provider="chair"), respond=True)
    rt = Runtime(Store(tmp_path / "db"), client)

    async def main():
        return await settle(rt, rt.start(Job(template="pipeline", question="反例", flow=flow)))

    run = asyncio.run(main())
    assert run.status == "completed" and len(client.requests) == 5
    assert all("未返回有效" in run.steps[f"response_{i}"].reason for i in (1, 2))


def test_independent_answers_linear_reviews_and_final_join(tmp_path):
    client = Simulated()
    rt = Runtime(Store(tmp_path / "history.db"), client)

    async def main():
        run = rt.session(controller=Target(provider="chair"), supervision="milestone")
        rt.edit_plan(run.id, team())
        return await settle(rt, rt.begin(run.id, "分析一个决策"))

    run = asyncio.run(main())
    assert run.status == "completed", run.error
    assert client.peak == 2
    assert run.wakes == 1
    assert run.tokens == 42
    requests = [
        (person, body["upstream"]) for person, body in client.requests if "upstream" in body
    ]
    assert requests[:2] == [("alice", {}), ("bob", {})]
    assert {name: list(payload) for name, payload in requests[2:4]} == {
        "alice": ["idea_2"],
        "bob": ["idea_1"],
    }
    assert requests[4][0] == "chair"
    assert set(requests[4][1]) == {"idea_1", "idea_2", "review_1", "review_2"}
    for _, payload in requests[2:4]:
        assert all("provider" not in data for data in payload.values())
    assert all(n.mode == "read" for n in run.job.flow.nodes)
    assert len(review_flow([Target(provider="alice")] * 4, Target(provider="chair")).nodes) == 9
    with pytest.raises(ValueError):
        review_flow([], Target(provider="chair"))


@pytest.mark.parametrize(
    ("policy", "limit", "count"),
    [("adaptive", 1, 1), ("adaptive", 24, 3), ("milestone", 24, 1), ("manual", 24, 0)],
)
def test_supervision_controls_and_progress(tmp_path, policy, limit, count):
    rt = Runtime(Store(tmp_path / "history.db"), Simulated())
    nodes = [
        Node(
            id=k,
            name=k,
            target=Target(provider="alice"),
            instruction="执行",
            needs=[p] if p else [],
        )
        for k, p in [("a", ""), ("b", "a"), ("c", "b")]
    ]

    async def main():
        run = rt.start(
            Job(
                template="pipeline",
                flow=Blueprint(name="chain", nodes=nodes),
                question="测试",
                controller=Target(provider="chair"),
                supervision=policy,
                wake_limit=limit,
            )
        )
        run = await settle(rt, run)
        assert run.status == "completed"
        assert run.wakes == count
        if policy == "manual":
            run = await settle(rt, await rt.message(run.id, "请总结"))
            assert run.wakes == 1 and run.pending_user == 0
        if limit == 1:
            with pytest.raises(RelayError, match="wake limit"):
                await rt.message(run.id, "再发一次")

    asyncio.run(main())


def test_retry_failed_branch_with_different_service_retains_attempts(tmp_path):
    client = Simulated()
    client.fail.add("alice")
    rt = Runtime(Store(tmp_path / "history.db"), client)
    flow = review_flow(
        [Target(provider="alice", instruction="检查推导"), Target(provider="bob")],
        Target(provider="chair"),
        cross_check=False,
    )

    async def main():
        run = await settle(rt, rt.start(Job(template="pipeline", question="检查", flow=flow)))
        assert run.status == "failed"
        assert run.steps["idea_2"].state == "completed"
        with pytest.raises(RelayError, match="无需重试"):
            rt.retry_with(run.id, "idea_2", Target(provider="backup"))
        return await settle(rt, rt.retry_with(run.id, "idea_1", Target(provider="backup")))

    run = asyncio.run(main())
    assert run.status == "completed"
    assert run.job.flow.nodes[0].target.instruction == "检查推导"
    assert Counter(p for p, _ in client.requests) == {
        "alice": 1,
        "bob": 1,
        "backup": 1,
        "chair": 1,
    }
    assert run.previous["idea_1"][0].state == "failed"
    assert run.tokens == 4 * 7
    assert outputs(run)[-1].previous
    md = report_markdown(run)
    assert "具体证据 backup" in md and "模拟服务超时" not in md
    assert "upstream" not in md
    with ZipFile(BytesIO(bundle(run))) as zf:
        assert zf.read("report.md").decode() == md
    new = rt.fork(run.id)
    assert new.id != run.id and new.draft and new.job.flow == run.job.flow
    assert not new.steps and not new.previous and not new.applied
    assert new.wakes == 0 and not new.native_grant and not new.checkpoint


def test_read_only_plan_cannot_grow_write_access(tmp_path, monkeypatch):
    monkeypatch.setattr("relay.core.pipeline.supervisor.unavailable", lambda _: "")
    client = Simulated()
    client.actions = [
        {
            "type": "spawn",
            "name": "写入",
            "instruction": "修改项目",
            "mode": "native",
            "provider": "alice",
        }
    ]
    rt = Runtime(Store(tmp_path / "history.db"), client)

    async def main():
        run = rt.session(
            str(tmp_path), controller=Target(provider="chair"), supervision="milestone"
        )
        rt.edit_plan(run.id, team())
        return await settle(rt, rt.begin(run.id, "只读调查"))

    run = asyncio.run(main())
    assert not run.spawned
    assert "只读" in run.chat[-1].actions[0]


def test_metadata_and_bounded_history_survive_saves_and_restart(tmp_path):
    db = tmp_path / "data.db"
    store = Store(db)
    run = Run(job=Job(template="draft", question="原始任务"), status="draft")
    store.save(run)
    store.organize(run.id, label="关键报告", pinned=True, archived=True)
    for i in range(150):
        run.add_line(ChatLine(role="user", text=str(i)))
    store.save(run)
    loaded = Store(db)
    row = loaded.history()[0]
    assert row["title"] == "关键报告" and row["pinned"] and row["archived"]
    assert len(loaded.get(run.id).chat) == 120
    assert loaded.get(run.id).job.question == "原始任务"
    loaded.organize(run.id, label="", archived=False)
    assert loaded.history()[0]["title"] == "原始任务"
    loaded.delete(run.id)
    assert not loaded.history()
