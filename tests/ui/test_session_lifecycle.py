"""Session startup restore, polling consistency, deleted replies, and mode drafts."""

from .support import Stub


def test_startup_restore_keeps_run_and_draft_consistent_on_trashed_or_db_error(
    app, data_dir, tmp_path, monkeypatch
):
    from relay import config
    from relay.providers import Backend
    from relay.storage.runs import Store
    from relay.ui.window import MainWindow

    from .support import build_run

    monkeypatch.setattr("relay.ui.shell.controllers.models.unavailable", lambda _: "")
    store = Store(data_dir / "runs.sqlite3")
    run = build_run(tmp_path)
    run.status = "completed"
    store.save(run)
    config.save_state({"mode": "workflow", "run": run.id})
    config.save_drafts({run.id: {"text": "keep my unsent draft"}})

    # 1. Normal startup restores run, serial, and unsent draft cleanly.
    flashed = []
    monkeypatch.setattr(
        "relay.ui.shell.main_window.alert_status", lambda win, status: flashed.append(status)
    )
    win = MainWindow(store, Stub(), {"codex": Backend(label="Codex", kind="codex")})
    try:
        assert win.active.run is not None
        assert win.active.run_id == run.id
        assert win.active.serial == run.saved_serial
        assert win.composer.input.toPlainText() == "keep my unsent draft"
        assert flashed == []
    finally:
        win.close()

    # 2. DB read failure during startup must not leave run_id set with run=None or touch draft.
    orig_get = store.get
    monkeypatch.setattr(
        store,
        "get",
        lambda run_id: (_ for _ in ()).throw(RuntimeError("sqlite busy")),
    )
    win_err = MainWindow(store, Stub(), {"codex": Backend(label="Codex", kind="codex")})
    try:
        assert win_err.active.run is None
        assert win_err.active.run_id == ""
        assert win_err.composer.input.toPlainText() == ""
        win_err.composer.set_text("typed on welcome")
        assert win_err.active.outbox.draft(run.id).text == "keep my unsent draft"
    finally:
        win_err.close()
    monkeypatch.setattr(store, "get", orig_get)

    # 3. Trashed last run starts on empty session and clears stale run pointer.
    store.organize(run.id, deleted=1)
    win_trashed = MainWindow(store, Stub(), {"codex": Backend(label="Codex", kind="codex")})
    try:
        assert win_trashed.active.run is None
        assert win_trashed.active.run_id == ""
        assert config.load_state().get("run") == ""
    finally:
        win_trashed.close()


def test_poll_and_show_run_reject_stale_wrong_session_and_trashed_runs(window, tmp_path):
    from .support import build_run

    run1 = build_run(tmp_path)
    run1.status = "completed"
    run2 = build_run(tmp_path)
    run2.status = "completed"
    window.store.save(run1)
    window.store.save(run2)
    window.activate_session(run1)

    # 1. show_run with another session's snapshot must not corrupt active.run vs active.run_id.
    window.show_run(run2)
    assert window.active.run_id == run1.id
    assert window.active.run.id == run1.id

    # 2. show_run with an older saved_serial must not overwrite a newer snapshot.
    older = run1.model_copy(deep=True)
    older._serial = run1.saved_serial
    newer = run1.model_copy(deep=True)
    newer.error = "latest"
    window.store.save(newer)
    window.poll()
    assert window.active.serial == newer.saved_serial
    assert window.active.run.error == "latest"

    window.show_run(older)
    assert window.active.run.error == "latest"
    assert window.active.serial == newer.saved_serial

    # 3. poll() leaves a session that was moved to trash in the database.
    window.store.organize(run1.id, deleted=1)
    window.poll()
    assert window.active.run is None
    assert window.active.run_id == ""


def test_poll_does_not_redraw_session_list_when_unchanged_and_notifies_background_completion(
    window, tmp_path, monkeypatch
):
    from PySide6.QtWidgets import QMessageBox

    from .support import build_run

    monkeypatch.setattr(
        QMessageBox, "question", lambda *args, **kwargs: QMessageBox.StandardButton.Yes
    )

    run1 = build_run(tmp_path)
    run1.status = "running"
    run2 = build_run(tmp_path)
    run2.status = "running"
    window.store.save(run1)
    window.store.save(run2)
    window.activate_session(run1)

    redraws = []
    orig_fill = window.history._fill_sessions
    monkeypatch.setattr(
        window.history,
        "_fill_sessions",
        lambda rows: (redraws.append(len(rows)), orig_fill(rows)),
    )

    # Idle 650ms polls must not redraw the session list.
    for _ in range(15):
        window.poll()
    assert redraws == []

    # Active session updates serial while list_status stays running -> still no list redraw.
    streaming = run1.model_copy(deep=True)
    streaming.steps["build"].activity = "Editing module"
    window.store.save(streaming)
    window.poll()
    assert redraws == []

    # Background session completes -> list redraws once and records notice for run2.
    done2 = run2.model_copy(deep=True)
    done2.status = "completed"
    window.store.save(done2)
    for _ in range(4):
        window.poll()
    assert len(redraws) == 1
    assert run2.id in window.history.notices

    # Further idle polls do not redraw again.
    for _ in range(15):
        window.poll()
    assert len(redraws) == 1
    window.active.run.status = "completed"


def test_late_reply_for_deleted_session_does_not_revive_or_show_error_on_empty_view(
    window, tmp_path
):
    from relay.core.turn import Turn

    from .support import build_run

    run1 = build_run(tmp_path)
    run1.status = "draft"
    run2 = build_run(tmp_path)
    run2.status = "draft"
    window.store.save(run1)
    window.store.save(run2)
    window.activate_session(run1)

    turn = Turn(kind="consult", text="hello", selection=window.models.selection())
    req1 = window.bridge.consult(run1.id, "hello")
    window.chat.track(req1, "Sending", owner=run1.id, turn=turn)
    req2 = window.bridge.consult(run2.id, "hello")
    window.chat.track(req2, "Sending", owner=run2.id, turn=turn)

    # Hard-delete both sessions before late replies arrive.
    window.store.delete(run1.id)
    window.store.delete(run2.id)

    window.bridge.failed.emit(req2, "late error for deleted bg")
    assert run2.id not in window.history.notices

    window.bridge.failed.emit(req1, "late error for deleted active")
    assert window.active.run is None
    assert window.active.run_id == ""
    assert window.session_view.error_bar.isHidden()
    assert run1.id not in window.history.notices


def test_empty_session_mode_switch_and_history_pick_preserve_drafts_cleanly(
    window, tmp_path, monkeypatch
):
    from .support import build_run

    window.workspace.open_project(tmp_path)
    window.activate_session(None)
    assert not window.active.free_mode

    window.composer.set_text("workflow home draft")
    window.team.switch_mode(True)
    assert window.composer.input.toPlainText() == ""
    window.composer.set_text("free home draft")

    window.team.switch_mode(False)
    assert window.composer.input.toPlainText() == "workflow home draft"

    run = build_run(tmp_path)
    run.status = "completed"
    window.store.save(run)
    window.history.refresh_sessions()

    window.history.pick_session(run.id)
    assert window.active.run_id == run.id
    assert window.composer.input.toPlainText() == ""
    assert window.active.outbox.draft(f"new:{tmp_path.resolve()}").text == "workflow home draft"
    assert (
        window.active.outbox.draft(f"new:free:{tmp_path.resolve()}").text == "free home draft"
    )

    # Loading a session when store raises must be handled cleanly without unhandled exception.
    monkeypatch.setattr(
        window.store, "get", lambda run_id: (_ for _ in ()).throw(RuntimeError("io error"))
    )
    window.history.load_run("missing-id")
    assert window.active.run_id == run.id
