from pathlib import Path

import pytest

from relay.core.blueprint import Blueprint, Node
from relay.core.delivery import undo
from relay.core.state import Job, Run, Step, Store
from relay.core.workspace import Change
from relay.providers import RelayError, Target


def make_run(root: Path, *changes: Change) -> Run:
    flow = Blueprint(
        name="test",
        nodes=[Node(id="a", name="节点", target=Target(provider="mock"), instruction="做点事")],
    )
    job = Job(template="pipeline", question="任务", flow=flow, project=str(root))
    run = Run(job=job)
    run.steps["a"] = Step(
        title="节点", source="mock", state="completed", text="完成", changes=list(changes)
    )
    return run


def test_undo_does_not_overwrite_external_edit_matching_intermediate_version(tmp_path):
    (tmp_path / "a.txt").write_bytes(b"middle")
    run = make_run(
        tmp_path,
        Change(path="a.txt", before=b"old", after=b"middle"),
        Change(path="a.txt", before=b"middle", after=b"new"),
    )
    run.applied = list(run.steps["a"].changes)
    result = undo(run)
    assert result.skipped == ["a.txt"]
    assert not result.done
    assert len(run.applied) == 2
    assert (tmp_path / "a.txt").read_bytes() == b"middle"


def test_undo_restores_written_changes(tmp_path):
    root = tmp_path / "项目"
    root.mkdir()
    (root / "a.txt").write_bytes(b"new")
    (root / "dir").mkdir()
    (root / "dir" / "b.txt").write_bytes(b"b")
    run = make_run(
        root,
        Change(path="a.txt", before=b"old", after=b"new"),
        Change(path="dir/b.txt", before=None, after=b"b"),
    )
    run.applied = list(run.steps["a"].changes)
    result = undo(run)
    assert len(result.done) == 2 and result.skipped == []
    assert (root / "a.txt").read_bytes() == b"old"
    assert not (root / "dir" / "b.txt").exists()
    assert run.applied == []


def test_undo_reverses_sequential_versions(tmp_path):
    root = tmp_path / "p"
    root.mkdir()
    (root / "a.txt").write_bytes(b"v3")
    run = make_run(root)
    run.applied = [
        Change(path="a.txt", before=b"v1", after=b"v2"),
        Change(path="a.txt", before=b"v2", after=b"v3"),
    ]
    undo(run)
    assert (root / "a.txt").read_bytes() == b"v1"
    assert run.applied == []


def test_undo_selected_paths_only(tmp_path):
    root = tmp_path / "p"
    root.mkdir()
    (root / "a.txt").write_bytes(b"A")
    (root / "b.txt").write_bytes(b"B")
    run = make_run(root)
    run.applied = [
        Change(path="a.txt", before=b"a", after=b"A"),
        Change(path="b.txt", before=b"b", after=b"B"),
    ]
    assert [c.path for c in undo(run, paths=["a.txt"]).done] == ["a.txt"]
    assert (root / "a.txt").read_bytes() == b"a"
    assert (root / "b.txt").read_bytes() == b"B"
    assert [c.path for c in run.applied] == ["b.txt"]
    undo(run)
    assert (root / "b.txt").read_bytes() == b"b"
    assert run.applied == []


def test_undo_skips_external_change(tmp_path):
    root = tmp_path / "p"
    root.mkdir()
    (root / "a.txt").write_bytes(b"new")
    (root / "b.txt").write_bytes(b"B")
    run = make_run(root)
    run.applied = [
        Change(path="a.txt", before=b"old", after=b"new"),
        Change(path="b.txt", before=b"b", after=b"B"),
    ]
    (root / "b.txt").write_bytes(b"outside")
    result = undo(run)
    assert (root / "a.txt").read_bytes() == b"old"
    assert (root / "b.txt").read_bytes() == b"outside"
    assert result.skipped == ["b.txt"]
    assert [c.path for c in run.applied] == ["b.txt"]


def test_undo_requires_project(tmp_path):
    flow = Blueprint(
        name="test",
        nodes=[Node(id="a", name="节点", target=Target(provider="mock"), instruction="做点事")],
    )
    run = Run(job=Job(template="pipeline", question="任务", flow=flow))
    run.applied = [Change(path="a.txt", before=None, after=b"x")]
    with pytest.raises(RelayError):
        undo(run)


def test_store_delete_removes_snapshot(tmp_path):
    store = Store(tmp_path / "db")
    run = make_run(tmp_path)
    store.save(run)
    assert store.get(run.id) is not None
    store.delete(run.id)
    assert store.get(run.id) is None
    assert store.serial(run.id) == 0
    assert store.history() == []
