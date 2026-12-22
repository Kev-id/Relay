"""Team board patch requests, snapshot isolation, and revision guards."""

from PySide6.QtWidgets import QDialog

from relay.core.sessions.models import ChatLine, Job, Run
from relay.core.team.models import Assignment, Team, Work
from relay.providers import Target


def _work(number: int, title: str, commit: str | None, *, phase: str = "done") -> Work:
    target = Target(provider="codex")
    return Work(
        number=number,
        spec=Assignment(
            mode="write",
            title=title,
            goal=f"Implement {title}",
            paths=[f"mod_{number}.py"],
            acceptance="Tests pass",
        ),
        author=target,
        reviewer=target,
        base="0" * 40,
        phase=phase,
        attempt=1,
        commit=commit,
    )


def _team_run(root, work: list[Work], *, revision: int = 1) -> Run:
    return Run(
        job=Job(
            template="draft",
            question="Team task",
            project=str(root),
            controller=Target(provider="codex"),
        ),
        status="draft",
        chat=[ChatLine(role="user", text="Team task")],
        team=Team(
            base="0" * 40,
            head=work[0].commit if work else None,
            work=work,
            revision=revision,
        ),
    )


def test_team_patch_switching_members_and_out_of_order_replies(window, tmp_path, monkeypatch):
    opened = []
    monkeypatch.setattr(QDialog, "exec", lambda dlg: opened.append(dlg.windowTitle()) or 0)
    commit_a = "a" * 40
    commit_b = "b" * 40
    run = _team_run(
        tmp_path,
        [_work(1, "Alpha", commit_a), _work(2, "Beta", commit_b)],
    )
    window.store.save(run)
    window.activate_session(run)
    window.show_board(True)
    board = window.team.team_board
    assert board.isVisible()

    # Request patch for member A, then switch to member B before A returns.
    board.list.setCurrentRow(0)
    board.diff.click()
    req_a = window.bridge.count
    assert not board.diff.isEnabled()

    board.list.setCurrentRow(1)
    assert board.diff.isEnabled()
    status_b = board.status.text()

    # Request patch for member B, then deliver A's stale failure/success first (out of order).
    board.diff.click()
    req_b = window.bridge.count
    assert req_b != req_a
    assert ("cancel", req_a) in window.bridge.calls
    assert not board.diff.isEnabled()

    window.bridge.failed.emit(req_a, "stale error for alpha")
    window.bridge.finished.emit(req_a, "team_patch", "+alpha\n")
    assert opened == []
    assert not board.diff.isEnabled()
    assert board.status.text() == status_b

    # Member B's reply arrives and opens B's diff.
    window.bridge.finished.emit(req_b, "team_patch", "+beta\n")
    assert board.diff.isEnabled()
    assert len(opened) == 1
    assert "#2" in opened[0] and commit_b[:8] in opened[0]


def test_team_patch_ignores_stale_commit_after_update(window, tmp_path, monkeypatch):
    opened = []
    monkeypatch.setattr(QDialog, "exec", lambda dlg: opened.append(dlg.windowTitle()) or 0)
    commit_1 = "1" * 40
    commit_2 = "2" * 40
    commit_3 = "3" * 40
    run = _team_run(tmp_path, [_work(1, "Alpha", commit_1)], revision=1)
    window.store.save(run)
    window.activate_session(run)
    window.show_board(True)
    board = window.team.team_board

    board.diff.click()
    req_1 = window.bridge.count
    assert not board.diff.isEnabled()

    # Member A's commit advances while req_1 is still in flight.
    updated = run.model_copy(deep=True)
    updated.team.work[0].commit = commit_2
    updated.team.head = commit_2
    updated.team.revision = 2
    window.store.save(updated)
    window.show_run(updated)
    assert board.diff.isEnabled()

    # Request diff for commit_2; stale commit_1 reply arrives first.
    board.diff.click()
    req_2 = window.bridge.count
    assert not board.diff.isEnabled()

    window.bridge.finished.emit(req_1, "team_patch", "+v1\n")
    assert opened == []
    assert not board.diff.isEnabled()

    window.bridge.finished.emit(req_2, "team_patch", "+v2\n")
    assert board.diff.isEnabled()
    assert len(opened) == 1
    assert commit_2[:8] in opened[0]

    # Even if active.run's commit changes before refresh_board runs, stale reply is ignored.
    board.diff.click()
    req_3 = window.bridge.count
    assert not board.diff.isEnabled()
    window.active.run.team.work[0].commit = commit_3
    window.bridge.finished.emit(req_3, "team_patch", "+v2_late\n")
    assert len(opened) == 1
    assert board.diff.isEnabled()


def test_team_patch_hide_board_and_switch_session_roundtrip(window, tmp_path, monkeypatch):
    opened = []
    monkeypatch.setattr(QDialog, "exec", lambda dlg: opened.append(dlg.windowTitle()) or 0)
    commit_1 = "a" * 40
    commit_2 = "b" * 40
    run1 = _team_run(tmp_path, [_work(1, "Alpha", commit_1)], revision=1)
    run2 = _team_run(tmp_path, [_work(1, "Other", commit_2)], revision=1)
    window.store.save(run1)
    window.store.save(run2)
    window.activate_session(run1)
    window.show_board(True)
    board = window.team.team_board

    # 1. Hide board while in flight; reply arrives while hidden; reopen board -> button usable.
    board.diff.click()
    req_hidden = window.bridge.count
    assert not board.diff.isEnabled()
    window.show_board(False)
    window.bridge.finished.emit(req_hidden, "team_patch", "+hidden\n")
    assert opened == []
    window.show_board(True)
    assert board.diff.isEnabled()

    # 2. Hide board and reopen before reply arrives -> old reply must not ambush user.
    board.diff.click()
    req_reopen = window.bridge.count
    window.show_board(False)
    window.show_board(True)
    assert board.diff.isEnabled()
    window.bridge.finished.emit(req_reopen, "team_patch", "+ambush\n")
    assert opened == []

    # 3. Switch to another session while in flight; reply arrives on S2; return to S1 -> usable.
    board.diff.click()
    req_away = window.bridge.count
    assert not board.diff.isEnabled()
    window.activate_session(run2)
    window.bridge.finished.emit(req_away, "team_patch", "+away\n")
    assert opened == []
    window.activate_session(run1)
    window.show_board(True)
    assert board.diff.isEnabled()

    # 4. Switch S1 -> S2 -> S1 before reply arrives, start a new request, old reply returns first.
    board.diff.click()
    req_old = window.bridge.count
    window.activate_session(run2)
    window.activate_session(run1)
    window.show_board(True)
    assert board.diff.isEnabled()
    board.diff.click()
    req_new = window.bridge.count
    assert not board.diff.isEnabled()
    window.bridge.finished.emit(req_old, "team_patch", "+old\n")
    assert opened == []
    assert not board.diff.isEnabled()
    window.bridge.finished.emit(req_new, "team_patch", "+new\n")
    assert board.diff.isEnabled()
    assert len(opened) == 1
    assert commit_1[:8] in opened[0]


def test_team_patch_failure_allows_retry_and_unrelated_poll_preserves_inflight(
    window, tmp_path, monkeypatch
):
    opened = []
    monkeypatch.setattr(QDialog, "exec", lambda dlg: opened.append(dlg.windowTitle()) or 0)
    commit_a = "a" * 40
    run = _team_run(
        tmp_path,
        [_work(1, "Alpha", commit_a), _work(2, "Beta", None, phase="working")],
        revision=1,
    )
    window.store.save(run)
    window.activate_session(run)
    window.show_board(True)
    board = window.team.team_board
    board.list.setCurrentRow(0)

    board.diff.click()
    req_1 = window.bridge.count
    assert not board.diff.isEnabled()

    # Unrelated poll update on member B must not cancel or reset member A's in-flight diff.
    polled = run.model_copy(deep=True)
    polled.team.work[1].activity = "Running tests"
    window.store.save(polled)
    window.show_run(polled)
    assert not board.diff.isEnabled()

    # Failure shows message and re-enables button for retry.
    window.bridge.failed.emit(req_1, "git diff failed")
    assert opened == []
    assert board.diff.isEnabled()
    assert board.status.text() == "git diff failed"

    # Retry succeeds.
    board.diff.click()
    req_2 = window.bridge.count
    assert req_2 != req_1
    assert not board.diff.isEnabled()
    window.bridge.finished.emit(req_2, "team_patch", "+fixed\n")
    assert board.diff.isEnabled()
    assert len(opened) == 1
    assert commit_a[:8] in opened[0]


def test_team_patch_checks_persisted_commit_before_ui_poll(window, tmp_path, monkeypatch):
    opened = []
    monkeypatch.setattr(QDialog, "exec", lambda dlg: opened.append(dlg.windowTitle()) or 0)
    commit_a1 = "a" * 40
    commit_a2 = "c" * 40
    commit_b1 = "b" * 40
    commit_b2 = "d" * 40
    run = _team_run(
        tmp_path,
        [_work(1, "Alpha", commit_a1), _work(2, "Beta", commit_b1)],
        revision=1,
    )
    window.store.save(run)
    window.activate_session(run)
    window.show_board(True)
    board = window.team.team_board
    board.list.setCurrentRow(0)

    # 1. Unrelated member B updates in SQLite before UI polls: member A's in-flight diff still opens.
    board.diff.click()
    req_1 = window.bridge.count
    assert not board.diff.isEnabled()
    other_updated = run.model_copy(deep=True)
    other_updated.team.work[1].commit = commit_b2
    other_updated.team.work[1].activity = "Finished rework"
    other_updated.team.revision = 2
    window.store.save(other_updated)
    # Intentionally do NOT call window.poll() before the reply arrives.
    window.bridge.finished.emit(req_1, "team_patch", "+alpha_v1\n")
    assert board.diff.isEnabled()
    assert len(opened) == 1
    assert "#1" in opened[0] and commit_a1[:8] in opened[0]

    # 2. Target member A updates in SQLite before UI polls: stale commit_a1 reply must NOT open.
    board.diff.click()
    req_2 = window.bridge.count
    assert not board.diff.isEnabled()
    target_updated = other_updated.model_copy(deep=True)
    target_updated.team.work[0].commit = commit_a2
    target_updated.team.head = commit_a2
    target_updated.team.revision = 3
    window.store.save(target_updated)
    # Intentionally do NOT call window.poll() before the reply arrives.
    window.bridge.finished.emit(req_2, "team_patch", "+stale_alpha_v1\n")
    assert len(opened) == 1
    assert board.diff.isEnabled()
    assert window.active.run.team.work[0].commit == commit_a2
    assert board.current_item().commit == commit_a2


def test_bridge_team_patch_uses_frozen_snapshot_and_rechecks_commit(
    app, data_dir, tmp_path, monkeypatch
):
    import threading
    import time

    from relay.application.bridge import Bridge
    from relay.core.team.git import Branches
    from relay.providers import Backend
    from relay.storage.runs import Store

    commit_a1 = "a" * 40
    commit_a2 = "c" * 40
    commit_b1 = "b" * 40
    commit_b2 = "d" * 40
    store = Store(data_dir / "runs.sqlite3")
    run = _team_run(
        tmp_path,
        [_work(1, "Alpha", commit_a1), _work(2, "Beta", commit_b1)],
        revision=1,
    )
    store.save(run)
    bridge = Bridge(store, {"codex": Backend(label="Codex", kind="codex")})
    bridge.runtime.teams.live[run.id] = run

    entered = threading.Event()
    release = threading.Event()
    seen = []
    outcomes = []
    bridge.finished.connect(lambda req, kind, payload: outcomes.append((req, True, payload)))
    bridge.failed.connect(lambda req, message: outcomes.append((req, False, message)))

    def fake_patch(self, item):
        seen.append((item is run.team.work[0], item.commit))
        entered.set()
        release.wait(timeout=5)
        seen.append(("after_wait", item.commit))
        return "+snapshot_diff\n"

    monkeypatch.setattr(Branches, "patch", fake_patch)

    def wait_outcome(expected_len):
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            app.processEvents()
            if len(outcomes) >= expected_len:
                return outcomes[-1]
            time.sleep(0.01)
        raise AssertionError("Timed out waiting for bridge.team_patch")

    try:
        # 1. Unrelated member B mutates while git diff runs: snapshot stays isolated & succeeds.
        req_1 = bridge.team_patch(run.id, 1, commit_a1)
        assert entered.wait(timeout=5)
        run.team.work[1].commit = commit_b2
        release.set()
        assert wait_outcome(1) == (req_1, True, "+snapshot_diff\n")
        assert seen == [(False, commit_a1), ("after_wait", commit_a1)]

        # 2. Target member A mutates while git diff runs: snapshot stays untouched, reply fails.
        seen.clear()
        entered.clear()
        release.clear()
        req_2 = bridge.team_patch(run.id, 1, commit_a1)
        assert entered.wait(timeout=5)
        run.team.work[0].commit = commit_a2
        release.set()
        req_id, ok, msg = wait_outcome(2)
        assert req_id == req_2 and not ok and msg
        assert seen == [(False, commit_a1), ("after_wait", commit_a1)]
    finally:
        bridge.close()


def test_team_control_guards_revision_and_notifies_origin_on_background_failure(
    window, tmp_path, monkeypatch
):
    from PySide6.QtWidgets import QMessageBox

    commit_a = "a" * 40
    work_item = _work(1, "Alpha", commit_a, phase="paused")
    run1 = _team_run(tmp_path, [work_item], revision=1)
    run2 = _team_run(tmp_path, [_work(1, "Other", "b" * 40, phase="paused")], revision=1)
    window.store.save(run1)
    window.store.save(run2)
    window.activate_session(run1)
    window.show_board(True)
    board = window.team.team_board

    # 1. Team revision updates while start confirmation dialog is open -> no team_action sent.
    def bump_revision(*args, **kwargs):
        updated = run1.model_copy(deep=True)
        updated.team.revision = 2
        window.store.save(updated)
        window.show_run(updated)
        return QMessageBox.StandardButton.Yes

    monkeypatch.setattr(QMessageBox, "question", bump_revision)
    board._act("start")
    assert not any(call[0] == "team_action" for call in window.bridge.calls)

    # 2. Stale revision passed directly to control_team is ignored.
    window.team.control_team(1, "start", [1], board)
    assert not any(call[0] == "team_action" for call in window.bridge.calls)

    # 3. Valid action submitted on S1, user switches to S2 before failure -> notify S1, no modal.
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args, **kwargs: warnings.append(args))
    window.team.control_team(2, "start", [1], board)
    req = window.bridge.count
    assert any(call[0] == "team_action" for call in window.bridge.calls)
    window.activate_session(run2)
    window.bridge.failed.emit(req, "worktree locked")
    assert warnings == []
    assert run1.id in window.history.notices
