"""Tests for Qt-free Git workspace and worktree change inspection."""

from pathlib import Path

import pytest

from relay.core.sessions.models import Job, Run
from relay.core.team import changes
from relay.core.team.git import git
from relay.core.team.models import Assignment, Team, Work
from relay.core.workspace import Change
from relay.providers import Target


def _init_repo(root: Path) -> str:
    root.mkdir(parents=True, exist_ok=True)
    git(root, "init", "-b", "main")
    (root / "app.py").write_text("x = 1\ny = 2\n", encoding="utf-8")
    git(root, "add", "app.py")
    git(root, "commit", "-m", "initial")
    return git(root, "rev-parse", "HEAD")


def _sample_run(project: str, *, base: str | None = None, commit: str | None = None) -> Run:
    work = Work(
        number=1,
        spec=Assignment(
            mode="write",
            title="Add feature",
            goal="Implement feature",
            paths=["feature.py"],
            acceptance="Tests pass",
        ),
        author=Target(provider="codex"),
        reviewer=Target(provider="claude"),
        base=base,
        phase="done" if commit else "working",
        attempt=1,
        commit=commit,
        stat="1 file changed, 2 insertions(+)",
        files=["notes.md"],
    )
    return Run(
        job=Job(template="draft", question="Work", project=project),
        status="draft",
        team=Team(base=base, head=commit or base, work=[work], revision=2),
        applied=[Change(path="out/report.txt", before=None, after=b"done\n")],
    )


def test_inspect_git_repo_working_tree_and_commits(tmp_path):
    repo = tmp_path / "repo"
    base = _init_repo(repo)

    # Create a branch commit to simulate an agent worktree commit.
    git(repo, "checkout", "-b", "relay/demo/task-1")
    (repo / "feature.py").write_text("def greet():\n    return 'hi'\n", encoding="utf-8")
    git(repo, "add", "feature.py")
    git(repo, "commit", "-m", "agent commit")
    agent_commit = git(repo, "rev-parse", "HEAD")

    git(repo, "checkout", "main")
    # Modify tracked file and add an untracked file.
    (repo / "app.py").write_text("x = 1\ny = 3\nz = 4\n", encoding="utf-8")
    (repo / "new_file.txt").write_text("hello\nworld\n", encoding="utf-8")

    run = _sample_run(str(repo), base=base, commit=agent_commit)
    snapshot = changes.inspect_changes(str(repo), run)

    assert snapshot.git_available is True
    assert snapshot.is_git_repo is True
    assert snapshot.branch == "main"
    assert snapshot.head == base[: len(snapshot.head)]

    by_path = {item.path: item for item in snapshot.working_files}
    assert set(by_path) == {"app.py", "new_file.txt"}
    assert by_path["app.py"].status == "M"
    assert by_path["app.py"].added == 2
    assert by_path["app.py"].removed == 1
    assert by_path["new_file.txt"].status == "?"
    assert by_path["new_file.txt"].added == 2

    assert len(snapshot.worktrees) == 1
    wt = snapshot.worktrees[0]
    assert wt.number == 1
    assert wt.title == "Add feature"
    assert wt.commit == agent_commit
    assert wt.base == base
    assert wt.files == ["feature.py"]

    # Working-tree tracked diff
    diff_app = changes.read_diff(str(repo), file_path="app.py")
    assert "-y = 2" in diff_app
    assert "+y = 3" in diff_app
    assert "+z = 4" in diff_app

    # Untracked file preview
    diff_new = changes.read_diff(str(repo), file_path="new_file.txt")
    assert "+++ b/new_file.txt" in diff_new
    assert "+hello" in diff_new
    assert "+world" in diff_new

    # Commit diff (full and file-scoped)
    commit_diff = changes.read_diff(str(repo), commit=agent_commit, base=base)
    assert "feature.py" in commit_diff
    assert "+def greet():" in commit_diff

    scoped_diff = changes.read_diff(
        str(repo), file_path="feature.py", commit=agent_commit, base=base
    )
    assert "+    return 'hi'" in scoped_diff


def test_read_diff_rejects_path_traversal_and_invalid_hashes(tmp_path):
    repo = tmp_path / "repo"
    _init_repo(repo)
    (tmp_path / "secret.txt").write_text("top-secret\n", encoding="utf-8")

    for bad in ("../secret.txt", "a/../../secret.txt", "/etc/passwd", r"C:\Windows\win.ini"):
        with pytest.raises(ValueError):
            changes.read_diff(str(repo), file_path=bad)

    with pytest.raises(ValueError):
        changes.read_diff(str(repo), commit="--exec=evil")

    with pytest.raises(ValueError):
        changes.read_diff(str(repo), commit="deadbeef", base="--all")


def test_read_diff_caps_large_untracked_file(tmp_path):
    repo = tmp_path / "repo"
    _init_repo(repo)
    (repo / "big.txt").write_text("a" * 80_000, encoding="utf-8")

    preview = changes.read_diff(str(repo), file_path="big.txt", max_bytes=1024)
    assert "truncated" in preview
    assert len(preview.encode("utf-8")) < 2048


def test_plain_folder_populates_direct_files_and_previews(tmp_path):
    folder = tmp_path / "plain"
    folder.mkdir()
    (folder / "out").mkdir()
    (folder / "out" / "report.txt").write_text("line 1\nline 2\n", encoding="utf-8")
    run = _sample_run(str(folder))

    snapshot = changes.inspect_changes(str(folder), run)
    assert snapshot.git_available is True
    assert snapshot.is_git_repo is False
    assert snapshot.working_files == []
    assert snapshot.direct_files == ["out/report.txt", "notes.md"]
    assert len(snapshot.worktrees) == 1

    preview = changes.read_diff(str(folder), file_path="out/report.txt")
    assert "+line 1" in preview
    assert "+line 2" in preview


def test_missing_git_handled_gracefully(tmp_path, monkeypatch):
    folder = tmp_path / "nogit"
    folder.mkdir()
    monkeypatch.setattr(changes, "find_git", lambda: None)

    run = _sample_run(str(folder))
    snapshot = changes.inspect_changes(str(folder), run)
    assert snapshot.git_available is False
    assert snapshot.is_git_repo is False
    assert snapshot.direct_files == ["out/report.txt", "notes.md"]
    assert changes.read_diff(str(folder)) == ""


def test_missing_project_handled_gracefully():
    snapshot = changes.inspect_changes(None, None)
    assert snapshot.project == ""
    assert snapshot.is_git_repo is False
    assert snapshot.working_files == []
    assert snapshot.worktrees == []
    assert snapshot.direct_files == []
