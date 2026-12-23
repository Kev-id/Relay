"""使用真实事件循环与 SQLite，替换最外层模型调用，不读取本机凭据。"""

import asyncio
import json
import threading
import time

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from relay.application.bridge import Bridge
from relay.core.state import Store
from relay.providers import Backend, Providers, Target
from relay.ui.window import MainWindow


def wait_until(app, check):
    deadline = time.monotonic() + 7
    while time.monotonic() < deadline:
        app.processEvents()
        if check():
            return
        time.sleep(0.01)
    raise AssertionError("等待后台事件超时")


def test_two_consecutive_turns_use_separate_inputs(app, tmp_path, data_dir, monkeypatch):
    root = tmp_path / "demo"
    root.mkdir()
    (root / "one.txt").write_text("FIRST-A")
    (root / "two.txt").write_text("SECOND-B")
    received = []
    allow_response = threading.Event()

    async def answer(self, target, system, user, **kwargs):
        received.append((target.model, target.reasoning, json.loads(user)))
        assert await asyncio.to_thread(allow_response.wait, 8)
        return json.dumps({"message": f"答案{len(received)}"})

    monkeypatch.setattr("relay.providers.base.cli_command", lambda _: ["stub"])
    monkeypatch.setattr(Providers, "ask", answer)
    services = {"local": Backend(label="Local", kind="codex", model="base")}
    store = Store(data_dir / "runs.db")
    bridge = Bridge(store, services)
    window = MainWindow(store, bridge, services, str(root))
    window.show()
    try:
        window.models.choose_files(["one.txt"])
        window.composer.set_text("第一问")
        window.composer.submit()
        wait_until(
            app,
            lambda: (
                received and "Waiting for the response" in window.composer.progress.label.text()
            ),
        )
        serial = store.serial(window.active.run_id)
        window.models.choose_target(
            Target(provider="local", model="different", reasoning="high")
        )
        window.models.choose_files(["two.txt"])
        window.composer.set_text("第二问")
        QTest.keyClick(window.composer.input, Qt.Key.Key_Return)
        window.models.choose_files([])
        window.composer.set_text("下一条草稿")
        window.poll()
        assert store.serial(window.active.run_id) == serial
        assert len(received) == 1
        assert received[0][:2] == ("base", "") and "one.txt" in str(received[0])
        assert "two.txt" not in str(received[0]) and "FIRST-A" not in str(received[0])
        allow_response.set()
        wait_until(app, lambda: len(received) == 2 and not window.active.current)
        assert received[1][:2] == ("different", "high")
        assert "two.txt" in str(received[1]) and "one.txt" not in str(received[1])
        assert [line["text"] for line in received[1][2]["recent_messages"]] == [
            "第一问",
            "答案1",
            "第二问",
        ]
        assert (
            window.composer.input.toPlainText() == "下一条草稿"
            and window.models.selection().files == ()
        )
        assert [line.text for line in window.thread.shown] == [
            "第一问",
            "答案1",
            "第二问",
            "答案2",
        ]
    finally:
        allow_response.set()
        bridge.close()
        window.close()


def test_first_scene_is_read_only_and_no_call_until_start(app, data_dir, monkeypatch):
    calls = []

    async def answer(self, *args, **kwargs):
        calls.append(args)
        return "unexpected"

    monkeypatch.setattr("relay.providers.base.cli_command", lambda _: ["stub"])
    monkeypatch.setattr(Providers, "ask", answer)
    local = Backend(label="Local", kind="codex", model="chair")
    services = {"local": local, "peer": local.model_copy(update={"model": "peer"})}
    store = Store(data_dir / "runs.db")
    bridge = Bridge(store, services)
    window = MainWindow(store, bridge, services)
    window.show()
    try:
        window.composer.set_text("选择哪一种技术方案？")
        window.session_view.scenarios.cards["collaborative-review"].click()
        wait_until(app, lambda: window.thread.plan_card and not window.active.current)
        assert not calls
        assert window.composer.input.toPlainText() == "选择哪一种技术方案？"
        assert "Run workflow" in window.composer.input.placeholderText()
        assert not window.active.run.job.project
        assert {n.mode for n in window.active.run.job.flow.nodes} == {"read"}
        assert {n.target.model for n in window.active.run.job.flow.nodes} == {"chair", "peer"}
    finally:
        bridge.close()
        window.close()
