from PySide6.QtWidgets import QFileDialog

from relay.core.blueprint import presets
from relay.core.state import Job, Run, Store
from relay.providers import Backend, Target
from relay.ui.window import MainWindow

from .support import Stub


def test_new_session_creates_draft_and_sends_goal(app, data_dir, tmp_path, monkeypatch):
    root = tmp_path / "库存项目"
    root.mkdir()
    store = Store(tmp_path / "runs.sqlite3")
    bridge = Stub()
    window = MainWindow(
        store, bridge, {"codex": Backend(label="Codex", kind="codex")}, str(root)
    )
    monkeypatch.setattr(
        QFileDialog,
        "getExistingDirectory",
        staticmethod(lambda *args, **kwargs: str(root)),
    )
    window.session.new_session("给库存页加导出 CSV")
    assert any(call[0] == "session" and call[1] == str(root) for call in bridge.calls)
    draft = Run(
        job=Job(
            template="draft",
            project=str(root),
            controller=Target(provider="codex"),
        ),
        status="draft",
    )
    store.save(draft)
    bridge.finished.emit(bridge.count, "session", draft)
    app.processEvents()
    app.processEvents()
    assert ("consult", draft.id, "给库存页加导出 CSV") in bridge.calls
    assert window.stack.currentIndex() == 1
    assert window.active.run_id == draft.id
    assert not window.composer.plan.isHidden()
    assert window.thread.plan_card is None
    window.close()


def test_draft_plan_card_and_start(app, data_dir, tmp_path):
    root = tmp_path / "项目"
    root.mkdir()
    store = Store(tmp_path / "runs.sqlite3")
    draft = Run(
        job=Job(
            template="draft",
            project=str(root),
            controller=Target(provider="codex"),
        ),
        status="draft",
    )
    store.save(draft)
    bridge = Stub()
    window = MainWindow(
        store, bridge, {"codex": Backend(label="Codex", kind="codex")}, str(root)
    )
    window.active.run_id = draft.id
    window.active.serial = -1
    window.poll()
    app.processEvents()
    assert window.thread.plan_card is None
    assert window.thread.activity is None

    draft.job.question = "修复库存导出"
    draft.job.flow = presets("codex", "claude", "codex")[0]
    draft.plan_version = 1
    store.save(draft)
    window.active.serial = -1
    window.poll()
    app.processEvents()
    assert window.thread.plan_card is not None
    assert not window.thread.plan_card.start.isHidden()
    assert not window.thread.plan_card.edit.isHidden()

    window.thread.plan_card.start.click()
    assert ("begin", draft.id, "") in bridge.calls
    window.close()


def test_draft_consult_keeps_composer(app, data_dir, tmp_path):
    root = tmp_path / "项目"
    root.mkdir()
    store = Store(tmp_path / "runs.sqlite3")
    draft = Run(
        job=Job(
            template="draft",
            project=str(root),
            controller=Target(provider="codex"),
        ),
        status="draft",
    )
    store.save(draft)
    bridge = Stub()
    window = MainWindow(
        store, bridge, {"codex": Backend(label="Codex", kind="codex")}, str(root)
    )
    window.active.run_id = draft.id
    window.active.serial = -1
    window.poll()
    window.composer.set_text("先看看项目结构，再给建议")
    window.composer.submit()
    assert ("consult", draft.id, "先看看项目结构，再给建议") in bridge.calls
    assert window.composer.input.isEnabled()
    assert window.composer.busy()
    request = window.active.current
    window.runs.cancel_current()
    assert ("cancel", request) in bridge.calls
    assert window.composer.input.isEnabled()
    window.close()


def test_new_session_can_bind_workspace_later(app, data_dir, tmp_path, monkeypatch):
    root = tmp_path / "项目"
    root.mkdir()
    store = Store(tmp_path / "runs.sqlite3")
    bridge = Stub()
    window = MainWindow(
        store, bridge, {"codex": Backend(label="Codex", kind="codex")}, str(root)
    )
    draft = Run(
        job=Job(
            template="draft",
            project="",
            controller=Target(provider="codex", model="gpt-5.3-codex", reasoning="high"),
        ),
        status="draft",
    )
    store.save(draft)
    window.session._session_ready(True, draft, "")
    app.processEvents()
    assert window.session_view.workspace_button.text() == "Bind workspace"
    monkeypatch.setattr(
        QFileDialog,
        "getExistingDirectory",
        staticmethod(lambda *args, **kwargs: str(root)),
    )
    window.workspace.choose_workspace()
    assert ("bind", draft.id, str(root)) in bridge.calls
    window.close()


def test_draft_shows_controller_model_and_reasoning(app, data_dir, tmp_path):
    root = tmp_path / "项目"
    root.mkdir()
    store = Store(tmp_path / "runs.sqlite3")
    draft = Run(
        job=Job(
            template="draft",
            project=str(root),
            controller=Target(provider="codex", model="gpt-5.3-codex", reasoning="high"),
        ),
        status="draft",
    )
    store.save(draft)
    window = MainWindow(
        store, Stub(), {"codex": Backend(label="Codex", kind="codex")}, str(root)
    )
    window.active.run_id = draft.id
    window.active.serial = -1
    window.poll()
    app.processEvents()
    label = window.composer.model.toolTip()
    assert "Codex" in window.composer.model.text()
    assert "gpt-5.3-codex" in label
    assert "High" in label
    window.close()
