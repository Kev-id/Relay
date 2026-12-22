"""文件树右键引用到输入框。"""

from PySide6.QtWidgets import QApplication

from relay.ui.files.tree import FileTree


def test_file_menu_quotes_relative_path(app, tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "main.py").write_text("print(1)", encoding="utf-8")
    tree = FileTree()
    tree.set_root(tmp_path)
    item = tree.tree.topLevelItem(0)
    assert item.text(0) == "src"
    tree._expand(item)
    menu = tree._file_menu(item.child(0))
    labels = [action.text() for action in menu.actions()]
    assert labels == ["Quote into the input", "Copy path"]
    seen = []
    tree.quote_file.connect(seen.append)
    menu.actions()[0].trigger()
    assert seen == ["src/main.py"]


def test_file_menu_copies_path(app, tmp_path):
    (tmp_path / "notes.md").write_text("# 笔记", encoding="utf-8")
    tree = FileTree()
    tree.set_root(tmp_path)
    menu = tree._file_menu(tree.tree.topLevelItem(0))
    menu.actions()[1].trigger()
    assert QApplication.clipboard().text() == "notes.md"


def test_quote_file_inserts_reference(window):
    window.composer.input.setPlainText("")
    window.quote_file("src/main.py")
    assert window.composer.input.toPlainText() == "`src/main.py`"
    window.quote_file("docs/readme.md")
    assert "`docs/readme.md`" in window.composer.input.toPlainText()
