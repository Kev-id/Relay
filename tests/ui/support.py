"""模拟后台请求和等待多个确认的会话。"""

import time
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from relay.core.blueprint import presets
from relay.core.state import Job, Run, Step
from relay.core.workspace import Change


class Stub(QObject):
    finished = Signal(int, str, object)
    failed = Signal(int, str)
    progress = Signal(int, str)
    preview = Signal(int, str)

    def __init__(self):
        super().__init__()
        self.calls: list[tuple] = []
        self.count = 0
        self.turns = []

    def _next(self) -> int:
        self.count += 1
        return self.count

    def submit_turn(self, run_id, turn):
        self.turns.append(turn)
        return getattr(self, turn.kind)(run_id, turn.text)

    def start(self, job):
        self.calls.append(("start", job))
        return self._next()

    def change(self, run_id, action, feedback="", node=""):
        self.calls.append(("change", run_id, action, feedback, node))
        return self._next()

    def message(self, run_id, text):
        self.calls.append(("message", run_id, text))
        return self._next()

    def team(self, run_id, text):
        self.calls.append(("team", run_id, text))
        return self._next()

    def team_patch(self, run_id, number, commit):
        self.calls.append(("team_patch", run_id, number, commit))
        return self._next()

    def team_action(self, run_id, revision, action, numbers, target=None):
        self.calls.append(("team_action", run_id, revision, action, tuple(numbers), target))
        return self._next()

    def inspect_changes(self, project, run):
        self.calls.append(("inspect_changes", project, run.id if run else ""))
        return self._next()

    def file_diff(self, project, file_path="", commit=None, base=None):
        self.calls.append(("file_diff", project, file_path, commit, base))
        return self._next()

    def plan(self, run_id, feedback=""):
        self.calls.append(("plan", run_id, feedback))
        return self._next()

    def session(self, project, controller, *, free=False):
        self.calls.append(("session", project, controller))
        return self._next()

    def bind(self, run_id, project):
        self.calls.append(("bind", run_id, project))
        return self._next()

    def update_controller(self, run_id, target):
        self.calls.append(("controller", run_id, target))
        return self._next()

    def consult(self, run_id, text):
        self.calls.append(("consult", run_id, text))
        return self._next()

    def edit_plan(self, run_id, flow, *, version=None):
        self.calls.append(("edit_plan", run_id, flow))
        return self._next()

    def begin(self, run_id, goal=""):
        self.calls.append(("begin", run_id, goal))
        return self._next()

    def attach(self, run_id, files):
        self.calls.append(("attach", run_id, tuple(files)))
        return self._next()

    def cancel(self, request):
        self.calls.append(("cancel", request))

    def export(self, run_id):
        self.calls.append(("export", run_id))
        return self._next()

    def export_delivery(self, items):
        self.calls.append(("export_delivery", items))
        return self._next()

    def probe(self, provider):
        self.calls.append(("probe", provider))
        return self._next()

    def models(self, backend):
        self.calls.append(("models", backend))
        return self._next()

    def reload(self, backends):
        self.calls.append(("reload", tuple(backends)))
        return self._next()

    def undo(self, run_id, paths=None, *, serial=None, project=None):
        self.calls.append(("undo", run_id, paths))
        return self._next()

    def restore(self, run_id, *, serial=None, project=None, checkpoint=None):
        self.calls.append(("restore", run_id))
        return self._next()

    def close(self):
        self.calls.append(("close",))


def build_run(root: Path) -> Run:
    flow = presets("codex", "claude", "codex")[2]
    job = Job(template="pipeline", question="检查项目并修复问题", flow=flow, project=str(root))
    run = Run(job=job, status="waiting")
    now = time.time()
    run.steps["design"] = Step(
        title="需求与设计",
        source="codex",
        state="waiting",
        text="## 计划\n\n先看现有代码，再改实现。",
        started=now - 90,
        finished=now - 10,
        tokens=1200,
    )
    run.steps["build"] = Step(title="实现", source="codex", state="running", started=now - 4)
    run.steps["quality"] = Step(
        title="质量审查",
        source="claude",
        state="waiting",
        text="发现一个问题。",
        question="允许修改函数签名吗？",
        started=now - 300,
        finished=now - 60,
        tokens=700,
    )
    run.steps["tests"] = Step(
        title="测试审查",
        source="codex",
        state="completed",
        text="建议补充负数用例。",
        started=now - 280,
        finished=now - 70,
        tokens=420,
        changes=[
            Change(path="a.py", before=b"x=1\n", after=b"x=2\n"),
            Change(path="tests/test_a.py", before=None, after=b"def test_a():\n    pass\n"),
        ],
    )
    run.applied = list(run.steps["tests"].changes)
    return run
