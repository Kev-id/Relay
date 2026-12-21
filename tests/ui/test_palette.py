"""全局命令面板。"""

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent

from relay.ui.shell.palette import Command, CommandPalette


def test_palette_filters_and_sorts(app):
    calls = []
    commands = [
        Command("模型设置", lambda: calls.append("model"), "模型", "cpu"),
        Command("设置", lambda: calls.append("settings"), "", "settings"),
        Command("灵感收集箱", lambda: calls.append("box"), "收藏 灵感", "sparkles"),
    ]
    palette = CommandPalette(commands)
    assert palette.list.count() == 3
    palette.input.setText("设置")
    assert palette.list.count() == 2
    assert palette.list.item(0).text() == "设置"  # 前缀匹配优先于包含匹配
    palette.input.setText("灵感")
    assert [palette.list.item(i).text() for i in range(palette.list.count())] == ["灵感收集箱"]
    palette.input.setText("不存在")
    assert palette.list.count() == 0
    palette.close()


def test_palette_skips_disabled_commands(app):
    commands = [
        Command("可用", lambda: None, enabled=lambda: True),
        Command("不可用", lambda: None, enabled=lambda: False),
    ]
    palette = CommandPalette(commands)
    assert [palette.list.item(i).text() for i in range(palette.list.count())] == ["可用"]
    palette.close()


def test_palette_enter_executes_selected(app):
    calls = []
    palette = CommandPalette([Command("动作", lambda: calls.append("run"))])
    palette._run()
    app.processEvents()
    assert calls == ["run"]


def test_palette_arrow_keys_move_selection(app):
    palette = CommandPalette(
        [
            Command("第一项", lambda: None),
            Command("第二项", lambda: None),
            Command("第三项", lambda: None),
        ]
    )
    down = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Down, Qt.KeyboardModifier.NoModifier)
    up = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Up, Qt.KeyboardModifier.NoModifier)
    assert palette.list.currentRow() == 0
    palette.eventFilter(palette.input, down)
    assert palette.list.currentRow() == 1
    palette.eventFilter(palette.input, up)
    assert palette.list.currentRow() == 0
    palette.eventFilter(palette.input, up)
    assert palette.list.currentRow() == 0  # 到顶后不越界
    palette.close()


def test_palette_click_executes(app):
    calls = []
    palette = CommandPalette([Command("动作", lambda: calls.append("run"))])
    palette._execute(palette.list.item(0))
    app.processEvents()
    assert calls == ["run"]


def test_window_registers_commands(window):
    commands = window.palette_commands()
    assert len(commands) >= 10
    labels = [command.label for command in commands]
    assert "新建会话" in labels
    assert "灵感收集箱" in labels
    assert all(callable(command.callback) for command in commands)
    shortcuts = {action.shortcut().toString() for action in window.actions()}
    assert "Ctrl+K" in shortcuts
    assert "Ctrl+L" in shortcuts
