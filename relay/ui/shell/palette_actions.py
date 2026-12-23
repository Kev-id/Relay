"""主窗口快捷键与命令面板共用的动作声明，保持可用性与文案刷新一致。"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from PySide6.QtCore import QT_TRANSLATE_NOOP, QCoreApplication
from PySide6.QtGui import QAction, QKeySequence

from .. import theme
from .palette import Command

if TYPE_CHECKING:
    from .main_window import MainWindow


@dataclass(frozen=True)
class ActionSpec:
    callback: Callable[[], None]
    action_text: str = ""
    shortcut: str = ""
    action_icon: str = ""
    attr: str = ""
    palette_text: str = ""
    keywords: str = ""
    palette_icon: str = "square"
    enabled: Callable[[], bool] | None = None


def action_specs(window: "MainWindow") -> list[ActionSpec]:
    def has_run() -> bool:
        return bool(window.active.run)

    def unlocked() -> bool:
        run = window.active.run
        return bool(run and run.status not in {"running", "waiting"})

    def can_deliver() -> bool:
        run = window.active.run
        return bool(run and run.job.flow and run.steps and run.status != "running")

    def has_attention() -> bool:
        run = window.active.run
        return bool(
            run
            and run.job.flow
            and any(step.state in {"failed", "waiting"} for step in run.steps.values())
        )

    def has_results() -> bool:
        run = window.active.run
        return bool(run and run.steps)

    return [
        ActionSpec(
            callback=window.session.new_session,
            action_text=QT_TRANSLATE_NOOP("MainWindow", "New chat"),
            shortcut="Ctrl+N",
            palette_text=QT_TRANSLATE_NOOP("PaletteActions", "New chat"),
            keywords="新建 会话 聊天 new session",
            palette_icon="plus",
        ),
        ActionSpec(
            callback=lambda: window.team.switch_mode(True),
            palette_text=QT_TRANSLATE_NOOP("PaletteActions", "Free Collaboration"),
            keywords="项目 team",
            palette_icon="message-circle",
        ),
        ActionSpec(
            callback=lambda: window.team.switch_mode(False),
            palette_text=QT_TRANSLATE_NOOP("PaletteActions", "Workflows"),
            keywords="流程 workflow",
            palette_icon="workflow",
        ),
        ActionSpec(
            callback=window.team.delegate,
            palette_text=QT_TRANSLATE_NOOP("PaletteActions", "Assign task"),
            keywords="团队 派工 cli assign",
            palette_icon="git-branch",
            enabled=lambda: window.active.free_mode,
        ),
        ActionSpec(
            callback=lambda: window.show_board(True),
            palette_text=QT_TRANSLATE_NOOP("PaletteActions", "Agent Activity"),
            keywords="团队 运行 cli",
            palette_icon="layout-dashboard",
            enabled=lambda: bool(window.active.run and window.active.run.team),
        ),
        ActionSpec(
            callback=window.history.focus_search,
            action_text=QT_TRANSLATE_NOOP("MainWindow", "Search sessions"),
            shortcut="Ctrl+P",
            palette_text=QT_TRANSLATE_NOOP("PaletteActions", "Open session…"),
            keywords="会话 搜索 切换 session search",
            palette_icon="search",
        ),
        ActionSpec(
            callback=window._focus_input,
            action_text=QT_TRANSLATE_NOOP("MainWindow", "Focus input"),
            shortcut="Ctrl+L",
            palette_text=QT_TRANSLATE_NOOP("PaletteActions", "Focus input"),
            keywords="输入 提问 打字 input",
            palette_icon="message-square",
        ),
        ActionSpec(
            callback=window.find_messages,
            action_text=QT_TRANSLATE_NOOP("MainWindow", "Find in conversation"),
            shortcut="Ctrl+F",
            attr="find_action",
            palette_text=QT_TRANSLATE_NOOP("PaletteActions", "Find in conversation"),
            keywords="查找 搜索 对话 find search",
            palette_icon="search",
        ),
        ActionSpec(
            callback=window.thread.jump_latest,
            action_text=QT_TRANSLATE_NOOP("MainWindow", "Jump to latest message"),
            shortcut="Ctrl+End",
            palette_text=QT_TRANSLATE_NOOP("PaletteActions", "Jump to latest message"),
            keywords="最新 底部 latest",
            palette_icon="chevron-down",
        ),
        ActionSpec(
            callback=window.open_inspiration,
            palette_text=QT_TRANSLATE_NOOP("PaletteActions", "Inspiration inbox"),
            keywords="收藏 灵感 书签 bookmarks",
            palette_icon="sparkles",
        ),
        ActionSpec(
            callback=lambda: window.show_board(True),
            palette_text=QT_TRANSLATE_NOOP("PaletteActions", "Workflow board"),
            keywords="看板 工作流 节点 board",
            palette_icon="workflow",
            enabled=lambda: bool(window.active.run and window.active.run.job.flow),
        ),
        ActionSpec(
            callback=lambda: window.show_board(False),
            action_text=QT_TRANSLATE_NOOP("MainWindow", "Chat"),
            shortcut="Ctrl+Shift+B",
            palette_text=QT_TRANSLATE_NOOP("PaletteActions", "Chat view"),
            keywords="对话 聊天 chat",
            palette_icon="message-circle",
        ),
        ActionSpec(
            callback=lambda: window.show_changes(True),
            action_text=QT_TRANSLATE_NOOP("MainWindow", "Changes"),
            shortcut="Ctrl+3",
            palette_text=QT_TRANSLATE_NOOP("PaletteActions", "Changes / Worktrees"),
            keywords="变更 差异 工作树 分支 changes diff worktree git",
            palette_icon="git-branch",
        ),
        ActionSpec(
            callback=window.runs.compare_results,
            action_text=QT_TRANSLATE_NOOP("MainWindow", "Compare results…"),
            shortcut="Ctrl+Shift+O",
            attr="results_action",
            palette_text=QT_TRANSLATE_NOOP("PaletteActions", "Compare results"),
            keywords="结果 对照 报告 对比 compare",
            palette_icon="copy",
            enabled=has_results,
        ),
        ActionSpec(
            callback=window.runs.next_attention,
            action_text=QT_TRANSLATE_NOOP("MainWindow", "Next pending item"),
            shortcut="F6",
            attr="next_action",
            palette_text=QT_TRANSLATE_NOOP("PaletteActions", "Next pending item"),
            keywords="待处理 下一项 关注 attention",
            palette_icon="skip-forward",
            enabled=has_attention,
        ),
        ActionSpec(
            callback=window.models.open_models,
            palette_text=QT_TRANSLATE_NOOP("PaletteActions", "Local Agents"),
            keywords="模型 服务 配置 models",
            palette_icon="cpu",
        ),
        ActionSpec(
            callback=window.models.open_settings,
            palette_text=QT_TRANSLATE_NOOP("PaletteActions", "Settings"),
            keywords="偏好 设置 settings",
            palette_icon="settings",
        ),
        ActionSpec(
            callback=window.show_help,
            action_text=QT_TRANSLATE_NOOP("MainWindow", "Help"),
            shortcut="F1",
            palette_text=QT_TRANSLATE_NOOP("PaletteActions", "Help"),
            keywords="帮助 说明 使用 help",
            palette_icon="help",
        ),
        ActionSpec(
            callback=window.close,
            action_text=QT_TRANSLATE_NOOP("MainWindow", "Quit"),
            shortcut="Ctrl+Q",
            palette_text=QT_TRANSLATE_NOOP("PaletteActions", "Quit Relay"),
            keywords="退出 关闭 quit exit",
            palette_icon="x",
        ),
        ActionSpec(
            callback=window.open_commands,
            action_text=QT_TRANSLATE_NOOP("MainWindow", "Quick commands"),
            shortcut="Ctrl+/",
        ),
        ActionSpec(
            callback=window.open_palette,
            action_text=QT_TRANSLATE_NOOP("MainWindow", "Command palette"),
            shortcut="Ctrl+K",
        ),
        ActionSpec(
            callback=window.templates.open_review,
            action_text=QT_TRANSLATE_NOOP("MainWindow", "Collaborative review"),
            shortcut="Ctrl+Shift+R",
        ),
        ActionSpec(
            callback=window.templates.open_library,
            action_text=QT_TRANSLATE_NOOP("MainWindow", "Template library"),
            shortcut="Ctrl+Shift+T",
        ),
        ActionSpec(
            callback=window.reload_view,
            action_text=QT_TRANSLATE_NOOP("MainWindow", "Refresh"),
            shortcut="F5",
        ),
        ActionSpec(
            callback=lambda: window.show_board(True),
            action_text=QT_TRANSLATE_NOOP("MainWindow", "Workflows"),
            shortcut="Ctrl+B",
        ),
        ActionSpec(
            callback=lambda: window._show_panel(0),
            action_text=QT_TRANSLATE_NOOP("MainWindow", "Session list"),
            shortcut="Ctrl+1",
        ),
        ActionSpec(
            callback=lambda: window._show_panel(1),
            action_text=QT_TRANSLATE_NOOP("MainWindow", "Workspace files"),
            shortcut="Ctrl+2",
        ),
        ActionSpec(
            callback=window.runs.export_delivery,
            action_text=QT_TRANSLATE_NOOP("MainWindow", "Select deliverables…"),
            shortcut="Ctrl+Shift+E",
            action_icon="download",
            attr="delivery_action",
            enabled=can_deliver,
        ),
        ActionSpec(
            callback=window.runs.export_run,
            action_text=QT_TRANSLATE_NOOP("MainWindow", "Export full record…"),
            shortcut="Ctrl+E",
            action_icon="download",
            attr="export_action",
            enabled=has_run,
        ),
        ActionSpec(
            callback=window.runs.undo_changes,
            action_text=QT_TRANSLATE_NOOP("MainWindow", "Undo run"),
            shortcut="Ctrl+Shift+Z",
            action_icon="undo-2",
            attr="undo_action",
            enabled=lambda: (
                bool(window.active.run and window.active.run.applied) and unlocked()
            ),
        ),
        ActionSpec(
            callback=window.runs.restore_checkpoint,
            action_text=QT_TRANSLATE_NOOP("MainWindow", "Restore checkpoint"),
            action_icon="clock-3",
            attr="restore_action",
            enabled=lambda: (
                bool(window.active.run and window.active.run.checkpoint) and unlocked()
            ),
        ),
    ]


def register_window_actions(
    window: "MainWindow",
) -> tuple[list[tuple[QAction, str]], list[tuple[QAction, Callable[[], bool]]]]:
    shortcut_actions: list[tuple[QAction, str]] = []
    guarded_actions: list[tuple[QAction, Callable[[], bool]]] = []
    for spec in action_specs(window):
        if not spec.action_text:
            continue
        item = QAction(QCoreApplication.translate("MainWindow", spec.action_text), window)
        if spec.shortcut:
            item.setShortcut(QKeySequence(spec.shortcut))
        if spec.action_icon:
            item.setIcon(theme.icon(spec.action_icon, theme.TEXT2, 16))
        item.triggered.connect(spec.callback)
        window.addAction(item)
        shortcut_actions.append((item, spec.action_text))
        if spec.attr:
            setattr(window, spec.attr, item)
        if spec.enabled is not None:
            guarded_actions.append((item, spec.enabled))
    return shortcut_actions, guarded_actions


def palette_commands(window: "MainWindow") -> list[Command]:
    return [
        Command(
            QCoreApplication.translate("PaletteActions", spec.palette_text),
            spec.callback,
            spec.keywords,
            spec.palette_icon,
            enabled=spec.enabled,
        )
        for spec in action_specs(window)
        if spec.palette_text
    ]


def quick_commands(window: "MainWindow") -> list[tuple[str, str, str, Callable[[], None]]]:
    actions: list[tuple[str, str, str, Callable[[], None]]] = []
    if not window.active.run or window.active.run.draft:
        actions.extend(
            [
                (
                    "plan",
                    QCoreApplication.translate("SessionActions", "Generate a plan"),
                    "workflow",
                    window.session.request_plan,
                ),
                (
                    "review",
                    QCoreApplication.translate("SessionActions", "Collaborative review"),
                    "list-checks",
                    window.templates.open_review,
                ),
                (
                    "model",
                    QCoreApplication.translate("SessionActions", "Switch model"),
                    "cpu",
                    window.models.open_model_picker,
                ),
                (
                    "file",
                    QCoreApplication.translate("SessionActions", "Add project files"),
                    "paperclip",
                    window.session.pick_files,
                ),
                (
                    "project",
                    QCoreApplication.translate("SessionActions", "Choose workspace"),
                    "folder",
                    window.workspace.choose_workspace,
                ),
                (
                    "template",
                    QCoreApplication.translate("SessionActions", "Search and manage templates"),
                    "layout-template",
                    window.templates.open_library,
                ),
            ]
        )
    if window.active.free_mode:
        actions = [a for a in actions if a[0] not in {"plan", "review", "template"}]
        actions.insert(
            0,
            (
                "assign",
                QCoreApplication.translate("SessionActions", "Assign task"),
                "message-square",
                window.team.delegate,
            ),
        )
        if window.active.run:
            actions.append(
                (
                    "status",
                    QCoreApplication.translate("SessionActions", "Agent Activity"),
                    "layout-dashboard",
                    lambda: window.show_board(True),
                )
            )
    if window.active.run:
        actions.append(
            (
                "search",
                QCoreApplication.translate("SessionActions", "Find in conversation"),
                "search",
                window.find_messages,
            )
        )
        if window.active.run.job.flow:
            actions.append(
                (
                    "board",
                    QCoreApplication.translate("SessionActions", "View workflow"),
                    "workflow",
                    lambda: window.show_board(True),
                )
            )
        if window.active.run.steps:
            actions.append(
                (
                    "results",
                    QCoreApplication.translate("SessionActions", "Compare results"),
                    "list-checks",
                    window.runs.compare_results,
                )
            )
    actions.extend(
        [
            (
                "changes",
                QCoreApplication.translate("SessionActions", "View changes and worktrees"),
                "git-branch",
                lambda: window.show_changes(True),
            ),
            (
                "new",
                QCoreApplication.translate("SessionActions", "New chat"),
                "plus",
                window.session.new_session,
            ),
            (
                "history",
                QCoreApplication.translate("SessionActions", "Search session history"),
                "message-square",
                window.history.focus_search,
            ),
            (
                "settings",
                QCoreApplication.translate("SessionActions", "Open settings"),
                "settings",
                window.models.open_settings,
            ),
        ]
    )
    return actions
