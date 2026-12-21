"""交互回归。用可控回调模拟首发、跨会话排队和异步失败。"""

from PySide6.QtCore import QMimeData, Qt, QUrl
from PySide6.QtTest import QTest

from relay.core.state import ChatLine, Job, Run
from relay.providers import Backend, Target
from relay.ui.session.reading import ReplyTools, code_blocks
from relay.ui.settings.quick_picker import DepthMenu, ModelMenu
from relay.ui.window import MainWindow

from .support import Stub


def session(window, root, activate=True):
    run = Run(
        job=Job(template="draft", project=str(root), controller=Target(provider="codex")),
        status="draft",
    )
    window.store.save(run)
    if activate:
        window._activate(run)
    return run


def send(window, text):
    window.composer.set_text(text)
    QTest.keyClick(window.composer.input, Qt.Key.Key_Return)


def complete(window, request=None):
    window.bridge.finished.emit(request or window.current, "consult", None)


def test_first_turn_is_frozen_before_session_ready(window, tmp_path):
    window.open_project(tmp_path)
    send(window, "第一条")
    creation = window.creating
    assert creation and window.composer.busy()
    assert not window.composer.input.toPlainText()
    window.choose_target(Target(provider="codex", model="next", reasoning="medium"))
    send(window, "第二条")
    window.composer.set_text("第三条还在写")
    run = session(window, tmp_path, False)
    window.bridge.finished.emit(creation, "session", run)
    assert window.run_id == run.id
    assert window.composer.input.toPlainText() == "第三条还在写"
    assert len(window.bridge.turns) == 1
    assert window.bridge.turns[0].selection.target.model == ""
    assert window.composer.queue.items[0].text == "第二条"
    complete(window)
    assert window.bridge.turns[-1].selection.target.model == "next"
    assert window.bridge.turns[-1].selection.target.reasoning == "medium"
    assert window.composer.input.toPlainText() == "第三条还在写"


def test_live_feedback_and_frozen_attachments(window, tmp_path):
    run = session(window, tmp_path)
    first = tmp_path / "a.md"
    first.write_text("A")
    second = tmp_path / "b.md"
    second.write_text("B")
    window.drop_files([str(first)])
    send(window, "分析")
    assert window.thread.shown[-1].text == "分析"
    request = window.current
    window.bridge.progress.emit(request, "等待响应")
    assert "等待响应" in window.composer.progress.label.text()
    for button in (
        window.composer.attach,
        window.composer.project,
        window.composer.depth,
        window.composer.model,
        window.composer.plan,
        window.composer.template,
    ):
        assert button.isEnabled()
    window.choose_target(Target(provider="codex", model="deep", reasoning="high"))
    window.choose_files(["b.md"])
    window.composer.set_text("根据第二个文件写方案")
    window.request_plan()
    window.choose_files([])
    window.choose_target(Target(provider="codex", model="last"))
    assert len(window.bridge.turns) == 1 and window.bridge.turns[0].selection.files == ("a.md",)
    assert window.store.get(run.id).job.files == []
    complete(window)
    queued = window.bridge.turns[1]
    assert queued.kind == "plan" and queued.selection.files == ("b.md",)
    assert (
        queued.selection.target.model == "deep" and queued.selection.target.reasoning == "high"
    )
    assert window.selection().target.model == "last" and window.selection().files == ()
    window.bridge.progress.emit(request, "旧信号")
    assert "旧信号" not in window.composer.progress.label.text()


def test_only_success_advances_background_and_notifies(window, tmp_path):
    first = session(window, tmp_path)
    send(window, "一")
    request = window.current
    send(window, "二")
    other = session(window, tmp_path)
    send(window, "另一个会话")
    other_request = window.current
    complete(window, request)
    assert window.bridge.calls[-1] == ("consult", first.id, "二")
    assert window.current == other_request
    complete(window, window.pending[first.id].request)
    assert window.run_id == other.id
    assert first.id in window.notices
    window._task_menu()
    assert any("回复已就绪" in action.text() for action in window.sidebar.task_menu.actions())
    window._pick_session(first.id)
    assert first.id not in window.notices
    assert not window.composer.busy()


def test_pause_retry_and_stale_withdrawal(window, tmp_path):
    run = session(window, tmp_path)
    send(window, "请求")
    send(window, "下一条")
    queued = window.composer.queue.items[0]
    window.composer.set_text("正在补充")
    window.bridge.failed.emit(window.current, "模拟失败")
    assert window.composer.input.toPlainText() == "正在补充"
    assert run.id in window.paused and not window.current
    assert [entry.text for entry in window.composer.queue.items] == ["请求", "下一条"]
    window.composer.queue.proceed.click()
    assert window.bridge.turns[-1].text == "请求"
    complete(window)
    assert window.bridge.turns[-1].text == "下一条"
    send(window, "再下一条")
    window.withdraw(queued)
    assert window.composer.queue.items[0].text == "再下一条"
    window.composer.queue.recall.click()
    assert window.composer.input.toPlainText() == "再下一条"
    assert not window.composer.queue.items


def test_cancel_stops_queue_and_ignores_late_success(window, tmp_path):
    run = session(window, tmp_path)
    send(window, "取消我")
    cancelled = window.current
    send(window, "稍后再发")
    window.composer.set_text("保留文字")
    window.composer.progress.cancel_button.click()
    complete(window, cancelled)
    assert not window.current and run.id in window.paused
    assert window.composer.input.toPlainText() == "保留文字"
    assert len(window.bridge.turns) == 1
    window.resume_queue()
    assert window.bridge.turns[-1].text == "稍后再发"


def test_restart_restores_queue_paused_and_unsent_draft(window, app, tmp_path):
    run = session(window, tmp_path)
    send(window, "在途")
    send(window, "未发送")
    window.composer.set_text("未写完")
    window.close()
    replacement = MainWindow(window.store, Stub(), window.backends)
    try:
        replacement.show()
        app.processEvents()
        assert not replacement.bridge.calls
        assert replacement.run_id == run.id and run.id in replacement.paused
        assert replacement.composer.input.toPlainText() == "未写完"
        replacement.composer.queue.proceed.click()
        assert replacement.bridge.turns[-1].text == "未发送"
    finally:
        replacement.close()


def test_model_and_depth_inside_window(window, monkeypatch, app):
    monkeypatch.setattr("relay.ui.settings.quick_picker.unavailable", lambda _: "")
    window.backends["second"] = Backend(label="Claude", kind="claude")
    window.composer.model.click()
    picker = window.quick_menu
    assert isinstance(picker, ModelMenu) and picker.window() is window and not picker.isWindow()
    picker.custom.click()
    picker.search.setText("model-123")
    QTest.keyClick(picker.search, Qt.Key.Key_Return)
    assert not window.quick_menu and window.default_target().model == "model-123"
    window.composer.depth.click()
    assert isinstance(window.quick_menu, DepthMenu)
    window.quick_menu.options["high"].click()
    assert window.default_target().reasoning == "high"
    window.composer.model.click()
    window.quick_menu.search.setText("Claude")
    QTest.keyClick(window.quick_menu.search, Qt.Key.Key_Return)
    assert window.default_target().provider == "second"
    assert not window.composer.depth.isHidden()
    assert not window.default_target().reasoning
    window.composer.model.click()
    QTest.keyClick(window.quick_menu.search, Qt.Key.Key_Escape)
    app.processEvents()
    assert not window.quick_menu


def test_home_carousel_loads_flow_without_model_call(window, tmp_path, app):
    window.open_project(tmp_path)
    carousel = window.session_view.scenarios
    assert carousel.isVisible()
    carousel.step()
    QTest.qWait(360)
    assert carousel.index == 1 and not carousel.timer.isActive()
    assert carousel.cards["数模竞赛"].isVisible()
    carousel.cards["数模竞赛"].click()
    run = session(window, tmp_path, False)
    window.bridge.finished.emit(window.creating, "session", run)
    assert window.bridge.calls[-1][0] == "edit_plan"
    assert window.bridge.calls[-1][2].name == "数模竞赛"
    assert not window.bridge.turns


def test_slash_commands_and_drop_validation(window, tmp_path):
    QTest.keyClick(window.composer.input, Qt.Key.Key_Slash)
    window.quick_menu.search.setText("model")
    QTest.keyClick(window.quick_menu.search, Qt.Key.Key_Return)
    assert isinstance(window.quick_menu, ModelMenu)
    window.quick_menu.hide()
    assert not window.composer.input.toPlainText()
    root = tmp_path / "root"
    root.mkdir()
    doc = root / "说明.md"
    doc.write_text("ok")
    window.drop_files([str(root)])
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(doc))])
    window.composer.input.insertFromMimeData(mime)
    assert window.selection().files == ("说明.md",)
    for path in (root / ".env", tmp_path / "other.txt"):
        path.write_text("secret")
        window.drop_files([str(path)])
        assert window.selection().files == ("说明.md",)
        assert "无法添加" in window.statusBar().currentMessage()


def test_search_earlier_reply_and_copy_code(window, tmp_path, app):
    run = session(window, tmp_path)
    answer = "早期回答\n\n```python\nprint(123)\n```"
    run.chat = [ChatLine(role="controller", text=answer)] + [
        ChatLine(role="user", text=f"问题 {i}") for i in range(30)
    ]
    window.show_run(run)
    app.processEvents()
    assert window.thread.first_line > 0
    window.find_messages()
    finder = window.session_view.finder
    finder.input.setText("早期")
    app.processEvents()
    assert finder.counter.text() == "1 / 1" and window.thread.first_line == 0
    assert window.thread.entries[0].extraSelections()
    tools = window.thread.body.findChild(ReplyTools)
    tools.code.click()
    assert app.clipboard().text() == "print(123)"
    tools.copy.click()
    assert app.clipboard().text() == answer
    QTest.keyClick(finder.input, Qt.Key.Key_Escape)
    assert finder.isHidden()
    window.thread.jump_latest()
    bar = window.thread.verticalScrollBar()
    assert bar.value() == bar.maximum()
    assert code_blocks("~~~js\nconst x = 1\n~~~") == [("js", "const x = 1")]


def test_pause_does_not_interrupt_current_or_change_files(window, tmp_path):
    session(window, tmp_path)
    for name in ("a.md", "b.md"):
        (tmp_path / name).write_text("text")
    window.choose_files(["a.md", "b.md"])
    send(window, "A")
    send(window, "B")
    window.composer.attachments.chips[0].click()
    assert window.selection().files == ("b.md",)
    queue = window.composer.queue
    queue._populate()
    queue.menu.actions()[0].trigger()
    assert window.current
    complete(window)
    assert not window.current and queue.proceed.isVisible()
    queue.proceed.click()
    assert window.bridge.turns[-1].selection.files == ("a.md", "b.md")
    assert window.selection().files == ("b.md",)


def test_project_switch_does_not_carry_attachments(window, tmp_path):
    other = tmp_path / "different"
    other.mkdir()
    window.open_project(tmp_path)
    window.choose_files(["one.txt"])
    window.composer.set_text("项目一")
    window.open_project(other)
    assert not window.selection().files
    assert not window.composer.attachments.isVisible()
    assert not window.composer.input.toPlainText()
    window.open_project(tmp_path)
    assert window.selection().files == ("one.txt",)
    assert window.composer.input.toPlainText() == "项目一"
