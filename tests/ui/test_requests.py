"""Bridge replies, confirmation dialogs, callback scopes, and write guards."""

import pytest

from relay.application.requests import Requests
from relay.core.sessions.models import Job, Run
from relay.providers import Target

from .support import Stub


def test_cancelled_and_duplicate_replies_do_not_reach_a_new_handler(app):
    bridge = Stub()
    calls = Requests(bridge)
    results = []
    errors = []
    calls.error.connect(errors.append)
    calls.watch(1, lambda ok, data: results.append(data))
    calls.cancel(1)
    calls.watch(2, lambda ok, data: results.append(data))
    bridge.failed.emit(1, "cancelled")
    bridge.finished.emit(2, "consult", "new")
    bridge.failed.emit(2, "late")
    calls.watch(3)
    bridge.failed.emit(3, "reload failed")
    assert results == ["new"]
    assert errors == ["reload failed"]


def test_request_handlers_cannot_be_overwritten_or_run_after_close(app):
    bridge = Stub()
    calls = Requests(bridge)
    results = []
    calls.watch(1, lambda ok, data: results.append(data))
    with pytest.raises(ValueError):
        calls.watch(1)
    calls.close()
    bridge.finished.emit(1, "consult", "closed")
    assert not results


def test_revert_confirmation_cannot_target_another_session(window, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    from .test_conversation import session

    session(window, tmp_path)

    def switch_before_confirming(*args):
        session(window, tmp_path)
        return QMessageBox.StandardButton.Yes

    monkeypatch.setattr(QMessageBox, "question", switch_before_confirming)
    window.workspace.revert_one("readme.md")
    assert not any(call[0] == "undo" for call in window.bridge.calls)


def test_undo_and_restore_confirmations_and_callbacks_keep_session_and_project_scope(
    window, tmp_path, monkeypatch
):
    from PySide6.QtWidgets import QMessageBox

    from relay.core.workspace import Change

    from .support import build_run

    p1 = tmp_path / "proj1"
    p2 = tmp_path / "proj2"
    p1.mkdir()
    p2.mkdir()
    (p1 / "a.py").write_text("x=2\n")
    (p2 / "b.py").write_text("y=1\n")

    run1 = build_run(p1)
    run1.status = "completed"
    run1.checkpoint = "1" * 40
    run1.applied = [Change(path="a.py", before=b"x=1\n", after=b"x=2\n")]
    run2 = build_run(p2)
    run2.status = "completed"
    run2.checkpoint = "2" * 40
    window.store.save(run1)
    window.store.save(run2)
    window.activate_session(run1)

    # 1. Run version changes while undo/restore confirmation is open -> no bridge call.
    def bump_during_confirm(*args, **kwargs):
        updated = run1.model_copy(deep=True)
        updated.error = "changed"
        window.store.save(updated)
        window.show_run(updated)
        return QMessageBox.StandardButton.Yes

    monkeypatch.setattr(QMessageBox, "question", bump_during_confirm)
    window.runs.undo_changes()
    window.runs.restore_checkpoint()
    assert not any(call[0] in {"undo", "restore"} for call in window.bridge.calls)

    # 2. Submit undo & restore on S1 (P1), then switch to S2 (P2) before callbacks arrive.
    window.activate_session(run1)
    monkeypatch.setattr(
        QMessageBox, "question", lambda *args, **kwargs: QMessageBox.StandardButton.Yes
    )
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args, **kwargs: warnings.append(args))
    roots = []
    orig_set_root = window.sidebar.file_tree.set_root
    monkeypatch.setattr(
        window.sidebar.file_tree,
        "set_root",
        lambda path: (roots.append(path), orig_set_root(path)),
    )

    window.runs.undo_changes()
    req_undo_ok = window.bridge.count
    window.runs.restore_checkpoint()
    req_restore_fail = window.bridge.count
    window.workspace.revert_one("a.py")
    req_revert_fail = window.bridge.count

    window.activate_session(run2)
    s2_serial = window.active.serial
    roots.clear()

    # S1 undo succeeds while viewing S2 (P2): do NOT reset S2 serial or refresh P2 file tree.
    window.bridge.finished.emit(req_undo_ok, "undo", {"done": ["a.py"], "skipped": []})
    assert window.active.run_id == run2.id
    assert window.active.serial == s2_serial
    assert roots == []

    # S1 restore & revert fail while viewing S2: do NOT pop modal on S2; notify S1 in history.
    window.bridge.failed.emit(req_restore_fail, "restore boom")
    window.bridge.failed.emit(req_revert_fail, "revert boom")
    assert warnings == []
    assert run1.id in window.history.notices

    # 3. S1 undo succeeds while viewing another session S3 in the SAME project P1 -> refresh P1 tree.
    run3 = build_run(p1)
    run3.status = "completed"
    window.store.save(run3)
    window.activate_session(run1)
    window.runs.undo_changes()
    req_same_proj = window.bridge.count
    window.activate_session(run3)
    s3_serial = window.active.serial
    roots.clear()
    window.bridge.finished.emit(req_same_proj, "undo", {"done": ["a.py"], "skipped": []})
    assert window.active.serial == s3_serial
    assert roots == [p1.resolve()]


def test_changed_and_export_callbacks_preserve_origin_session(window, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog, QMessageBox

    from .support import build_run

    run1 = build_run(tmp_path)
    run1.status = "running"
    run2 = build_run(tmp_path)
    run2.status = "completed"
    window.store.save(run1)
    window.store.save(run2)
    window.activate_session(run1)

    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args, **kwargs: warnings.append(args))
    saved_defaults = []
    monkeypatch.setattr(
        QFileDialog,
        "getSaveFileName",
        lambda parent, caption, default, flt: (saved_defaults.append(default), ("", ""))[1],
    )

    # Stop and export on S1, then switch to S2 before replies arrive.
    window.runs.stop_run()
    req_stop = window.bridge.count
    window.runs.export_run()
    req_export_ok = window.bridge.count
    window.runs.export_run()
    req_export_fail = window.bridge.count

    window.activate_session(run2)
    s2_serial = window.active.serial

    window.bridge.finished.emit(req_stop, "change", True)
    assert window.active.serial == s2_serial

    window.bridge.finished.emit(req_export_ok, "export", b"PK\x05\x06" + b"\0" * 18)
    assert len(saved_defaults) == 1
    assert run1.id[:8] in saved_defaults[0]
    assert run2.id[:8] not in saved_defaults[0]

    window.bridge.failed.emit(req_export_fail, "zip failed")
    assert warnings == []
    assert run1.id in window.history.notices


def test_edit_plan_guards_session_and_version_and_backend_checks_version(
    window, tmp_path, monkeypatch
):
    from relay.core.blueprint import presets
    from relay.errors import Fault
    from relay.providers import Providers, RelayError
    from relay.ui.node.editor import BlueprintDialog

    flow1 = presets("codex", "codex")[0]
    flow2 = presets("codex", "codex")[1]
    run1 = Run(
        job=Job(
            template="draft",
            question="Plan S1",
            flow=flow1,
            project=str(tmp_path),
            controller=Target(provider="codex"),
        ),
        status="draft",
    )
    run2 = Run(
        job=Job(
            template="draft",
            question="Plan S2",
            flow=flow1,
            project=str(tmp_path),
            controller=Target(provider="codex"),
        ),
        status="draft",
    )
    window.store.save(run1)
    window.store.save(run2)
    window.activate_session(run1)

    # 1. Switch session while BlueprintDialog is open -> must NOT overwrite S2.
    def switch_session(dlg):
        dlg.blueprint = flow2
        window.activate_session(run2)
        return BlueprintDialog.DialogCode.Accepted

    monkeypatch.setattr(BlueprintDialog, "exec", switch_session)
    window.session.edit_plan()
    assert not any(call[0] == "edit_plan" for call in window.bridge.calls)

    # 2. Plan version changes while BlueprintDialog is open -> must NOT submit stale edit.
    window.activate_session(run1)

    def bump_version(dlg):
        dlg.blueprint = flow2
        newer = run1.model_copy(deep=True)
        newer.plan_version = 2
        window.store.save(newer)
        window.show_run(newer)
        return BlueprintDialog.DialogCode.Accepted

    monkeypatch.setattr(BlueprintDialog, "exec", bump_version)
    window.session.edit_plan()
    assert not any(call[0] == "edit_plan" for call in window.bridge.calls)

    # 3. Backend Sessions.edit_plan rejects stale plan_version even if UI missed it.
    from relay.core.sessions.service import Sessions

    sessions = Sessions(window.store, Providers(window.models.backends))
    with pytest.raises(RelayError) as exc_info:
        sessions.edit_plan(run1.id, flow2, version=1)
    assert exc_info.value.fault is Fault.STALE_REPLY


def test_backend_undo_and_restore_enforce_version_project_and_path_bounds(
    app, data_dir, tmp_path
):
    import time

    from relay.application.bridge import Bridge
    from relay.core import delivery
    from relay.core.workspace import Change
    from relay.providers import Backend, RelayError
    from relay.storage.runs import Store

    from .support import build_run

    p1 = tmp_path / "proj1"
    p2 = tmp_path / "proj2"
    p1.mkdir()
    p2.mkdir()
    (p1 / "a.py").write_bytes(b"x=2\n")
    (tmp_path / "outside.txt").write_bytes(b"keep\n")

    run = build_run(p1)
    run.status = "completed"
    run.checkpoint = "1" * 40
    run.applied = [Change(path="a.py", before=b"x=1\n", after=b"x=2\n")]

    # 1. delivery.undo rejects path traversal and excluded paths up front.
    with pytest.raises(RelayError):
        delivery.undo(run, paths=["../outside.txt"])
    with pytest.raises(RelayError):
        delivery.undo(run, paths=[".git/config"])
    assert (p1 / "a.py").read_bytes() == b"x=2\n"
    assert (tmp_path / "outside.txt").read_bytes() == b"keep\n"

    # 2. Bridge.undo and Bridge.restore enforce serial, project, checkpoint, and trash state.
    store = Store(data_dir / "runs.sqlite3")
    store.save(run)
    initial_serial = run.saved_serial
    bridge = Bridge(store, {"codex": Backend(label="Codex", kind="codex")})
    outcomes = []
    bridge.finished.connect(lambda req, kind, payload: outcomes.append((req, True, payload)))
    bridge.failed.connect(lambda req, message: outcomes.append((req, False, message)))

    def wait_next(expected):
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            app.processEvents()
            if len(outcomes) >= expected:
                return outcomes[-1]
            time.sleep(0.01)
        raise AssertionError("Timed out waiting for bridge call")

    try:
        # Wrong project rejected without touching disk or bumping serial.
        req = bridge.undo(run.id, ["a.py"], serial=initial_serial, project=str(p2))
        assert wait_next(1)[:2] == (req, False)
        assert (p1 / "a.py").read_bytes() == b"x=2\n"
        assert store.serial(run.id) == initial_serial

        # Stale serial rejected after DB advances.
        newer = run.model_copy(deep=True)
        newer.error = "updated"
        store.save(newer)
        req = bridge.undo(run.id, ["a.py"], serial=initial_serial, project=str(p1))
        assert wait_next(2)[:2] == (req, False)
        assert (p1 / "a.py").read_bytes() == b"x=2\n"

        # Stale checkpoint rejected by restore.
        req = bridge.restore(
            run.id, serial=newer.saved_serial, project=str(p1), checkpoint="9" * 40
        )
        assert wait_next(3)[:2] == (req, False)

        # Trashed run rejected by undo.
        store.organize(run.id, deleted=1)
        req = bridge.undo(run.id, ["a.py"], serial=newer.saved_serial, project=str(p1))
        assert wait_next(4)[:2] == (req, False)
        assert (p1 / "a.py").read_bytes() == b"x=2\n"
    finally:
        bridge.close()
