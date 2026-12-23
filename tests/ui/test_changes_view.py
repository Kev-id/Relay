"""Tests for the 3rd top-level Changes / Worktree desktop view and controller."""

import time

from PySide6.QtGui import QColor

from relay.application.bridge import Bridge
from relay.core.blueprint import presets
from relay.core.sessions.models import Job, Run
from relay.core.team.changes import ChangedFile, WorkspaceChanges, WorktreeEntry
from relay.core.team.git import git
from relay.core.team.models import Assignment, Team, Work
from relay.core.workspace import Change
from relay.i18n import manager as i18n
from relay.providers import Backend, Target
from relay.storage.runs import Store
from relay.ui import theme
from relay.ui.shell.palette_actions import palette_commands
from relay.ui.window import MainWindow


def _team_run(project: str, *, revision: int = 3, commit: str = "a" * 40) -> Run:
    base = "b" * 40
    work = Work(
        number=1,
        spec=Assignment(
            mode="write",
            title="Build parser",
            goal="Implement parser",
            paths=["parser.py"],
            acceptance="Tests pass",
        ),
        author=Target(provider="codex"),
        reviewer=Target(provider="claude"),
        base=base,
        phase="paused",
        attempt=1,
        commit=commit,
        stat="1 file changed, 4 insertions(+)",
        files=["parser.py"],
    )
    return Run(
        job=Job(template="draft", question="Team task", project=project),
        status="draft",
        team=Team(base=base, head=base, work=[work], revision=revision),
        applied=[Change(path="app.py", before=b"x = 1\n", after=b"x = 2\n")],
    )


def _git_snapshot(project: str, commit: str = "a" * 40) -> WorkspaceChanges:
    return WorkspaceChanges(
        project=project,
        git_available=True,
        is_git_repo=True,
        branch="main",
        head="1234567",
        working_files=[
            ChangedFile(path="app.py", status="M", added=2, removed=1),
            ChangedFile(path="notes.md", status="?", added=3, removed=0),
        ],
        worktrees=[
            WorktreeEntry(
                number=1,
                title="Build parser",
                phase="paused",
                commit=commit,
                files=["parser.py"],
                stat="1 file changed, 4 insertions(+)",
                approved=False,
                base="b" * 40,
                mode="write",
                attempt=1,
                active=False,
                closed=False,
            )
        ],
    )


def test_switch_between_chat_board_and_changes_views(window, tmp_path):
    project = tmp_path / "proj"
    project.mkdir()
    run = Run(
        job=Job(
            template="pipeline",
            question="Workflow task",
            flow=presets("codex", "codex")[0],
            project=str(project),
        ),
        status="completed",
    )
    window.store.save(run)
    window.activate_session(run)

    # Start in Chat view.
    assert window.session_view.chat_mode.isChecked()
    assert window.session_view.view_stack.currentWidget() is window.thread
    assert not window.session_view.composer_holder.isHidden()

    # Switch to Board view.
    window.session_view.board_mode.click()
    assert window.session_view.board_mode.isChecked()
    assert window.session_view.view_stack.currentWidget() is window.board
    assert window.session_view.composer_holder.isHidden()

    # Switch to Changes (3rd view) via top toggle.
    window.session_view.changes_mode.click()
    assert window.session_view.changes_mode.isChecked()
    assert window.session_view.view_stack.currentWidget() is window.changes_view
    assert window.session_view.composer_holder.isHidden()
    assert window.bridge.calls[-1][0] == "inspect_changes"

    # Ctrl+3 shortcut and command palette entry exist.
    shortcuts = {action.shortcut().toString() for action in window.actions()}
    assert "Ctrl+3" in shortcuts
    palette_labels = [cmd.label for cmd in palette_commands(window)]
    assert "Changes / Worktrees" in palette_labels

    # Return to Chat view cancels pending changes requests.
    window.session_view.chat_mode.click()
    assert window.session_view.chat_mode.isChecked()
    assert window.session_view.view_stack.currentWidget() is window.thread
    assert not window.session_view.composer_holder.isHidden()


def test_git_file_list_diff_highlighting_and_worktree_actions(window, app, tmp_path):
    project = tmp_path / "repo"
    project.mkdir()
    run = _team_run(str(project), revision=5)
    window.store.save(run)
    window.activate_session(run)

    window.show_changes(True)
    inspect_req = window.bridge.count
    assert window.bridge.calls[-1] == ("inspect_changes", str(project.resolve()), run.id)

    snapshot = _git_snapshot(str(project.resolve()))
    window.bridge.finished.emit(inspect_req, "inspect_changes", snapshot)
    app.processEvents()

    view = window.changes_view
    assert view.body_stack.currentWidget() is view.git_page
    assert view.branch_pill.text() == "main · 1234567"
    assert view.working_list.count() == 2
    assert view.worktree_tree.topLevelItemCount() == 1
    assert view.worktree_tree.topLevelItem(0).childCount() == 1

    # Auto-selected first working file triggered file_diff.
    diff_req = window.bridge.count
    assert window.bridge.calls[-1] == (
        "file_diff",
        str(project.resolve()),
        "app.py",
        None,
        None,
    )

    sample_diff = (
        "diff --git a/app.py b/app.py\n"
        "--- a/app.py\n"
        "+++ b/app.py\n"
        "@@ -1,2 +1,2 @@\n"
        "-x = 1\n"
        "+x = 2\n"
    )
    window.bridge.finished.emit(diff_req, "file_diff", sample_diff)
    app.processEvents()
    assert "+x = 2" in view.diff_view.toPlainText()
    assert not view.revert_button.isHidden()

    # Verify DiffHighlighter applied theme colors to diff lines.
    doc = view.diff_view.document()
    colors = []
    block = doc.begin()
    while block.isValid():
        ranges = block.layout().formats()
        fg = ranges[0].format.foreground().color().name() if ranges else ""
        colors.append((block.text()[:2], fg))
        block = block.next()
    by_prefix = dict(colors)
    assert by_prefix["@@"] == QColor(theme.BLUE).name()
    assert by_prefix["-x"] == QColor(theme.RED).name()
    assert by_prefix["+x"] == QColor(theme.GREEN).name()

    # Select worktree item -> shows context action bar & requests commit diff.
    top_wt = view.worktree_tree.topLevelItem(0)
    view.worktree_tree.setCurrentItem(top_wt)
    app.processEvents()
    assert not view.action_bar.isHidden()
    assert not view.wt_review_button.isHidden()
    assert not view.wt_resume_button.isHidden()
    assert not view.wt_shelve_button.isHidden()
    assert window.bridge.calls[-1] == (
        "file_diff",
        str(project.resolve()),
        "",
        "a" * 40,
        "b" * 40,
    )

    # Triggering Re-review emits team_action via TeamController with current revision.
    view.wt_review_button.click()
    assert window.bridge.calls[-1] == ("team_action", run.id, 5, "review", (1,), None)


def test_stale_out_of_order_inspect_and_diff_replies_ignored(window, app, tmp_path):
    proj_a = tmp_path / "proj_a"
    proj_b = tmp_path / "proj_b"
    proj_a.mkdir()
    proj_b.mkdir()

    run_a = _team_run(str(proj_a), revision=1, commit="1" * 40)
    run_b = _team_run(str(proj_b), revision=2, commit="2" * 40)
    window.store.save(run_a)
    window.store.save(run_b)

    # Open Changes on session A, leave inspect_req_a in flight.
    window.activate_session(run_a)
    window.show_changes(True)
    inspect_req_a = window.bridge.count

    # Switch to session B and open Changes -> inspect_req_a is cancelled & superseded.
    window.activate_session(run_b)
    window.show_changes(True)
    inspect_req_b = window.bridge.count
    assert ("cancel", inspect_req_a) in window.bridge.calls

    # Late reply from session A arrives BEFORE session B finishes: must be ignored.
    snap_a = WorkspaceChanges(
        project=str(proj_a.resolve()),
        git_available=True,
        is_git_repo=True,
        branch="branch-a",
        head="aaaaaaa",
        working_files=[ChangedFile(path="stale_a.py", status="M")],
    )
    window.bridge.finished.emit(inspect_req_a, "inspect_changes", snap_a)
    app.processEvents()
    assert window.changes_view.working_list.count() == 0

    # Session B reply arrives: populates two files.
    snap_b = WorkspaceChanges(
        project=str(proj_b.resolve()),
        git_available=True,
        is_git_repo=True,
        branch="branch-b",
        head="bbbbbbb",
        working_files=[
            ChangedFile(path="first.py", status="M"),
            ChangedFile(path="second.py", status="M"),
        ],
    )
    window.bridge.finished.emit(inspect_req_b, "inspect_changes", snap_b)
    app.processEvents()
    assert window.changes_view.branch_pill.text() == "branch-b · bbbbbbb"
    diff_req_first = window.bridge.count

    # Rapidly select second file before first diff returns.
    window.changes_view.working_list.setCurrentRow(1)
    app.processEvents()
    diff_req_second = window.bridge.count
    assert ("cancel", diff_req_first) in window.bridge.calls

    # Out-of-order completion: second arrives, then late first arrives.
    window.bridge.finished.emit(diff_req_second, "file_diff", "+second file content\n")
    window.bridge.finished.emit(diff_req_first, "file_diff", "+STALE first content\n")
    app.processEvents()
    assert "+second file content" in window.changes_view.diff_view.toPlainText()
    assert "STALE" not in window.changes_view.diff_view.toPlainText()

    # Switching away from Changes view cancels in-flight diff and ignores late reply.
    window.changes_view.working_list.setCurrentRow(0)
    app.processEvents()
    diff_req_third = window.bridge.count
    window.show_changes(False)
    assert ("cancel", diff_req_third) in window.bridge.calls
    window.bridge.finished.emit(diff_req_third, "file_diff", "+AFTER HIDE\n")
    app.processEvents()
    assert "AFTER HIDE" not in window.changes_view.diff_view.toPlainText()


def test_plain_folder_guidance_and_direct_files_preview(window, app, tmp_path):
    plain = tmp_path / "plain_dir"
    plain.mkdir()
    run = Run(
        job=Job(template="draft", question="Plain work", project=str(plain)),
        status="draft",
        applied=[Change(path="summary.md", before=None, after=b"# Result\n")],
    )
    window.store.save(run)
    window.activate_session(run)
    window.show_changes(True)
    req = window.bridge.count

    snap = WorkspaceChanges(
        project=str(plain.resolve()),
        git_available=True,
        is_git_repo=False,
        direct_files=["summary.md"],
    )
    window.bridge.finished.emit(req, "inspect_changes", snap)
    app.processEvents()

    view = window.changes_view
    assert view.body_stack.currentWidget() is view.plain_page
    assert view.branch_pill.text() == "Plain folder"
    assert "not a Git repository" in view.guide_title.text()
    assert not view.direct_container.isHidden()
    assert view.direct_list.count() == 1

    diff_req = window.bridge.count
    window.bridge.finished.emit(diff_req, "file_diff", "+# Result\n")
    app.processEvents()
    assert "+# Result" in view.direct_preview.toPlainText()


def test_retranslate_changes_view_without_component_leaks(window, app, tmp_path):
    project = tmp_path / "repo"
    project.mkdir()
    run = _team_run(str(project), revision=2)
    window.store.save(run)
    window.activate_session(run)
    window.show_changes(True)
    req = window.bridge.count
    window.bridge.finished.emit(req, "inspect_changes", _git_snapshot(str(project.resolve())))
    app.processEvents()

    baseline_components = len(i18n._components)
    view = window.changes_view
    try:
        assert view.refresh_button.text() == "Refresh"
        assert "Working tree" in view.working_heading.text()
        assert window.session_view.changes_mode.text() == "Changes"

        assert i18n.activate(app, "zh") == "zh"
        app.processEvents()
        assert view.refresh_button.text() == "刷新"
        assert "工作区变更" in view.working_heading.text()
        assert window.session_view.changes_mode.text() == "变更"

        # Multiple refreshes and language toggles must not leak i18n._components.
        for _ in range(3):
            view.set_changes(_git_snapshot(str(project.resolve())), revision=2, has_team=True)
            i18n.activate(app, "en")
            i18n.activate(app, "zh")
            app.processEvents()

        assert i18n.activate(app, "en") == "en"
        app.processEvents()
        assert view.refresh_button.text() == "Refresh"
        assert len(i18n._components) <= baseline_components
    finally:
        i18n.activate(app, "en")


def test_real_bridge_inspect_and_diff_roundtrip(app, data_dir, tmp_path, monkeypatch):
    repo = tmp_path / "real_repo"
    repo.mkdir()
    git(repo, "init", "-b", "main")
    (repo / "hello.py").write_text("print('v1')\n", encoding="utf-8")
    git(repo, "add", "hello.py")
    git(repo, "commit", "-m", "init")
    (repo / "hello.py").write_text("print('v2')\n", encoding="utf-8")

    monkeypatch.setattr("relay.ui.shell.controllers.models.unavailable", lambda _: "")
    store = Store(data_dir / "runs.sqlite3")
    backends = {"codex": Backend(label="Codex", kind="codex")}
    bridge = Bridge(store, backends)
    win = MainWindow(store, bridge, backends, str(repo))
    try:
        win.show_changes(True)
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            app.processEvents()
            if "+print('v2')" in win.changes_view.diff_view.toPlainText():
                break
            time.sleep(0.02)
        assert win.changes_view.branch_pill.text().startswith("main · ")
        assert win.changes_view.working_list.count() == 1
        assert "-print('v1')" in win.changes_view.diff_view.toPlainText()
        assert "+print('v2')" in win.changes_view.diff_view.toPlainText()
    finally:
        win.close()
        win.deleteLater()
        bridge.close()
