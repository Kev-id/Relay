"""交互回归。用可控回调模拟首发、跨会话排队和异步失败。"""

from PySide6.QtCore import QMimeData, Qt, QUrl
from PySide6.QtTest import QTest

from relay.core.state import ChatLine, Job, Run
from relay.core.team.models import Team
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
        window.activate_session(run)
    return run


def send(window, text):
    window.composer.set_text(text)
    QTest.keyClick(window.composer.input, Qt.Key.Key_Return)


def complete(window, request=None):
    window.bridge.finished.emit(request or window.active.current, "consult", None)


def test_first_turn_is_frozen_before_session_ready(window, tmp_path):
    window.workspace.open_project(tmp_path)
    send(window, "第一条")
    creation = window.active.creating
    assert creation and window.composer.busy()
    assert not window.composer.input.toPlainText()
    window.models.choose_target(Target(provider="codex", model="next", reasoning="medium"))
    send(window, "第二条")
    window.composer.set_text("第三条还在写")
    run = session(window, tmp_path, False)
    window.bridge.finished.emit(creation, "session", run)
    assert window.active.run_id == run.id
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
    window.workspace.drop_files([str(first)])
    send(window, "分析")
    assert window.thread.shown[-1].text == "分析"
    request = window.active.current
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
    window.models.choose_target(Target(provider="codex", model="deep", reasoning="high"))
    window.models.choose_files(["b.md"])
    window.composer.set_text("根据第二个文件写方案")
    window.session.request_plan()
    window.models.choose_files([])
    window.models.choose_target(Target(provider="codex", model="last"))
    assert len(window.bridge.turns) == 1 and window.bridge.turns[0].selection.files == ("a.md",)
    assert window.store.get(run.id).job.files == []
    complete(window)
    queued = window.bridge.turns[1]
    assert queued.kind == "plan" and queued.selection.files == ("b.md",)
    assert (
        queued.selection.target.model == "deep" and queued.selection.target.reasoning == "high"
    )
    assert (
        window.models.selection().target.model == "last"
        and window.models.selection().files == ()
    )
    window.bridge.progress.emit(request, "旧信号")
    assert "旧信号" not in window.composer.progress.label.text()


def test_only_success_advances_background_and_notifies(window, tmp_path):
    first = session(window, tmp_path)
    send(window, "一")
    request = window.active.current
    send(window, "二")
    other = session(window, tmp_path)
    send(window, "另一个会话")
    other_request = window.active.current
    complete(window, request)
    assert window.bridge.calls[-1] == ("consult", first.id, "二")
    assert window.active.current == other_request
    complete(window, window.active.outbox.pending[first.id].request)
    assert window.active.run_id == other.id
    assert first.id in window.history.notices
    window.history.task_menu()
    assert any("Reply ready" in action.text() for action in window.sidebar.task_menu.actions())
    window.history.pick_session(first.id)
    assert first.id not in window.history.notices
    assert not window.composer.busy()


def test_pause_retry_and_stale_withdrawal(window, tmp_path):
    run = session(window, tmp_path)
    send(window, "请求")
    send(window, "下一条")
    queued = window.composer.queue.items[0]
    window.composer.set_text("正在补充")
    window.bridge.failed.emit(window.active.current, "模拟失败")
    assert window.composer.input.toPlainText() == "正在补充"
    assert run.id in window.active.outbox.paused and not window.active.current
    assert [entry.text for entry in window.composer.queue.items] == ["请求", "下一条"]
    window.composer.queue.proceed.click()
    assert window.bridge.turns[-1].text == "请求"
    complete(window)
    assert window.bridge.turns[-1].text == "下一条"
    send(window, "再下一条")
    window.chat.withdraw(queued)
    assert window.composer.queue.items[0].text == "再下一条"
    window.composer.queue.recall.click()
    assert window.composer.input.toPlainText() == "再下一条"
    assert not window.composer.queue.items


def test_cancel_stops_queue_and_ignores_late_success(window, tmp_path):
    run = session(window, tmp_path)
    send(window, "取消我")
    cancelled = window.active.current
    send(window, "稍后再发")
    window.composer.set_text("保留文字")
    window.composer.progress.cancel_button.click()
    complete(window, cancelled)
    assert not window.active.current and run.id in window.active.outbox.paused
    assert window.composer.input.toPlainText() == "保留文字"
    assert len(window.bridge.turns) == 1
    window.chat.resume_queue()
    assert window.bridge.turns[-1].text == "稍后再发"


def test_restart_restores_queue_paused_and_unsent_draft(window, app, tmp_path):
    run = session(window, tmp_path)
    send(window, "在途")
    send(window, "未发送")
    window.composer.set_text("未写完")
    window.close()
    replacement = MainWindow(window.store, Stub(), window.models.backends)
    try:
        replacement.show()
        app.processEvents()
        assert not replacement.bridge.calls
        assert (
            replacement.active.run_id == run.id and run.id in replacement.active.outbox.paused
        )
        assert replacement.composer.input.toPlainText() == "未写完"
        replacement.composer.queue.proceed.click()
        assert replacement.bridge.turns[-1].text == "未发送"
    finally:
        replacement.close()


def test_model_and_depth_inside_window(window, monkeypatch, app):
    monkeypatch.setattr("relay.ui.settings.quick_picker.unavailable", lambda _: "")
    window.models.backends["second"] = Backend(label="Claude", kind="claude")
    window.composer.model.click()
    picker = window.models.quick_menu
    assert isinstance(picker, ModelMenu) and picker.window() is window and not picker.isWindow()
    picker.custom.click()
    picker.search.setText("model-123")
    QTest.keyClick(picker.search, Qt.Key.Key_Return)
    assert not window.models.quick_menu and window.models.default_target().model == "model-123"
    window.composer.depth.click()
    assert isinstance(window.models.quick_menu, DepthMenu)
    window.models.quick_menu.options["high"].click()
    assert window.models.default_target().reasoning == "high"
    window.composer.model.click()
    window.models.quick_menu.search.setText("Claude")
    QTest.keyClick(window.models.quick_menu.search, Qt.Key.Key_Return)
    assert window.models.default_target().provider == "second"
    assert not window.composer.depth.isHidden()
    assert not window.models.default_target().reasoning
    window.composer.model.click()
    QTest.keyClick(window.models.quick_menu.search, Qt.Key.Key_Escape)
    app.processEvents()
    assert not window.models.quick_menu


def test_home_carousel_loads_flow_without_model_call(window, tmp_path, app):
    window.workspace.open_project(tmp_path)
    carousel = window.session_view.scenarios
    assert carousel.isVisible()
    carousel.step()
    QTest.qWait(360)
    assert carousel.index == 1 and not carousel.timer.isActive()
    assert carousel.cards["math-modeling"].isVisible()
    carousel.cards["math-modeling"].click()
    run = session(window, tmp_path, False)
    window.bridge.finished.emit(window.active.creating, "session", run)
    assert window.bridge.calls[-1][0] == "edit_plan"
    assert window.bridge.calls[-1][2].name == "数模竞赛"
    assert not window.bridge.turns


def test_slash_commands_and_drop_validation(window, tmp_path):
    QTest.keyClick(window.composer.input, Qt.Key.Key_Slash)
    window.models.quick_menu.search.setText("model")
    QTest.keyClick(window.models.quick_menu.search, Qt.Key.Key_Return)
    assert isinstance(window.models.quick_menu, ModelMenu)
    window.models.quick_menu.hide()
    assert not window.composer.input.toPlainText()
    root = tmp_path / "root"
    root.mkdir()
    doc = root / "说明.md"
    doc.write_text("ok")
    window.workspace.drop_files([str(root)])
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(doc))])
    window.composer.input.insertFromMimeData(mime)
    assert window.models.selection().files == ("说明.md",)
    for path in (root / ".env", tmp_path / "other.txt"):
        path.write_text("secret")
        window.workspace.drop_files([str(path)])
        assert window.models.selection().files == ("说明.md",)
        assert "Cannot add" in window.statusBar().currentMessage()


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
    window.models.choose_files(["a.md", "b.md"])
    send(window, "A")
    send(window, "B")
    window.composer.attachments.chips[0].click()
    assert window.models.selection().files == ("b.md",)
    queue = window.composer.queue
    queue._populate()
    queue.menu.actions()[0].trigger()
    assert window.active.current
    complete(window)
    assert not window.active.current and queue.proceed.isVisible()
    queue.proceed.click()
    assert window.bridge.turns[-1].selection.files == ("a.md", "b.md")
    assert window.models.selection().files == ("b.md",)


def test_project_switch_does_not_carry_attachments(window, tmp_path):
    other = tmp_path / "different"
    other.mkdir()
    window.workspace.open_project(tmp_path)
    window.models.choose_files(["one.txt"])
    window.composer.set_text("项目一")
    window.workspace.open_project(other)
    assert not window.models.selection().files
    assert not window.composer.attachments.isVisible()
    assert not window.composer.input.toPlainText()
    window.workspace.open_project(tmp_path)
    assert window.models.selection().files == ("one.txt",)
    assert window.composer.input.toPlainText() == "项目一"


def test_each_mode_creates_its_own_first_session(window, tmp_path):
    """两个首页都发出第一条消息，后发的会话先创建成功。"""
    send(window, "独立工作流")
    workflow_request = window.active.creating
    window.team.switch_mode(True)
    send(window, "自由协作")
    team_request = window.active.creating
    assert team_request and team_request != workflow_request
    team = session(window, tmp_path, False)
    team.team = Team()
    window.store.save(team)
    window.bridge.finished.emit(team_request, "session", team)
    window.composer.set_text("自由协作草稿")
    workflow = session(window, tmp_path, False)
    window.bridge.finished.emit(workflow_request, "session", workflow)

    assert window.active.run_id == team.id
    assert window.composer.input.toPlainText() == "自由协作草稿"
    assert window.active.outbox.pending[team.id].turn.text == "自由协作"
    assert window.active.outbox.pending[workflow.id].turn.text == "独立工作流"


def test_hidden_creation_failure_keeps_other_draft_untouched(window):
    send(window, "创建失败后保留我")
    request = window.active.creating
    window.team.switch_mode(True)
    window.composer.set_text("另一个模式")
    window.bridge.failed.emit(request, "创建失败")
    assert window.composer.input.toPlainText() == "另一个模式"
    window.team.switch_mode(False)
    assert window.composer.input.toPlainText() == "创建失败后保留我"
    assert not window.active.draft().queue
    assert not window.bridge.turns
