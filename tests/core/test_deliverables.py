"""交付包必须与所选条目一致，禁止夹带运行记录、已删除内容或任意路径。"""

from io import BytesIO
from zipfile import ZipFile

import pytest

from relay.core.deliverables import Deliverable, deliverables, pack_delivery
from relay.core.progress import Progress
from relay.core.review import review_flow
from relay.core.state import ChatLine, Job, Run, Step
from relay.core.workspace import Change
from relay.providers import RelayError, Target


def reviewed():
    person = Target(provider="offline")
    flow = review_flow([person, person], person, cross_check=False)
    run = Run(
        job=Job(template="pipeline", flow=flow, question="private input"), status="completed"
    )
    run.add_line(ChatLine(role="user", text="private chat"))
    run.steps = {
        n.id: Step(
            title=n.name,
            source="offline",
            text=n.id + " output",
            prompt="private prompt",
            context="private context",
            state="completed",
            finished=50 if n.id == "conclusion" else 100,
        )
        for n in flow.nodes
    }
    return run


def test_dependency_terminal_wins_over_last_timestamp():
    run = reviewed()
    p = Progress.of(run)
    assert p.final_outputs == ("conclusion",)
    assert p.focus(run) == "conclusion"
    entries = deliverables(run)
    assert len(entries) == 3
    selected = tuple(x for x in entries if x.recommended)
    assert [x.path for x in selected] == ["answers/03-conclusion.md"]
    with ZipFile(BytesIO(pack_delivery(selected))) as archive:
        assert archive.namelist() == ["answers/03-conclusion.md"]
        assert archive.read(archive.namelist()[0]) == b"conclusion output"


def test_writes_are_folded_without_reading_external_project(tmp_path):
    run = reviewed()
    run.job.project = str(tmp_path)
    (tmp_path / "out.txt").write_text("private later edits")
    run.applied = [
        Change(path="out.txt", before=b"old", after=b"first"),
        Change(path="out.txt", before=b"first", after=b"final"),
        Change(path="ignore.txt", before=b"start", after=b"other"),
        Change(path="ignore.txt", before=b"other", after=b"start"),
        Change(path="gone.txt", before=b"secret", after=None),
        Change(path=".env", before=None, after=b"hidden"),
        Change(path="chart.png", before=None, after=b"\x00\xff"),
        Change(path="new.md", before=None, after="文字".encode()),
    ]
    files = tuple(x for x in deliverables(run) if x.path.startswith("files/"))
    assert not any(x.recommended for x in files)
    assert [x.preview for x in files] == [None, "文字", "final"]
    with ZipFile(BytesIO(pack_delivery(files))) as archive:
        assert archive.namelist() == ["files/chart.png", "files/new.md", "files/out.txt"]
        assert archive.read("files/out.txt") == b"final"
        assert archive.read("files/chart.png") == b"\x00\xff"


def test_no_failed_node_published_or_hidden_history():
    run = reviewed()
    run.steps["conclusion"].state = "failed"
    run.steps["conclusion"].error = "secret error"
    run.previous["idea_1"] = [run.steps["conclusion"]]
    run.status = "failed"
    entries = deliverables(run)
    assert len(entries) == 2 and not any(x.recommended for x in entries)
    assert all(b"secret" not in item.data for item in entries)


@pytest.mark.parametrize(
    "name",
    [
        "files/../secret",
        "files/.env",
        "answers/COM1",
        "files/inner//secret",
        "D:/abc",
        "files/key.pem",
        "record.json",
        "files/a\\b",
    ],
)
def test_invalid_archive_entry_rejected(name):
    with pytest.raises(RelayError):
        pack_delivery((Deliverable("test", name, b"x"),))


def test_unique_paths_and_nonempty():
    item = Deliverable("demo", "files/output.txt", b"data")
    with pytest.raises(RelayError):
        pack_delivery((item, item))
    with pytest.raises(RelayError):
        pack_delivery(())
