"""不启动桌面即可检查恢复、失败和撤回的语义。"""

from relay.application.outbox import Outbox, Pending
from relay.core.turn import Selection, Turn
from relay.providers import Target


def message(text="草稿"):
    return Turn(kind="consult", text=text, selection=Selection(target=Target(provider="codex")))


def test_restart_skips_bad_draft_and_never_replays_start():
    box = Outbox()
    box.enqueue("a", message())
    box.enqueue("a", Turn(kind="begin", text="开始", selection=Selection()))
    box.track("b", Pending(1, "发送", message()))
    restored = Outbox.restore({**box.snapshot(), "broken": {"queue": 42}})
    assert restored.paused == {"a"}
    assert restored.draft("a").queue == [message()]
    assert not restored.ready("a")
    assert not restored.pending
    assert set(restored.snapshot()) == {"a"}


def test_stale_reply_does_not_claim_a_new_request():
    box = Outbox()
    box.track("a", Pending(1, "发送", message()))
    assert box.finish("a", 1, ok=False, cancelled=True)
    box.track("a", Pending(2, "重发", message()))
    assert not box.finish("a", 1, ok=False, error="过期")
    assert box.pending["a"].request == 2
    assert not box.errors


def test_equal_turns_are_independent_snapshots():
    box = Outbox()
    turn = message()
    box.enqueue("a", turn, "first")
    box.enqueue("a", turn, "first")
    first, second = box.draft("a").queue
    assert first == second and first is not second
    assert first.selection.target.model == "first"
    assert turn.selection.target.model == ""
    assert box.withdraw("a", first)
    assert not box.withdraw("a", first)
    assert not box.replace_queue("a", [first], [])
    assert box.draft("a").queue[0] is second


def test_first_binding_only_moves_text_and_keeps_the_unbound_queue():
    box = Outbox()
    box.enqueue("new:", message())
    box.draft("new:").text = "新输入"
    box.move_text("new:", "new:project")
    assert box.draft("new:project").text == "新输入"
    assert not box.draft("new:project").queue
    assert box.draft("new:").queue == [message()]
    assert not box.draft("new:").text
