"""排队编辑与运行结果并发时不得丢失或重发消息。"""

import pytest

from relay.providers import Target
from relay.ui.session.queue_editor import QueueEditor

from .test_conversation import complete, send, session


def prepare(window, tmp_path):
    session(window, tmp_path)
    send(window, "当前回答")
    send(window, "原排队消息")
    window.choose_target(Target(provider="codex", model="second", reasoning="high"))
    (tmp_path / "data.csv").write_text("id,name")
    window.choose_files(["data.csv"])
    send(window, "优先问题")
    window.composer.set_text("未发草稿")
    return window.current


@pytest.mark.parametrize("success", [True, False])
def test_reordering_during_reply_preserves_selection_and_failure(
    window, tmp_path, monkeypatch, success
):
    current = prepare(window, tmp_path)

    def edit(dialog):
        assert window.run_id in window.paused
        dialog.list.setCurrentRow(1)
        assert "深度高" in dialog.meta.text() and "data.csv" in dialog.files.text()
        dialog.editor.setPlainText("调整后的优先问题")
        dialog.up.click()
        assert dialog.list.currentRow() == 0
        if success:
            complete(window, current)
        else:
            window.bridge.failed.emit(current, "error")
        assert len(window.bridge.turns) == 1
        dialog.proceed.click()
        return dialog.result()

    monkeypatch.setattr(QueueEditor, "exec", edit)
    queue = window.composer.queue
    queue._populate()
    next(item for item in queue.menu.actions() if "编辑与排序" in item.text()).trigger()
    assert window.composer.input.toPlainText() == "未发草稿"
    if success:
        assert len(window.bridge.turns) == 2
        sent = window.bridge.turns[-1]
        assert sent.text == "调整后的优先问题"
        assert sent.selection.target.reasoning == "high" and sent.selection.files == (
            "data.csv",
        )
        assert [turn.text for turn in queue.items] == ["原排队消息"]
    else:
        assert len(window.bridge.turns) == 1
        assert window.run_id in window.paused
        assert [turn.text for turn in queue.items] == [
            "当前回答",
            "调整后的优先问题",
            "原排队消息",
        ]


def test_cancel_discards_edits_without_sending(window, tmp_path, monkeypatch):
    current = prepare(window, tmp_path)
    original = list(window._draft().queue)

    def edit(dialog):
        dialog.editor.clear()
        assert not dialog.save.isEnabled()
        dialog.editor.setPlainText("x" * 8001)
        assert not dialog.proceed.isEnabled()
        dialog.remove.click()
        assert dialog.save.isEnabled()
        return dialog.DialogCode.Rejected

    monkeypatch.setattr(QueueEditor, "exec", edit)
    window.edit_queue()
    complete(window, current)
    assert window._draft().queue == original
    assert not window.current and window.run_id in window.paused


def test_saving_empty_queue_releases_pause(window, tmp_path, monkeypatch):
    current = prepare(window, tmp_path)

    def edit(dialog):
        dialog.remove.click()
        dialog.remove.click()
        assert dialog.list.count() == 0 and not dialog.proceed.isEnabled()
        dialog.save.click()
        return dialog.result()

    monkeypatch.setattr(QueueEditor, "exec", edit)
    window.edit_queue()
    assert window.current == current
    assert not window._draft().queue and window.run_id not in window.paused
    complete(window)
    send(window, "新消息")
    assert window.bridge.turns[-1].text == "新消息"
