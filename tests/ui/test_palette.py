"""全局命令面板。"""

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent

from relay.ui.shell.palette import Command, CommandPalette
from relay.ui.shell.palette_actions import palette_commands, quick_commands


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
    commands = palette_commands(window)
    assert len(commands) >= 10
    labels = [command.label for command in commands]
    assert "New chat" in labels
    assert "Inspiration inbox" in labels
    assert all(callable(command.callback) for command in commands)
    shortcuts = {action.shortcut().toString() for action in window.actions()}
    assert {
        "Ctrl+N",
        "Ctrl+/",
        "Ctrl+K",
        "Ctrl+F",
        "Ctrl+End",
        "Ctrl+L",
        "Ctrl+Shift+R",
        "Ctrl+Shift+T",
        "Ctrl+Shift+O",
        "Ctrl+Q",
        "F5",
        "Ctrl+B",
        "Ctrl+Shift+B",
        "Ctrl+1",
        "Ctrl+P",
        "Ctrl+2",
        "F1",
        "F6",
        "Ctrl+Shift+E",
        "Ctrl+E",
        "Ctrl+Shift+Z",
    }.issubset(shortcuts)


def test_shared_actions_keep_availability_and_retranslate_in_sync(window, app, tmp_path):
    from relay.i18n import activate as activate_language

    from .support import build_run

    # Empty state: run-scoped actions and corresponding palette entries are disabled.
    assert not window.results_action.isEnabled()
    assert not window.next_action.isEnabled()
    assert not window.export_action.isEnabled()
    assert not window.delivery_action.isEnabled()
    assert not window.undo_action.isEnabled()
    assert not window.restore_action.isEnabled()
    by_label = {cmd.label: cmd for cmd in palette_commands(window)}
    assert not by_label["Compare results"].enabled()
    assert not by_label["Next pending item"].enabled()

    # Completed run with steps, applied changes, and checkpoint enables shared actions.
    run = build_run(tmp_path)
    run.status = "completed"
    run.checkpoint = "1" * 40
    window.store.save(run)
    window.activate_session(run)
    assert window.results_action.isEnabled()
    assert window.next_action.isEnabled()
    assert window.export_action.isEnabled()
    assert window.delivery_action.isEnabled()
    assert window.undo_action.isEnabled()
    assert window.restore_action.isEnabled()
    by_label = {cmd.label: cmd for cmd in palette_commands(window)}
    assert by_label["Compare results"].enabled()
    assert by_label["Next pending item"].enabled()

    # Switching UI language updates both window QActions and newly built palette commands.
    try:
        assert activate_language(app, "zh") == "zh"
        zh_labels = [cmd.label for cmd in palette_commands(window)]
        assert window.export_action.text() != "Export full record…"
        assert "New chat" not in zh_labels
    finally:
        activate_language(app, "en")
    assert window.export_action.text() == "Export full record…"
    assert "New chat" in [cmd.label for cmd in palette_commands(window)]


def test_quick_commands_adapt_to_mode(window):
    workflow_names = [item[0] for item in quick_commands(window)]
    assert {"plan", "review", "template", "model"}.issubset(workflow_names)
    assert "assign" not in workflow_names

    window.team.switch_mode(True)
    free_names = [item[0] for item in quick_commands(window)]
    assert "assign" in free_names
    assert not ({"plan", "review", "template"} & set(free_names))
