"""Offline engineering acceptance checks: resource cleanup, realistic DB, and simulated UI flows.

All tests here use temporary directories, SQLite, and Stub/mocked providers — no real CLI
subprocess or paid model quota is invoked.
"""

import gc

from relay.application.bridge import Bridge
from relay.core.blueprint import presets
from relay.core.sessions.models import ChatLine, Job, Run
from relay.core.team.models import Team
from relay.i18n import manager as i18n
from relay.providers import Backend, Target
from relay.storage.runs import Store
from relay.ui.window import MainWindow
from tests.core.test_documents import NAME, sample_word

from .support import Stub, build_run


def test_retranslate_preserves_components_bound_during_retranslate(app):
    seen = []
    children = []

    class Child:
        def retranslate(self):
            seen.append("child")

    class Parent:
        def retranslate(self):
            seen.append("parent")
            if not children:
                child = Child()
                children.append(child)
                i18n.bind(child)

    parent = Parent()
    i18n.bind(parent)
    i18n.retranslate()
    assert seen == ["parent"]
    i18n.retranslate()
    assert seen == ["parent", "parent", "child"]


def test_repeated_session_switches_and_language_toggles_clean_up_resources(
    app, data_dir, tmp_path, monkeypatch
):
    monkeypatch.setattr("relay.ui.shell.controllers.models.unavailable", lambda _: "")
    store = Store(data_dir / "runs.sqlite3")
    backends = {
        "codex": Backend(label="Codex", kind="codex"),
        "agy": Backend(label="AGY", kind="agy"),
    }

    # Populate realistic multi-mode history DB (120 rows including pinned, tagged, archived, trash).
    sample_runs = []
    for idx in range(120):
        if idx % 3 == 0:
            run = Run(
                job=Job(
                    template="draft",
                    question=f"Free task {idx}",
                    project=str(tmp_path),
                    controller=Target(provider="codex"),
                ),
                status="draft",
                chat=[ChatLine(role="user", text=f"Free task {idx}")],
                team=Team(),
            )
        elif idx % 3 == 1:
            run = build_run(tmp_path)
            run.status = "completed"
        else:
            run = Run(
                job=Job(
                    template="draft",
                    question=f"Plan draft {idx}",
                    flow=presets("codex", "agy")[0],
                    project=str(tmp_path),
                    controller=Target(provider="codex"),
                ),
                status="draft",
                chat=[ChatLine(role="user", text=f"Plan draft {idx}")],
            )
        store.save(run)
        if idx < 6:
            sample_runs.append(run)
        if idx % 10 == 0:
            store.organize(run.id, pinned=1, tags=["alpha", f"g{idx % 4}"])
        elif idx % 15 == 0:
            store.organize(run.id, archived=1)
        elif idx % 25 == 0:
            store.organize(run.id, deleted=1)

    bridge = Bridge(store, backends)
    win = MainWindow(store, bridge, backends)
    win.show()
    app.processEvents()

    try:
        assert len(store.history()) > 100
        # Warm one full cycle so lazily created widgets are registered before measuring growth.
        for run in sample_runs:
            win.activate_session(run)
        win.activate_session(None)
        i18n.activate(app, "zh")
        i18n.activate(app, "en")
        app.processEvents()
        gc.collect()
        baseline_bindings = len(i18n._components)

        for _ in range(10):
            for run in sample_runs:
                win.activate_session(run)
            win.activate_session(None)
            i18n.activate(app, "zh")
            i18n.activate(app, "en")
            app.processEvents()
        gc.collect()
        # Live i18n bindings must not grow unboundedly across repeated switches.
        assert len(i18n._components) <= baseline_bindings + 4
    finally:
        i18n.activate(app, "en")
        win.close()
        app.processEvents()
        bridge.close()

    assert not win.timer.isActive()
    assert not win.chat.save_timer.isActive()
    assert not win.session_view.scenarios.timer.isActive()
    assert not win.requests._handlers
    assert not bridge.thread.is_alive()
    assert not bridge.tasks
    win.deleteLater()


def test_simulated_desktop_flow_with_chinese_docx_small_window_and_queue(
    app, data_dir, tmp_path, monkeypatch
):
    """Simulated UI acceptance test using Stub (no real CLI calls)."""
    monkeypatch.setattr("relay.ui.shell.controllers.models.unavailable", lambda _: "")
    monkeypatch.setattr("relay.ui.settings.quick_picker.unavailable", lambda _: "")

    project = tmp_path / "中文项目"
    docs = project / "资料"
    docs.mkdir(parents=True)
    docx_file = docs / NAME
    raw_docx = sample_word()
    docx_file.write_bytes(raw_docx)

    store = Store(data_dir / "runs.sqlite3")
    bridge = Stub()
    backends = {
        "codex": Backend(label="Codex", kind="codex"),
        "agy": Backend(label="AGY", kind="agy"),
    }
    win = MainWindow(store, bridge, backends)
    win.resize(960, 600)
    win.show()
    app.processEvents()

    try:
        # 1. Switch modes from sidebar buttons cleanly.
        win.sidebar.modes.button(0).click()
        assert win.active.free_mode
        win.sidebar.modes.button(1).click()
        assert not win.active.free_mode

        # 2. Open project folder and attach Chinese-path DOCX verbatim.
        win.workspace.open_project(project)
        win.workspace.drop_files([str(docx_file)])
        expected_rel = f"资料/{NAME}"
        assert win.models.selection().files == (expected_rel,)
        assert docx_file.read_bytes() == raw_docx

        # 3. Verify ModelMenu and DepthMenu flyouts stay inside small 960x600 window bounds.
        win.models.open_model_picker()
        menu = win.models.quick_menu
        assert menu is not None and menu.isVisible()
        geom = menu.geometry()
        assert geom.left() >= 0 and geom.top() >= 0
        assert geom.right() <= win.width() and geom.bottom() <= win.height()
        menu._apply("codex", "gpt-demo")

        win.models.open_depth_picker()
        depth_menu = win.models.quick_menu
        assert depth_menu is not None and depth_menu.isVisible()
        dgeom = depth_menu.geometry()
        assert dgeom.left() >= 0 and dgeom.top() >= 0
        assert dgeom.right() <= win.width() and dgeom.bottom() <= win.height()
        depth_menu.options["high"].click()
        assert win.models.selection().target == Target(
            provider="codex", model="gpt-demo", reasoning="high"
        )

        # 4. Send first message, create session via Stub, enqueue second, verify progress & withdraw.
        win.composer.set_text("先分析题目边界")
        win.composer.submit()
        create_req = bridge.count
        created = Run(
            job=Job(
                template="draft",
                project=str(project),
                controller=Target(provider="codex", model="gpt-demo", reasoning="high"),
            ),
            status="draft",
        )
        store.save(created)
        bridge.finished.emit(create_req, "session", created)
        first_req = bridge.count
        assert bridge.turns[0].selection.files == (expected_rel,)
        assert bridge.turns[0].selection.target.reasoning == "high"

        win.composer.set_text("第二条排队消息")
        win.composer.submit()
        assert len(win.active.draft().queue) == 1

        bridge.progress.emit(first_req, "waiting")
        assert "Waiting for the response" in win.composer.progress.label.text()

        # Withdraw queued second message restores it to input while first remains in flight.
        queued_turn = win.active.draft().queue[0]
        win.chat.withdraw(queued_turn)
        assert win.active.draft().queue == []
        assert win.composer.input.toPlainText() == "第二条排队消息"
        assert win.active.current == first_req

        bridge.finished.emit(first_req, "consult", created)
        assert not win.active.current
        assert win.composer.input.toPlainText() == "第二条排队消息"
    finally:
        win.close()
        win.deleteLater()
