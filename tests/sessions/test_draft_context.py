"""规划和聊天都只使用本会话当前的参考资料。"""

import asyncio
import json

import pytest

from relay.core.blueprint import presets
from relay.core.review import review_flow
from relay.core.runtime import Runtime
from relay.core.state import Store
from relay.core.turn import Selection
from relay.providers import Backend, RelayError, Target


class RecordingProvider:
    def __init__(self):
        self.backends = {"mock": Backend(kind="codex", label="Mock")}
        self.requests = []
        self.folders = []
        self.on_request = None

    def resolve(self, target):
        return self.backends[target.provider]

    async def ask(self, target, system, user, **kwargs):
        self.requests.append(json.loads(user))
        self.folders.append(kwargs.get("folder"))
        if self.on_request:
            self.on_request()
        if "workflow planner" in system:
            return presets("mock", "mock")[0].model_dump_json()
        return '{"message":"需要保留旧格式吗？","plan":null}'


@pytest.fixture()
def runtime(tmp_path, monkeypatch):
    monkeypatch.setattr("relay.providers.base.cli_command", lambda _: ["stub"])
    return Runtime(Store(tmp_path / "sessions.db"), RecordingProvider())


def test_chat_and_plan_receive_goal_followup_and_current_selection(runtime, tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    (root / "a.txt").write_text("alpha")
    (root / "b.txt").write_text("beta")
    goal = "比较提案。" * 100
    run = runtime.session(str(root), Target(provider="mock"))
    runtime.attach_files(run.id, ["a.txt", "b.txt", "a.txt"])
    asyncio.run(runtime.consult(run.id, goal))
    assert runtime.providers.requests[-1]["priority_paths"] == ["a.txt", "b.txt"]
    assert runtime.attach_files(run.id, ["b.txt"]) == ["b.txt"]
    plan = asyncio.run(runtime.plan(run.id, "保留旧格式"))
    assert plan.job.question == goal
    assert runtime.providers.folders == [root, root]
    payload = runtime.providers.requests[-1]
    assert payload["initial_goal"] == goal
    assert [line["text"] for line in payload["recent_messages"]] == [
        goal,
        "需要保留旧格式吗？",
        "保留旧格式",
    ]
    assert payload["priority_paths"] == ["b.txt"]
    assert "alpha" not in str(payload) and "beta" not in str(payload)
    assert runtime.attach_files(run.id, []) == []
    runtime.attach_files(run.id, ["b.txt"])
    assert runtime.bind_workspace(run.id, str(tmp_path)).job.files == []


def test_stale_selection_cannot_cross_projects_or_replace_model(runtime, tmp_path):
    run = runtime.session(str(tmp_path), Target(provider="mock"))
    selection = Selection(
        project=str(tmp_path),
        target=Target(provider="mock", model="changed"),
        files=("gone.txt",),
    )
    with pytest.raises(RelayError, match="Attachment not found"):
        runtime.configure(run.id, selection)
    assert runtime.store.get(run.id).job.controller.model == ""
    new = tmp_path / "other"
    new.mkdir()
    runtime.bind_workspace(run.id, str(new))
    with pytest.raises(RelayError, match="Workspace changed"):
        runtime.configure(run.id, selection)
    assert not runtime.store.get(run.id).job.files


def test_delayed_reply_cannot_overwrite_newer_draft(runtime):
    run = runtime.session(controller=Target(provider="mock"))
    runtime.providers.on_request = lambda: runtime.edit_plan(run.id, presets("mock", "mock")[1])
    with pytest.raises(RelayError, match="Session changed or deleted"):
        asyncio.run(runtime.consult(run.id, "需求"))
    assert runtime.store.get(run.id).job.flow.name == "并行研讨"
    runtime.providers.on_request = lambda: runtime.store.delete(run.id)
    with pytest.raises(RelayError, match="Session changed or deleted"):
        asyncio.run(runtime.plan(run.id, "后续"))
    assert runtime.store.get(run.id) is None


def test_first_plan_and_retry_keep_only_one_user_turn(runtime, monkeypatch):
    run = runtime.session(controller=Target(provider="mock"))

    def fail():
        raise RelayError("连接中断")

    runtime.providers.on_request = fail
    with pytest.raises(RelayError, match="连接中断"):
        asyncio.run(runtime.plan(run.id, "只整理表格"))
    runtime.providers.on_request = None
    plan = asyncio.run(runtime.plan(run.id, "只整理表格"))
    assert [line.text for line in plan.chat if line.role == "user"] == ["只整理表格"]
    assert plan.job.question == "只整理表格"


def test_template_takes_typed_goal_and_supplement(runtime, tmp_path, monkeypatch):
    run = runtime.session(str(tmp_path), Target(provider="mock"))
    runtime.edit_plan(run.id, presets("mock", "mock")[0])
    asyncio.run(runtime.consult(run.id, "整理表格"))
    monkeypatch.setattr(runtime, "launch", lambda _: None)
    started = runtime.begin(run.id, "按日期降序")
    assert started.job.question == "整理表格"
    assert "按日期降序" in started.job.context
    runtime.live[started.id] = started
    assert runtime.project_busy(str(tmp_path / "nested"))
    assert runtime.project_busy(str(tmp_path.parent))
    assert not runtime.project_busy(str(tmp_path.parent / "other-project"))


@pytest.mark.parametrize("action", ["plan", "consult"])
def test_soft_delete_invalidates_inflight_response(runtime, action):
    run = runtime.session(controller=Target(provider="mock"))
    runtime.providers.on_request = lambda: runtime.store.organize(run.id, deleted=True)
    with pytest.raises(RelayError, match="Session changed or deleted"):
        asyncio.run(getattr(runtime, action)(run.id, "检查清单"))
    assert runtime.store.trashed(run.id)
    saved = runtime.store.get(run.id)
    assert saved.job.flow is None
    assert [line.role for line in saved.chat] == ["user"]


@pytest.fixture()
def read_only_flow():
    target = Target(provider="mock")
    return review_flow([target, target], target)


def test_prepared_run_is_only_saved_on_launch(runtime, read_only_flow):
    run = runtime.session(controller=Target(provider="mock"))
    runtime.edit_plan(run.id, read_only_flow)
    prepared = runtime.sessions.prepare_run(run.id, "临时目标")
    assert prepared.job.template == "pipeline" and prepared.job.question == "临时目标"
    assert runtime.store.get(run.id).job.template == "draft"
    assert not runtime.active
    runtime.store.organize(run.id, deleted=True)
    with pytest.raises(RelayError, match="deleted"):
        runtime.begin(run.id, "禁止启动")


@pytest.mark.parametrize("stop", ["shutdown", "cancel"])
def test_stop_before_first_scheduler_tick(runtime, read_only_flow, stop):
    async def scenario():
        draft = runtime.session(controller=Target(provider="mock"))
        runtime.edit_plan(draft.id, read_only_flow)
        run = runtime.begin(draft.id, "立即停止")
        if stop == "shutdown":
            await runtime.shutdown()
        else:
            await runtime.change(run.id, "cancel")
        assert not runtime.active and not runtime.live
        assert run.status == runtime.store.get(run.id).status == "cancelled"
        assert not runtime.providers.requests

    asyncio.run(scenario())
