"""覆盖从空白页发起任务、跨项目切换以及聊天和工作流之间的跳转。"""

from PySide6.QtCore import Qt, QThreadPool
from PySide6.QtWidgets import QMessageBox, QTextBrowser

from relay.core.blueprint import presets
from relay.core.state import ChatLine, Job, Run
from relay.providers import Backend, Target
from relay.ui.files import FilePicker
from relay.ui.settings import ModelPicker

from .support import build_run


def draft(window, project):
    run = Run(
        job=Job(template="draft", project=str(project), controller=Target(provider="codex")),
        status="draft",
    )
    window.store.save(run)
    return run


def test_one_click_plan_uses_selected_project_and_unsent_goal(window, tmp_path):
    window.workspace.open_project(tmp_path)
    goal = "找出三个候选方案，比较成本"
    window.composer.set_text(goal)
    window.composer.plan.click()
    bridge = window.bridge
    assert bridge.calls[0][:2] == ("session", str(tmp_path))
    run = draft(window, tmp_path)
    bridge.finished.emit(bridge.count, "session", run)
    assert bridge.calls[-1] == ("plan", run.id, goal)
    assert window.composer.busy()
    window.runs.cancel_current()
    assert window.composer.input.toPlainText() == goal
    assert not window.composer.busy()


def test_template_start_includes_unsent_input_and_returns_to_chat(window, tmp_path):
    run = draft(window, tmp_path)
    run.job.flow = presets("codex", "codex")[0]
    window.store.save(run)
    window.activate_session(run)
    window.composer.set_text("保存一份报告")
    window.show_board(True)
    window.session.begin_run()
    assert window.bridge.calls[-1] == ("begin", run.id, "保存一份报告")
    assert window.session_view.chat_mode.isChecked()
    assert not window.composer.isHidden()


def test_inflight_failure_restores_text_only_in_own_session(window, tmp_path):
    first = draft(window, tmp_path)
    second = draft(window, tmp_path)
    window.activate_session(first)
    window.composer.set_text("第一份草稿")
    window.composer.submit()
    request = window.active.current
    window.activate_session(second)
    assert window.composer.input.isEnabled()
    window.composer.set_text("第二份草稿")
    window.bridge.failed.emit(request, "超时")
    assert window.composer.input.toPlainText() == "第二份草稿"
    window.history.load_run(first.id)
    assert window.composer.input.toPlainText() == "第一份草稿"
    assert window.composer.input.isEnabled()


def test_blank_goal_cannot_follow_another_project(window, tmp_path):
    first = tmp_path / "项目一"
    second = tmp_path / "项目二"
    first.mkdir()
    second.mkdir()
    window.workspace.open_project(first)
    window.composer.set_text("项目一的内容")
    window.session.new_session()
    assert window.composer.input.toPlainText() == "项目一的内容"
    window.activate_session(draft(window, second))
    window.session.new_session()
    assert window.active.project == second
    assert not window.composer.input.toPlainText()
    window.activate_session(draft(window, first))
    window.session.new_session()
    assert window.composer.input.toPlainText() == "项目一的内容"


def test_feedback_and_selected_node_survive_refresh_and_resize(window, tmp_path, app):
    run = build_run(tmp_path)
    window.store.save(run)
    window.activate_session(run)
    window.thread.result.button.click()
    assert window.active.selected == "design"
    window.select_node("quality")
    window.panel.feedback.setPlainText("保留 API")
    run.steps["quality"].activity = "新的进度"
    window.show_run(run)
    assert window.panel.feedback.toPlainText() == "保留 API"
    window.show_board(True)
    window.resize(960, 620)
    for _ in range(4):
        app.processEvents()
    assert window.panel.primary.isVisible()
    card = window.board.cards["quality"]
    assert not card.visibleRegion().isEmpty()
    assert window.board.scroll.horizontalScrollBar().value() > 0
    window.show_board(False)
    assert window.panel.feedback.toPlainText() == "保留 API"


def test_completed_output_opens_directly_and_long_messages_wrap(window, tmp_path, app):
    run = build_run(tmp_path)
    run.status = "completed"
    run.steps = {"tests": run.steps["tests"]}
    text = "<b>按原文显示</b> " + "这是一个较长的描述。" * 12
    run.chat = [ChatLine(role="user", text=text)]
    window.store.save(run)
    window.activate_session(run)
    window.resize(960, 620)
    for _ in range(4):
        app.processEvents()
    bubble = window.thread.body.findChild(QTextBrowser)
    assert bubble.toPlainText() == text
    assert bubble.height() > bubble.fontMetrics().height() * 2
    assert not bubble.verticalScrollBar().maximum()
    assert not bubble.horizontalScrollBar().maximum()
    window.thread.result.button.click()
    assert window.stack.currentWidget() == window.detail
    assert "负数用例" in window.detail.output.toPlainText()
    window.close_detail()
    assert window.panel.isHidden()


def test_file_checks_survive_filter_and_uncheck(app, tmp_path):
    for name in ("a.txt", "b.txt"):
        (tmp_path / name).write_text(name)
    picker = FilePicker(tmp_path, ["b.txt"])
    assert QThreadPool.globalInstance().waitForDone(5000)
    app.processEvents()
    assert picker.search.isEnabled()
    picker.search.setText("a.")
    picker.list.item(0).setCheckState(Qt.CheckState.Checked)
    picker.search.setText("b.")
    picker.list.item(0).setCheckState(Qt.CheckState.Unchecked)
    picker.search.clear()
    assert picker.selection() == ["a.txt"]
    picker.close()


def test_editors_are_scoped_to_project_and_honor_cancel(window, tmp_path, monkeypatch):
    for name in ["alpha", "beta"]:
        root = tmp_path / name
        root.mkdir()
        (root / "notes.txt").write_text(name)
        window.workspace.open_project(root)
        window.workspace.open_file("notes.txt")
    a, b = window.workspace.editors.values()
    assert a.edit.toPlainText() == "alpha"
    assert b.edit.toPlainText() == "beta"
    a.edit.insertPlainText("draft")
    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.StandardButton.Cancel)
    a.load()
    a.reject()
    assert a.isVisible()
    assert a.edit.toPlainText() == "draftalpha"
    a.save()
    assert (tmp_path / "alpha" / "notes.txt").read_text() == "draftalpha"
    assert (tmp_path / "beta" / "notes.txt").read_text() == "beta"


def test_picker_default_is_empty_and_service_switch_discards_model(app, monkeypatch):
    monkeypatch.setattr("relay.ui.settings.picker.unavailable", lambda _: "")
    picker = ModelPicker(
        {
            "first": Backend(label="A", kind="codex"),
            "second": Backend(label="B", kind="claude"),
        }
    )
    assert picker.target().model == ""
    picker.model.setEditText("custom-model")
    picker.reasoning.setCurrentIndex(3)
    picker.service.setCurrentIndex(1)
    assert picker.target() == Target(provider="second")
    picker.close()
