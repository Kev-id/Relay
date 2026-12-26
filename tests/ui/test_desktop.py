from PySide6.QtWidgets import QApplication, QLabel, QMessageBox, QTextBrowser

from relay.core.state import ChatLine, Store
from relay.providers import Backend, Target
from relay.ui import theme
from relay.ui.window import MainWindow

from .support import Stub, build_run


def test_window_shows_run_and_approves(app, data_dir, tmp_path):
    root = tmp_path / "项目 空格"
    root.mkdir()
    (root / "a.py").write_text("x=1\n", encoding="utf-8")
    store = Store(tmp_path / "runs.sqlite3")
    run = build_run(root)
    store.save(run)
    bridge = Stub()
    window = MainWindow(
        store, bridge, {"codex": Backend(label="Codex", kind="codex")}, str(root)
    )
    window.active.run_id = run.id
    window.active.serial = -1
    window.poll()
    app.processEvents()

    assert set(window.board.cards) == {"design", "build", "quality", "tests", "fix"}
    assert "检查项目" in window.session_view.title.full
    assert window.sidebar.project_name.text() == root.name
    assert "2 change(s)" in window.session_view.undo_button.text()
    assert window.thread.result is not None
    assert window.stack.currentIndex() == 1

    window.select_node("design")
    assert window.panel.title.text() == "需求与设计"
    assert not window.panel.isHidden()
    window.open_detail("design")
    assert "先看现有代码" in window.detail.output.toPlainText()
    window.close_detail()

    window.panel.skip.click()
    assert ("change", run.id, "skip", "", "design") in bridge.calls
    bridge.finished.emit(bridge.count, "change", run)

    window.panel.primary.click()
    assert ("change", run.id, "approve", "", "design") in bridge.calls
    bridge.finished.emit(bridge.count, "change", run)

    window.select_node("quality")
    window.open_detail("quality")
    assert "允许修改函数签名" in window.detail.output.toPlainText()
    window.close_detail()
    assert "允许修改函数签名" in window.panel.banner_text.text()
    window.panel.feedback.setPlainText("可以，保持兼容")
    window.panel.primary.click()
    assert ("change", run.id, "revise", "可以，保持兼容", "quality") in bridge.calls

    running = build_run(root)
    running.status = "running"
    store.save(running)
    window.active.run_id = running.id
    window.active.serial = -1
    window.poll()
    window.runs.stop_run()
    assert ("change", running.id, "cancel", "", "") in bridge.calls
    window.active.run.status = "cancelled"
    window.close()
    assert ("close",) in bridge.calls


def test_new_session_opens_recent_run_from_sidebar(app, data_dir, tmp_path):
    root = tmp_path / "项目"
    root.mkdir()
    store = Store(tmp_path / "runs.sqlite3")
    run = build_run(root)
    run.status = "completed"
    store.save(run)
    window = MainWindow(
        store, Stub(), {"codex": Backend(label="Codex", kind="codex")}, str(root)
    )
    app.processEvents()
    assert not window.session_view.welcome.isHidden()
    assert window.composer.mode == "draft"
    assert window.sessions.count() == 2
    window.sessions.setCurrentRow(1)
    app.processEvents()
    assert window.active.run_id == run.id
    window.active.run.status = "completed"
    window.close()


def test_window_chat_sends_message(app, data_dir, tmp_path):
    root = tmp_path / "项目"
    root.mkdir()
    store = Store(tmp_path / "runs.sqlite3")
    run = build_run(root)
    run.job.controller = Target(provider="codex")
    run.chat.append(ChatLine(role="controller", text="已经按计划开始。"))
    store.save(run)
    bridge = Stub()
    window = MainWindow(
        store, bridge, {"codex": Backend(label="Codex", kind="codex")}, str(root)
    )
    window.active.run_id = run.id
    window.active.serial = -1
    window.poll()
    app.processEvents()
    labels = [label.text() for label in window.thread.body.findChildren(QLabel)]
    texts = [view.toPlainText() for view in window.thread.body.findChildren(QTextBrowser)]
    assert any("已经按计划开始" in text for text in labels + texts)
    window.composer.set_text("再检查一下边界情况")
    window.composer.submit()
    assert ("message", run.id, "再检查一下边界情况") in bridge.calls
    window.close()


def test_window_reverts_single_file(app, data_dir, tmp_path, monkeypatch):
    root = tmp_path / "项目"
    root.mkdir()
    store = Store(tmp_path / "runs.sqlite3")
    run = build_run(root)
    run.status = "completed"
    store.save(run)
    bridge = Stub()
    window = MainWindow(
        store, bridge, {"codex": Backend(label="Codex", kind="codex")}, str(root)
    )
    window.active.run_id = run.id
    window.active.serial = -1
    window.poll()
    monkeypatch.setattr(
        QMessageBox,
        "question",
        staticmethod(lambda *args, **kwargs: QMessageBox.StandardButton.Yes),
    )
    window.workspace.revert_one("a.py")
    assert ("undo", run.id, ["a.py"]) in bridge.calls
    window.close()


def test_board_mode_hides_composer(app, data_dir, tmp_path):
    root = tmp_path / "项目"
    root.mkdir()
    store = Store(tmp_path / "runs.sqlite3")
    run = build_run(root)
    run.status = "running"
    store.save(run)
    window = MainWindow(
        store, Stub(), {"codex": Backend(label="Codex", kind="codex")}, str(root)
    )
    window.active.run_id = run.id
    window.active.serial = -1
    window.poll()
    window.show_board(True)
    assert window.session_view.view_stack.currentIndex() == 1
    assert window.session_view.composer_holder.isHidden()
    window.show_board(False)
    assert window.session_view.view_stack.currentIndex() == 0
    assert not window.session_view.composer_holder.isHidden()
    window.active.run.status = "cancelled"
    window.close()


def test_sidebar_session_row_elides_dynamically(window, tmp_path, app):
    run = build_run(tmp_path)
    run.job.question = "这是一个很长的会话标题用来验证显示" * 4
    window.store.save(run)
    window.history.refresh_sessions()
    app.processEvents()
    item = window.sessions.item(1)
    assert window.sessions.itemWidget(item) is None
    assert run.job.question in item.toolTip()
    assert not window.sessions.grab().isNull()


def test_tooltip_is_light(app):
    from PySide6.QtGui import QPalette

    palette = QApplication.instance().palette()
    assert palette.color(QPalette.ColorRole.ToolTipBase).name().lower() == theme.SURFACE1
    assert palette.color(QPalette.ColorRole.ToolTipText).name().lower() == theme.TEXT


def test_history_includes_workspace(app, data_dir, tmp_path):
    store = Store(tmp_path / "runs.sqlite3")
    run = build_run(tmp_path)
    store.save(run)
    rows = store.history()
    assert rows[0]["project"] == str(tmp_path)
