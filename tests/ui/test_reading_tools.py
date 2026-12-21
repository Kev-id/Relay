"""长文目录与沉浸式阅读。"""

from relay.ui.session.immersive import HeadingList, ImmersiveReader
from relay.ui.session.reading import Reply, ReplyTools
from relay.ui.widgets.markdown import Markdown

LONG = """# 总览

开头段落，先交代背景和目标。

## 第一节

一些内容。

### 细节

更细的内容。

## 第二节

结尾内容。
"""


def test_headings_extraction(app):
    view = Markdown()
    view.show_text(LONG)
    headings = view.headings()
    assert [level for level, _text, _pos in headings] == [1, 2, 3, 2]
    assert [text for _level, text, _pos in headings] == ["总览", "第一节", "细节", "第二节"]
    positions = [pos for _level, _text, pos in headings]
    assert positions == sorted(positions)
    assert positions[0] == 0  # 首个标题就是文档第一块
    assert all(pos > positions[0] for pos in positions[1:])


def test_plain_text_has_no_headings(app):
    view = Markdown()
    view.show_text("没有标题的普通文本")
    assert view.headings() == []


def test_go_to_moves_cursor_to_block(app):
    view = Markdown()
    view.show_text(LONG)
    target = view.headings()[2][2]
    view.go_to(target)
    assert view.textCursor().position() == target
    assert view.textCursor().block().text() == "细节"


def test_heading_list_emits_positions(app):
    view = Markdown()
    view.show_text(LONG)
    listing = HeadingList()
    seen = []
    listing.jumped.connect(seen.append)
    listing.load(view.headings())
    assert listing.count() == 4
    assert "    细节" in listing.item(2).text()
    listing.setCurrentRow(1)
    assert seen == [view.headings()[1][2]]
    listing.deleteLater()


def test_reply_tools_show_toc_only_for_long_documents(app):
    short = ReplyTools(Reply("只有一句话"), "只有一句话")
    assert short.toc.isHidden()
    assert short.reader_button.isHidden()
    long_tools = ReplyTools(Reply(LONG), LONG)
    assert not long_tools.toc.isHidden()
    assert not long_tools.reader_button.isHidden()


def test_immersive_reader_renders_text_and_navigates(app):
    dialog = ImmersiveReader(LONG)
    assert "总览" in dialog.view.toPlainText()
    assert dialog.toc is not None
    assert dialog.toc.count() == 4
    target = dialog.view.headings()[2][2]
    dialog.toc.setCurrentRow(2)
    assert dialog.view.textCursor().position() == target
    dialog.close()


def test_immersive_reader_without_headings_has_no_toc(app):
    dialog = ImmersiveReader("短文")
    assert dialog.toc is None
    dialog.close()


def test_immersive_reader_opens_shared_instance(app):
    tools = ReplyTools(Reply(LONG), LONG)
    tools._open_reader()
    first = tools.reader
    assert first is not None
    tools._open_reader()
    assert tools.reader is first
    tools.reader.close()
    tools.reader.deleteLater()
