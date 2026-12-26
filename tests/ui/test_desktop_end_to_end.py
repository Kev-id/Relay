import sys
import time

from PySide6.QtWidgets import QLabel, QTextBrowser

from relay.application.bridge import Bridge
from relay.core.blueprint import Blueprint, Node
from relay.core.state import Job, Store
from relay.providers import Backend, Target
from relay.ui.window import MainWindow


def test_end_to_end_draft_session(app, data_dir, tmp_path, monkeypatch):
    root = tmp_path / "项目"
    root.mkdir()
    (root / "a.py").write_text("x = 1\n", encoding="utf-8")
    script = tmp_path / "session.py"
    script.write_text(
        """import json, sys
payload = sys.stdin.buffer.read().decode("utf-8", "replace")
def emit(text):
    print(json.dumps({"type": "item.completed",
                      "item": {"type": "agent_message", "text": text}}))
    print(json.dumps({"type": "turn.completed",
                      "usage": {"input_tokens": 4, "output_tokens": 2}}))
if "session lead agent" in payload:
    emit(json.dumps({"message": "先看项目结构，再给方案。", "plan": None},
                    ensure_ascii=False))
elif "workflow planner" in payload:
    emit(json.dumps({"name": "导出流程", "parallel": 1, "nodes": [
        {"id": "a", "name": "实现", "target": {"provider": "fake", "model": ""},
         "instruction": "加导出", "needs": [], "mode": "read",
         "confirm": False, "when": ""}]}, ensure_ascii=False))
elif "run supervisor" in payload:
    emit(json.dumps({"message": "进度正常。", "actions": []}, ensure_ascii=False))
else:
    emit("导出已加好")
""",
        encoding="utf-8",
    )

    def command(kind):
        return [sys.executable, str(script)]

    monkeypatch.setattr("relay.providers.base.cli_command", command)
    monkeypatch.setattr("relay.providers.cli.cli_command", command)
    store = Store(tmp_path / "runs.sqlite3")
    backends = {"fake": Backend(label="Fake", kind="codex")}
    bridge = Bridge(store, backends)
    window = MainWindow(store, bridge, backends, str(root))

    def wait(check, timeout=25):
        deadline = time.time() + timeout
        while time.time() < deadline:
            app.processEvents()
            window.poll()
            if check():
                return True
            time.sleep(0.04)
        return False

    window.show()
    assert not window.active.run_id
    assert window.composer.mode == "draft"

    window.composer.set_text("给库存页加导出")
    window.composer.send_button.click()
    # 等待 Qt 收到完成信号。后台写入数据库时，按钮可能仍处于禁用状态。
    assert wait(
        lambda: (
            window.active.run
            and window.composer.plan.isEnabled()
            and any(line.role == "controller" for line in window.active.run.chat)
        )
    )
    assert window.active.run.job.project == str(root)

    window.composer.plan.click()
    assert wait(lambda: window.thread.plan_card and window.thread.plan_card.start.isEnabled())

    window.thread.plan_card.start.click()
    assert wait(lambda: window.active.run.status == "completed")
    app.processEvents()
    window.poll()
    assert window.thread.result is not None
    assert window.board.cards["a"].property("state") == "completed"
    assert window.composer.mode == "done"
    window.close()


def test_end_to_end_with_fake_cli(app, data_dir, tmp_path, monkeypatch):
    script = tmp_path / "fake.py"
    script.write_text(
        "import json, sys\n"
        "sys.stdin.buffer.read()\n"
        "print(json.dumps({'type': 'item.completed', "
        "'item': {'type': 'agent_message', 'text': '完成'}}))\n"
        "print(json.dumps({'type': 'turn.completed', "
        "'usage': {'input_tokens': 3, 'output_tokens': 4}}))\n",
        encoding="utf-8",
    )

    def command(kind):
        return [sys.executable, str(script)]

    monkeypatch.setattr("relay.providers.base.cli_command", command)
    monkeypatch.setattr("relay.providers.cli.cli_command", command)
    store = Store(tmp_path / "runs.sqlite3")
    backends = {"fake": Backend(label="Fake", kind="codex")}
    bridge = Bridge(store, backends)
    window = MainWindow(store, bridge, backends)
    flow = Blueprint(
        name="单步",
        nodes=[
            Node(
                id="a",
                name="助手",
                target=Target(provider="fake"),
                instruction="直接回答。",
            )
        ],
    )
    job = Job(template="pipeline", question="测试一次真实调度", flow=flow)
    window.session.start_job(job)
    deadline = time.time() + 25
    result = None
    while time.time() < deadline:
        app.processEvents()
        if window.active.run_id:
            result = store.get(window.active.run_id)
            if result and result.status in {"completed", "failed", "cancelled"}:
                break
        time.sleep(0.05)
    assert result is not None, "任务没有启动"
    assert result.status == "completed", result.error
    assert result.steps["a"].text == "完成"
    assert result.steps["a"].tokens == 7
    window.poll()
    app.processEvents()
    assert window.board.cards["a"].property("state") == "completed"
    window.close()


def test_end_to_end_supervisor_chat(app, data_dir, tmp_path, monkeypatch):
    script = tmp_path / "supervisor.py"
    script.write_text(
        """import json,pathlib,sys
payload = sys.stdin.buffer.read().decode("utf-8", "replace")
counter = pathlib.Path(__file__).with_name("supervisor_count")
def emit(text):
    print(json.dumps({"type": "item.completed",
                      "item": {"type": "agent_message", "text": text}}))
    print(json.dumps({"type": "turn.completed",
                      "usage": {"input_tokens": 5, "output_tokens": 2}}))
if "run supervisor" in payload:
    n = int(counter.read_text()) if counter.exists() else 0
    n += 1
    counter.write_text(str(n))
    if n == 2:
        emit(json.dumps({"message": "收到，加一个复核节点。", "actions": [
            {"type": "spawn", "name": "复核", "instruction": "复核结果",
             "provider": "fake", "needs": ["a"], "reason": "用户要求"}
        ]}, ensure_ascii=False))
    else:
        emit(json.dumps({"message": "当前进度正常。", "actions": []},
                        ensure_ascii=False))
else:
    emit("节点完成")
""",
        encoding="utf-8",
    )

    def command(kind):
        return [sys.executable, str(script)]

    monkeypatch.setattr("relay.providers.base.cli_command", command)
    monkeypatch.setattr("relay.providers.cli.cli_command", command)
    store = Store(tmp_path / "runs.sqlite3")
    backends = {"fake": Backend(label="Fake", kind="codex")}
    bridge = Bridge(store, backends)
    window = MainWindow(store, bridge, backends)
    flow = Blueprint(
        name="监督",
        nodes=[
            Node(
                id="a",
                name="助手",
                target=Target(provider="fake"),
                instruction="先完成主任务。",
            )
        ],
    )
    job = Job(
        template="pipeline",
        question="测试总控",
        flow=flow,
        controller=Target(provider="fake"),
    )
    window.session.start_job(job)

    def wait_for(check, timeout=30):
        deadline = time.time() + timeout
        result = None
        while time.time() < deadline:
            app.processEvents()
            if window.active.run_id:
                result = store.get(window.active.run_id)
                if result and check(result):
                    return result
            time.sleep(0.05)
        return result

    result = wait_for(
        lambda run: (
            run.status == "completed"
            and "a" in run.steps
            and run.steps["a"].state == "completed"
        )
    )
    assert result is not None and result.status == "completed", result and result.error
    assert len(result.chat) >= 1 and result.chat[0].role == "controller"
    window.poll()
    app.processEvents()
    assert window.thread.run is not None
    labels = [label.text() for label in window.thread.body.findChildren(QLabel)]
    texts = [view.toPlainText() for view in window.thread.body.findChildren(QTextBrowser)]
    assert any("当前进度正常" in text for text in labels + texts)

    window.composer.set_text("请追加复核")
    window.composer.submit()
    result = wait_for(
        lambda run: (
            run.status == "completed"
            and "s1" in run.steps
            and run.steps["s1"].state == "completed"
        )
    )
    assert result is not None and result.status == "completed", result and result.error
    assert any(line.role == "user" for line in result.chat)
    assert result.wakes == 3
    window.poll()
    app.processEvents()
    window.close()


def test_end_to_end_edit_writes_and_undo(app, data_dir, tmp_path, monkeypatch):
    root = tmp_path / "项目"
    root.mkdir()
    (root / "a.py").write_bytes(b"x = 1\n")
    script = tmp_path / "edit.py"
    script.write_text(
        "import json, sys\n"
        "sys.stdin.buffer.read()\n"
        "from pathlib import Path\n"
        "assert 'workspace-write' in sys.argv\n"
        "assert Path('a.py').read_bytes()==b'x = 1\\n'\n"
        "Path('a.py').write_bytes(b'x = 2\\n')\n"
        "reply = '修好了'\n"
        "print(json.dumps({'type': 'item.completed', "
        "'item': {'type': 'agent_message', 'text': reply}}))\n"
        "print(json.dumps({'type': 'turn.completed', "
        "'usage': {'input_tokens': 2, 'output_tokens': 3}}))\n",
        encoding="utf-8",
    )

    def command(kind):
        return [sys.executable, str(script)]

    monkeypatch.setattr("relay.providers.base.cli_command", command)
    monkeypatch.setattr("relay.providers.cli.cli_command", command)
    store = Store(tmp_path / "runs.sqlite3")
    backends = {"fake": Backend(label="Fake", kind="codex")}
    bridge = Bridge(store, backends)
    window = MainWindow(store, bridge, backends, str(root))
    flow = Blueprint(
        name="改文件",
        nodes=[
            Node(
                id="edit",
                name="修改",
                target=Target(provider="fake"),
                instruction="修正 a.py。",
                mode="edit",
            )
        ],
    )
    job = Job(
        template="pipeline",
        question="把 x 改成 2",
        flow=flow,
        project=str(root),
        files=["a.py"],
    )
    window.session.start_job(job)
    deadline = time.time() + 25
    result = None
    approved = False
    while time.time() < deadline:
        app.processEvents()
        if window.active.run_id:
            result = store.get(window.active.run_id)
            if result and result.status == "waiting" and not approved:
                assert result.steps["edit"].reason == "原生执行确认"
                assert (root / "a.py").read_bytes() == b"x = 1\n"
                approved = True
                bridge.change(result.id, "approve", node="edit")
            if result and result.status in {"completed", "failed", "cancelled"}:
                break
        time.sleep(0.05)
    assert result is not None and result.status == "completed", result and result.error
    assert approved and result.steps["edit"].text == "修好了"
    assert (root / "a.py").read_bytes() == b"x = 2\n"
    assert len(result.applied) == 1
    window.poll()
    app.processEvents()
    assert "1 change(s)" in window.session_view.undo_button.text()
    assert window.thread.result is not None

    request = bridge.undo(window.active.run_id)
    window.requests.watch(request, window.runs.undone)
    for _ in range(100):
        app.processEvents()
        if (root / "a.py").read_bytes() == b"x = 1\n":
            break
        time.sleep(0.05)
    assert (root / "a.py").read_bytes() == b"x = 1\n"
    window.active.run.status = "completed"
    window.close()
