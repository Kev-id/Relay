"""收藏、灵感收集箱与消息操作栏。"""

from PySide6.QtWidgets import QApplication, QLabel

from relay import bookmarks, config
from relay.ui.session.inspiration import InspirationBox
from relay.ui.session.reading import Reply, ReplyTools


def test_bookmarks_add_load_remove(data_dir):
    entry = bookmarks.add("一条灵感", "方案 A", "run-1")
    assert entry["source"] == "方案 A"
    assert entry["session"] == "run-1"
    loaded = bookmarks.load()
    assert len(loaded) == 1
    assert loaded[0]["text"] == "一条灵感"
    assert bookmarks.remove(entry["id"]) is True
    assert bookmarks.load() == []
    assert bookmarks.remove(entry["id"]) is False


def test_bookmarks_newest_first_and_capped(data_dir):
    for i in range(bookmarks.MAX_ENTRIES + 5):
        bookmarks.add(f"灵感 {i}")
    loaded = bookmarks.load()
    assert len(loaded) == bookmarks.MAX_ENTRIES
    assert loaded[0]["text"] == f"灵感 {bookmarks.MAX_ENTRIES + 4}"
    assert loaded[-1]["text"] == "灵感 5"


def test_bookmarks_ignore_invalid_file(data_dir):
    (data_dir / "bookmarks.json").write_text("{broken", encoding="utf-8")
    assert bookmarks.load() == []
    assert config.load_bookmarks() == []


def test_bookmarks_plain_and_markdown_export(data_dir):
    bookmarks.add("第一行\n第二行", "来源甲")
    entries = bookmarks.load()
    plain = bookmarks.to_plain(entries)
    assert plain == "[From 来源甲]\n第一行\n第二行"
    markdown = bookmarks.to_markdown(entries)
    assert markdown == "> 第一行\n> 第二行\n  — From 来源甲\n"


def test_reply_tools_hover_actions(app):
    tools = ReplyTools(Reply("正文"), "正文")
    assert tools.actions.isHidden()
    tools._hover_show()
    assert not tools.actions.isHidden()
    tools._hover_hide()
    assert not tools.actions.isHidden()  # 延迟隐藏，允许鼠标移入操作行
    tools._hover_show()
    tools._hover_show()
    assert not tools.actions.isHidden()


def test_quote_button_emits_source(app):
    tools = ReplyTools(Reply("一条回复"), "一条回复")
    seen = []
    tools.quote_requested.connect(seen.append)
    tools.quote.click()
    assert seen == ["一条回复"]


def test_quote_button_hidden_when_disabled(app):
    tools = ReplyTools(Reply("回复"), "回复", quote=False)
    assert tools.quote.isHidden()


def test_bookmark_button_emits_text_and_source(app):
    label = QLabel("交叉评审")
    tools = ReplyTools(Reply("回复"), "回复", title=label)
    seen = []
    tools.bookmark_requested.connect(lambda t, s: seen.append((t, s)))
    tools.bookmark.click()
    assert seen == [("回复", "交叉评审")]


def test_collect_selection_emits_bookmark(app):
    tools = ReplyTools(Reply("整条回复文本"), "整条回复文本")
    seen = []
    tools.bookmark_requested.connect(lambda t, s: seen.append((t, s)))
    tools.collect("选中的段落")
    assert seen == [("选中的段落", "Relay")]


def test_reply_context_menu_items(app):
    reply = Reply("完整文本")
    menu = reply.build_menu("")
    labels = [action.text() for action in menu.actions()]
    assert "Copy all" in labels
    assert "Save to inbox" not in labels  # 未绑定工具时不显示

    ReplyTools(reply, "完整文本")
    menu = reply.build_menu("选中的一句")
    labels = [action.text() for action in menu.actions()]
    assert "Copy selection" in labels
    assert "Save to inbox" in labels
    assert "Save this reply" in labels
    assert "Export as Markdown" in labels


def test_reply_menu_collect_copies_and_emits(app):
    reply = Reply("完整文本")
    tools = ReplyTools(reply, "完整文本")
    seen = []
    tools.bookmark_requested.connect(lambda t, s: seen.append((t, s)))
    action = next(a for a in reply.build_menu("选中的段落").actions() if "inbox" in a.text())
    action.trigger()
    assert seen == [("选中的段落", "Relay")]


def test_export_writes_markdown_file(app, tmp_path, monkeypatch):
    target = tmp_path / "out.md"
    monkeypatch.setattr(
        "relay.ui.session.reading.QFileDialog.getSaveFileName",
        lambda *args, **kwargs: (str(target), "Markdown 文档 (*.md)"),
    )
    tools = ReplyTools(Reply("内容"), "内容")
    tools.export()
    assert target.read_text(encoding="utf-8") == "内容"


def test_inspiration_box_lists_and_filters(app, data_dir):
    bookmarks.add("第一条灵感", "来源甲")
    bookmarks.add("第二条灵感", "来源乙")
    box = InspirationBox()
    assert box.list.count() == 2
    assert "第一条灵感" in box.list.item(1).text()
    box.search.setText("第一条")
    assert box.list.count() == 1
    box.search.setText("来源乙")
    assert box.list.count() == 1
    box.search.setText("不存在")
    assert box.list.count() == 0
    assert not box.empty.isHidden()
    assert not box.copy_all.isEnabled()
    box.close()


def test_inspiration_box_empty_state(app, data_dir):
    box = InspirationBox()
    assert box.list.count() == 0
    assert not box.empty.isHidden()
    box.close()


def test_inspiration_box_copy_all(app, data_dir):
    bookmarks.add("内容一", "来源甲")
    bookmarks.add("内容二", "来源乙")
    box = InspirationBox()
    box.copy_all.click()
    text = QApplication.clipboard().text()
    assert "内容一" in text and "内容二" in text
    box.close()


def test_inspiration_box_delete_and_export(app, data_dir, tmp_path, monkeypatch):
    bookmarks.add("要删除的内容")
    bookmarks.add("保留的内容")
    target = tmp_path / "导出.md"
    monkeypatch.setattr(
        "relay.ui.session.inspiration.QFileDialog.getSaveFileName",
        lambda *args, **kwargs: (str(target), "Markdown 文档 (*.md)"),
    )
    box = InspirationBox()
    box.list.setCurrentRow(1)  # 最新在前，第 1 行是「要删除的内容」
    box.delete_button.click()
    assert [e["text"] for e in bookmarks.load()] == ["保留的内容"]
    box.export_button.click()
    assert "保留的内容" in target.read_text(encoding="utf-8")
    box.close()
