"""检查 Markdown 装饰不改变正文和定位，长代码走低开销路径。"""

import pytest
from PySide6.QtGui import QTextCursor

from relay.ui import theme
from relay.ui.widgets.markdown import Markdown
from relay.ui.widgets.syntax import LANGUAGES


@pytest.mark.parametrize("language", sorted(set(LANGUAGES.values())))
def test_multiline_highlight_preserves_characters_and_positions(app, language):
    view = Markdown()
    body = "print('🧭')\n变量 = 123"
    view.show_text(f"`开头`\n\n```{language}\n{body}\n```\n\n> 引用")
    assert body in view.toPlainText()
    assert len(view.code_ranges) == 1
    assert (
        view.document().find("开头").charFormat().foreground().color().name()
        == theme.ACCENT_DARK
    )
    if language == "python":
        number = view.document().find("123")
        assert number.charFormat().foreground().color().name() == theme.ORANGE
        number.movePosition(QTextCursor.MoveOperation.NextBlock)
        assert number.block().text() == "引用"
    view.show_text("下一段")
    assert not view.code_ranges
    assert view.toPlainText() == "下一段"


def test_large_code_skips_lexer_and_keeps_original_text(app, monkeypatch):
    def forbidden(_name):
        pytest.fail("过长的代码不应高亮")

    monkeypatch.setattr("relay.ui.widgets.syntax._lexer", forbidden)
    view = Markdown()
    body = "x" * 15_000
    view.show_text(f"```python\n{body}\n```")
    assert view.toPlainText() == body
    view.show_text("```unknown-plugin\n原始内容\n```")
    assert view.toPlainText() == "原始内容"
