"""预览只属于发送请求，未完成的模型输出不可进入数据库或触发排队发送。"""

import asyncio
import threading
import tomllib

import pytest

from relay.application.bridge import Bridge
from relay.core.state import Store
from relay.providers import Backend, Providers, RelayError
from relay.ui.settings.models import ModelsDialog, dump
from relay.ui.window import MainWindow

from .test_conversation import complete, send, session
from .test_delivery import wait_until


def test_switching_drafts_routes_text_by_request(window, tmp_path):
    first = session(window, tmp_path)
    send(window, "问题一")
    one = window.active.current
    window.bridge.preview.emit(one, "甲")
    assert window.thread.live.toPlainText() == "甲"
    session(window, tmp_path)
    assert window.thread.live is None
    send(window, "问题二")
    two = window.active.current
    window.bridge.preview.emit(two, "乙")
    window.bridge.preview.emit(one, "甲的补充")
    assert window.thread.live.toPlainText() == "乙"
    complete(window, two)
    window.activate_session(first)
    assert window.thread.live.toPlainText() == "甲的补充"
    window.bridge.preview.emit(one, "甲的补充\n<b>测试</b>")
    assert window.thread.live.toPlainText() == "甲的补充\n<b>测试</b>"
    complete(window, one)
    window.bridge.preview.emit(one, "旧信号")
    assert window.thread.live is None


def test_agent_selection_survives_switching_and_toml(app, data_dir):
    dialog = ModelsDialog(
        {
            "local": Backend(kind="opencode", label="OpenCode", model="deepseek/demo"),
            "cli": Backend(kind="codex", label="Other"),
        }
    )
    dialog.list.setCurrentRow(1)
    dialog.list.setCurrentRow(0)
    assert dialog.model.currentText() == "deepseek/demo"
    dialog._commit()
    assert Backend(**tomllib.loads(dump(dialog._backends()))["local"]).kind == "opencode"
    dialog.close()


@pytest.mark.parametrize("success", [True, False])
def test_stream_updates_only_after_valid_completion(app, data_dir, success, monkeypatch):
    release = threading.Event()
    calls = []

    async def reply(self, *args, preview=None, **kwargs):
        calls.append(args)
        preview('{"message":"答复')
        assert await asyncio.to_thread(release.wait, 8)
        if not success:
            raise RelayError("回答中断")
        return '{"message":"答复完成","plan":null}'

    monkeypatch.setattr("relay.providers.base.cli_command", lambda _: ["stub"])
    monkeypatch.setattr(Providers, "ask", reply)
    services = {"test": Backend(kind="codex", label="test")}
    store = Store(data_dir / "runs.db")
    bridge = Bridge(store, services)
    window = MainWindow(store, bridge, services)
    window.show()
    try:
        send(window, "先答复")
        wait_until(app, lambda: window.thread.live)
        assert window.thread.live.toPlainText() == "答复"
        assert "Receiving answer" in window.composer.progress.label.text()
        assert [line.text for line in store.get(window.active.run_id).chat] == ["先答复"]
        send(window, "再回答")
        release.set()
        wait_until(app, lambda: not window.active.current)
        assert window.thread.live is None
        response = [line.text for line in store.get(window.active.run_id).chat]
        if success:
            assert response == ["先答复", "答复完成", "再回答", "答复完成"]
            assert len(calls) == 2
        else:
            assert len(calls) == 1 and response == ["先答复"]
            assert window.active.run_id in window.active.outbox.paused
            assert "中断" in window.active.outbox.errors[window.active.run_id]
    finally:
        release.set()
        bridge.close()
        window.close()
