"""真实 Office 文件经过附件、项目按需读取、并行节点和只读预览。"""

import asyncio
import io
import json
from zipfile import ZipFile

import pytest
from docx import Document
from docx.oxml import parse_xml
from openpyxl import Workbook

from relay.core.blueprint import Blueprint, Node
from relay.core.drafts import draft_prompt
from relay.core.runtime import Runtime
from relay.core.state import Job, Run, Store
from relay.core.workspace import Workspace
from relay.providers import Backend, RelayError, Target
from relay.ui.files.documents import extract

NAME = "2026年B题.docx"


def sample_word():
    document = Document()
    document.add_heading("B题 交通流量分析", 1)
    question = document.add_paragraph("目标函数 ")
    question._p.append(
        parse_xml(
            '<m:oMath xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math">'
            "<m:f><m:num><m:r><m:t>总里程</m:t></m:r></m:num>"
            "<m:den><m:r><m:t>总时间</m:t></m:r></m:den></m:f>"
            "</m:oMath>"
        )
    )
    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "城市"
    table.cell(0, 1).text = "流量"
    table.cell(1, 0).text = "甲城"
    table.cell(1, 1).text = "1337"
    document.add_paragraph("问题二 提出优化策略。")
    result = io.BytesIO()
    document.save(result)
    return result.getvalue()


def test_word_context_order_formula_table_and_no_overwrite(tmp_path):
    original = sample_word()
    (tmp_path / NAME).write_bytes(original)
    (tmp_path / ("~$" + NAME)).write_bytes(b"locked")
    assert Workspace(tmp_path).files() == [NAME]
    content = extract(NAME.upper(), original)
    assert content.index("交通流量") < content.index("甲城") < content.index("问题二")
    assert "| 甲城 | 1337 |" in content
    assert r"\frac{总里程}{总时间}" in content
    job = Job(template="draft", project=str(tmp_path), files=[NAME])
    body = draft_prompt(Run(job=job))
    assert NAME in body and "1337" not in body
    assert (tmp_path / NAME).read_bytes() == original


def test_three_roles_can_request_word_by_project_path(tmp_path):
    (tmp_path / NAME).write_bytes(sample_word())
    members = ["codex", "agy", "opencode"]
    records = {}

    class Team:
        backends = {key: Backend(kind=key, label=key) for key in members}

        def resolve(self, target):
            return self.backends[target.provider]

        async def ask(self, target, system, user, **kw):
            body = json.loads(user)
            assert "项目清单" not in body and "文件内容" not in body
            assert not kw["writable"] and kw["folder"] == tmp_path
            doc = Document(kw["folder"] / NAME)
            records[target.provider] = doc.tables[0].cell(1, 1).text + doc.paragraphs[-1].text
            return "完成阅读"

    async def check():
        graph = Blueprint(
            name="项目阅读",
            parallel=3,
            nodes=[
                Node(
                    id=key,
                    name=key,
                    instruction="分析目录中的题目",
                    target=Target(provider=key),
                )
                for key in members
            ],
        )
        rt = Runtime(Store(tmp_path / "test.db"), Team())
        run = rt.start(
            Job(template="pipeline", project=str(tmp_path), question="分析", flow=graph)
        )
        await rt.active[run.id]
        assert run.status == "completed", run.error
        assert set(records) == set(members)
        assert all("1337" in text and "问题二" in text for text in records.values())

    asyncio.run(check())


def test_xlsx_reads_cells_and_formula_but_not_hidden_sheets():
    book = Workbook()
    book.active.append(["编号", "成本"])
    book.active.append(["A01", "中文"])
    book.active.append(["A02", "=1+2"])
    other = book.create_sheet("hidden")
    other.sheet_state = "hidden"
    other.append(["private"])
    buffer = io.BytesIO()
    book.save(buffer)
    text = extract("附件.xlsx", buffer.getvalue())
    assert "A01\t中文" in text and "=1+2" in text and "private" not in text


def test_pptx_text_and_unsafe_or_incomplete_office_input():
    package = io.BytesIO()
    with ZipFile(package, "w") as zip:
        zip.writestr("ppt/slides/slide1.xml", "<doc><p><t>幻灯片内容</t></p></doc>")
        zip.writestr(
            "word/document.xml",
            '<!DOCTYPE r [<!ENTITY test "example">]><r><body>&test;</body></r>',
        )
    assert "幻灯片内容" in extract("slides.pptx", package.getvalue())
    with pytest.raises(RelayError):
        extract("problem.docx", package.getvalue())
    with pytest.raises(RelayError, match="encrypted or damaged"):
        extract("problem.docx", b"PK\x00")
    with pytest.raises(RelayError, match="docx"):
        extract("old.doc", b"unreadable")
