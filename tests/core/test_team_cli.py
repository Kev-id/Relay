"""真实子进程，模拟三种 CLI 的 stdin、参数、输出协议。无需登录或联网。"""

import asyncio
import importlib
import sys

from relay.core.runtime import Runtime
from relay.core.state import Store
from relay.core.team.git import Branches, git
from relay.core.team.models import Roster
from relay.core.turn import Selection, Turn
from relay.providers import Backend, Providers, Target

PROGRAM = r"""
import sys, json
from pathlib import Path

kind=sys.argv[1]
prompt=sys.argv[-1] if kind=="agy" else sys.stdin.buffer.read().decode("utf8")
payload=json.loads(prompt.splitlines()[-1])
if kind=="codex":
    assert "read-only" in sys.argv and payload["request"]=="测试三种 CLI"
    proposal=dict(member=1,title="组件",paths=["模块.py"],goal="增加常量",acceptance="可导入")
    result=json.dumps({"message":"准备开发","tasks":[proposal]})
    print(json.dumps(dict(type="item.completed",item=dict(type="agent_message",text=result))))
    print(json.dumps(dict(type="turn.completed")))
elif kind=="agy":
    assert "accept-edits" in sys.argv and Path.cwd().name=="task-1"
    assert payload["task"]["goal"]=="增加常量"
    Path("模块.py").write_text("NUMBER = 12\n",encoding="utf8")
    print("author complete")
else:
    assert "plan" in sys.argv and "--no-session-persistence" in sys.argv
    assert "NUMBER = 12" in payload["patch"] and payload["author_report"]=="author complete"
    result=json.dumps(dict(commit=payload["commit"],decision="approve",evidence="核对差异"))
    print(json.dumps(dict(type="result",subtype="success",result=result)))
"""


def test_three_cli_protocols(tmp_path, monkeypatch):
    script = tmp_path / "fake cli.py"
    script.write_text(PROGRAM, encoding="utf8")

    def command(kind):
        return [sys.executable, "-X", "utf8", str(script), kind]

    monkeypatch.setattr("relay.providers.base.cli_command", command)
    monkeypatch.setattr(importlib.import_module("relay.providers.cli"), "cli_command", command)
    root = tmp_path / "项目"
    root.mkdir()
    git(root, "init", "-b", "main")
    git(root, "commit", "--allow-empty", "-m", "start")
    providers = Providers({k: Backend(kind=k, label=k) for k in ("codex", "agy", "claude")})
    rt = Runtime(Store(tmp_path / "runs.sqlite"), providers)
    run = rt.session(str(root), Target(provider="codex"))
    repo = Branches(str(root), run.id)
    turn = Turn(
        kind="team",
        text="测试三种 CLI",
        selection=Selection.from_run(run),
        roster=Roster(members=[Target(provider="agy")], reviewer=Target(provider="claude")),
    )

    async def run_team():
        first = await rt.teams.talk(run.id, turn)
        rt.teams.control(run.id, first.team.revision, "start", [1])
        await asyncio.gather(*rt.teams.tasks)

    asyncio.run(run_team())
    task = rt.store.get(run.id).team.work[0]
    assert task.phase == "done", task
    assert not (root / "模块.py").exists()
    assert (repo.folder() / "模块.py").read_text().strip() == "NUMBER = 12"
