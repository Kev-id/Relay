"""联合评审、结果对照、会话整理和文件搜索。"""

from PySide6.QtCore import QThreadPool
from PySide6.QtWidgets import QApplication, QFileDialog, QTextBrowser

from relay.core.state import ChatLine, Job, Run, Step
from relay.providers import Backend, Target
from relay.ui.session.results import ResultsDialog
from relay.ui.session.review import ReviewDialog

from .support import build_run


def test_unavailable_saved_service_is_not_replaced_implicitly(window):
    assert window.models.default_target().provider == "codex"
    window.active.settings["controller"] = "missing"
    assert window.models.default_target() is None


def test_editing_node_preserves_role_and_clears_model_when_switching_services(app):
    from relay.core.review import review_flow
    from relay.ui.node import BlueprintDialog

    target = Target(provider="codex", model="custom", reasoning="high", instruction="核对证据")
    flow = review_flow([target, target], target)
    dialog = BlueprintDialog(
        flow,
        {
            "codex": Backend(kind="codex", label="Codex"),
            "second": Backend(kind="claude", label="Claude"),
        },
    )
    assert dialog._build().nodes[0].target == target
    dialog.f_provider.setCurrentIndex(1)
    assert dialog._build().nodes[0].target == Target(provider="second", instruction="核对证据")
    dialog.close()


def test_long_edge_runs_outside_intermediate_card():
    from PySide6.QtCore import QPointF, QRectF

    from relay.ui.board.view import dependency_path

    path = dependency_path(QPointF(290, 260), QPointF(651, 140))
    obstacle = QRectF(340, 60, 258, 360)
    assert not any(obstacle.contains(path.pointAtPercent(i / 100)) for i in range(101))


def test_hidden_board_does_not_animate(window, tmp_path, app):
    run = build_run(tmp_path)
    window.store.save(run)
    window.activate_session(run)
    window.show_board(True)
    app.processEvents()
    card = window.board.cards["build"]
    assert card.timer.isActive()
    window.show_board(False)
    app.processEvents()
    assert not card.timer.isActive() and not card.dot.timer.isActive()
    assert not window.board.arrows.timer.isActive()


def test_review_dialog_selects_roles_and_preserves_ids(app):
    backends = {
        "codex": Backend(kind="codex", label="Codex"),
        "second": Backend(kind="claude", label="Claude"),
    }
    dialog = ReviewDialog(backends, Target(provider="codex", model="chosen-model"))
    dialog.show()
    dialog.count.setCurrentIndex(2)
    assert dialog.members[-1].isVisible()
    dialog.members[1].model.setText("alternate")
    dialog.cross.setChecked(False)
    dialog.accept()
    flow = dialog.flow
    assert len(flow.nodes) == 5
    assert flow.nodes[0].target.model == flow.nodes[-1].target.model == "chosen-model"
    assert flow.nodes[1].target == Target(provider="second", model="alternate")
    assert flow.nodes[-1].needs == [f"idea_{i + 1}" for i in range(4)]


def test_results_dialog_can_search_copy_and_export_without_request_context(
    app, tmp_path, monkeypatch
):
    run = build_run(tmp_path)
    run.steps["design"].context = "这是请求内容"
    dialog = ResultsDialog(run)
    dialog.show()
    app.processEvents()
    left, right = dialog.panes
    assert left.entry().step is run.steps["design"]
    dialog.search.setText("现有代码")
    dialog.find()
    assert left.output.textCursor().selectedText() == "现有代码"
    assert not right.output.textCursor().hasSelection()
    left.copy.click()
    assert QApplication.clipboard().text() == run.steps["design"].text
    path = tmp_path / "report.md"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_: (str(path), ""))
    dialog.save()
    report = path.read_text(encoding="utf8")
    assert "现有代码" in report and "这是请求内容" not in report
    dialog.close()


def test_session_metadata_filters_and_search(window, tmp_path):
    run = build_run(tmp_path)
    window.store.save(run)
    window.history._organize(run.id, label="验证入口", pinned=True)
    assert window.sessions.item(0).text() == "Pinned"
    window.history.set_history_filter("attention")
    assert window.sessions.count() == 2
    window.sidebar.search.setText("找不到的标题")
    assert window.sessions.count() == 0
    window.sidebar.search.clear()
    run.status = "completed"
    window.store.save(run)
    window.history.refresh_sessions()
    assert window.sessions.count() == 0
    window.history._organize(run.id, archived=True)
    window.history.set_history_filter("all")
    assert window.sessions.count() == 0
    window.history.set_history_filter("archived")
    assert window.sessions.item(1).text() == "验证入口"


def test_large_chat_reuses_rendered_messages_and_pages_earlier_text(window, app):
    run = Run(job=Job(template="draft"), status="draft")
    run.chat = [ChatLine(role="controller", text=str(i)) for i in range(100)]
    window.store.save(run)
    window.activate_session(run)
    app.processEvents()
    thread = window.thread
    views = thread.body.findChildren(QTextBrowser)
    assert len(views) == 20
    assert thread.earlier.isVisible()
    run.add_line(ChatLine(role="user", text="追问"))
    window.show_run(run)
    current = thread.body.findChildren(QTextBrowser)
    assert len(current) == 21 and current[0] is views[0]
    thread.earlier.click()
    app.processEvents()
    assert len(thread.body.findChildren(QTextBrowser)) == 41
    assert thread.shown[0].text == "60"


def test_switching_projects_drops_stale_background_search(window, tmp_path, app):
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    (a / "data_old.md").write_text("old")
    (b / "data_new.md").write_text("new")
    (b / ".env.data").write_text("private")
    tree = window.file_tree
    tree.set_root(a)
    tree.search.setText("data")
    tree._filter()
    tree.set_root(b)
    tree.search.setText("data")
    tree._filter()
    assert QThreadPool.globalInstance().waitForDone(5000)
    app.processEvents()
    assert tree.tree.topLevelItemCount() == 1
    assert tree.tree.topLevelItem(0).text(0) == "data_new.md"


def test_failed_node_only_offers_retry_with_its_permissions(window, tmp_path):
    run = build_run(tmp_path)
    run.status = "failed"
    run.steps = {"build": Step(title="实现", source="codex", state="failed", error="超时")}
    window.store.save(run)
    window.activate_session(run)
    window.thread.result.button.click()
    assert window.panel.retry_with.isVisible()
    window.panel.primary.click()
    assert window.bridge.calls[-1] == ("change", run.id, "retry", "", "build")
