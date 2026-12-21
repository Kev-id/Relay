"""输入历史与常用提示词库。"""

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent

from relay import config, prompts
from relay.ui.session.composer import ComposerBar, ComposerInput
from relay.ui.session.prompts import PromptLibrary


def up_event() -> QKeyEvent:
    return QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Up, Qt.KeyboardModifier.NoModifier)


def down_event() -> QKeyEvent:
    return QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Down, Qt.KeyboardModifier.NoModifier)


def test_history_dedupes_and_caps(data_dir):
    prompts.remember("第一条")
    prompts.remember("第二条")
    prompts.remember("第一条")
    assert prompts.history() == ["第一条", "第二条"]
    for i in range(prompts.HISTORY_MAX + 10):
        prompts.remember(f"提示 {i}")
    entries = prompts.history()
    assert len(entries) == prompts.HISTORY_MAX
    assert entries[0] == f"提示 {prompts.HISTORY_MAX + 9}"


def test_history_ignores_invalid_file(data_dir):
    (data_dir / "prompt_history.json").write_text("{broken", encoding="utf-8")
    assert prompts.history() == []
    assert config.load_prompt_history() == []


def test_prompt_library_add_remove(data_dir):
    entry = prompts.add_prompt("复盘模板", "总结本次运行的问题", "通用")
    assert entry["category"] == "通用"
    loaded = prompts.library()
    assert loaded[0]["text"] == "总结本次运行的问题"
    assert prompts.remove_prompt(entry["id"]) is True
    assert prompts.library() == []


def test_prompt_library_ignores_invalid_file(data_dir):
    (data_dir / "prompts.json").write_text("{broken", encoding="utf-8")
    assert prompts.library() == []
    assert config.load_prompts() == []


def test_composer_up_arrow_recalls_history(app):
    edit = ComposerInput()
    edit.set_history(["第一条", "第二条"])
    edit.keyPressEvent(up_event())
    assert edit.toPlainText() == "第二条"
    edit.keyPressEvent(up_event())
    assert edit.toPlainText() == "第一条"
    edit.keyPressEvent(up_event())  # 到顶后不再变化
    assert edit.toPlainText() == "第一条"
    edit.keyPressEvent(down_event())
    assert edit.toPlainText() == "第二条"
    edit.keyPressEvent(down_event())
    assert edit.toPlainText() == ""
    edit.keyPressEvent(down_event())  # 空输入时 ↓ 不产生内容
    assert edit.toPlainText() == ""
    edit.deleteLater()


def test_composer_down_without_recall_does_nothing(app):
    edit = ComposerInput()
    edit.set_history(["历史"])
    edit.keyPressEvent(down_event())
    assert edit.toPlainText() == ""
    edit.deleteLater()


def test_editing_after_recall_resets_state(app):
    edit = ComposerInput()
    edit.set_history(["历史文本"])
    edit.keyPressEvent(up_event())
    assert edit.toPlainText() == "历史文本"
    edit.setPlainText("历史文本改")  # 手动改动
    edit.keyPressEvent(down_event())
    assert edit.toPlainText() == "历史文本改"
    edit.deleteLater()


def test_prompt_library_lists_filters_and_inserts(app, data_dir):
    prompts.add_prompt("复盘模板", "总结本次运行的问题", "通用")
    prompts.add_prompt("建模提问", "如何验证模型假设", "数模")
    dialog = PromptLibrary()
    assert dialog.list.count() == 2
    dialog.search.setText("数模")
    assert dialog.list.count() == 1
    seen = []
    dialog.chosen.connect(seen.append)
    dialog._insert(dialog.list.item(0))
    assert seen == ["如何验证模型假设"]
    dialog.close()


def test_prompt_library_save_current(app, data_dir, monkeypatch):
    monkeypatch.setattr(
        "relay.ui.session.prompts.QInputDialog.getText",
        lambda *args, **kwargs: ("新提示词 · 写作", True),
    )
    dialog = PromptLibrary(current="帮我润色这段话")
    dialog._save_current()
    loaded = prompts.library()
    assert loaded[0]["title"] == "新提示词"
    assert loaded[0]["category"] == "写作"
    assert loaded[0]["text"] == "帮我润色这段话"
    dialog.close()


def test_prompt_library_delete(app, data_dir):
    entry = prompts.add_prompt("要删除的", "内容")
    dialog = PromptLibrary()
    dialog.list.item(0).setSelected(True)
    dialog._delete()
    assert prompts.library() == []
    assert prompts.remove_prompt(entry["id"]) is False
    dialog.close()


def test_composer_bar_inserts_prompt(app):
    bar = ComposerBar()
    bar.input.setPlainText("已有内容")
    bar._insert_prompt("新提示词")
    assert bar.input.toPlainText() == "已有内容 新提示词"
    bar.deleteLater()
