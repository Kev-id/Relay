"""主窗口：组合动作 mixin，负责构建、轮询、视图切换与帮助/关闭。"""

from pathlib import Path

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QAction, QKeySequence, QTextCursor
from PySide6.QtWidgets import (
    QApplication,
    QMainWindow,
    QMessageBox,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ... import bookmarks, config, prompts, version
from ...application.bridge import Bridge
from ...core.state import Run, Store
from ...providers import Backend, RelayError
from .. import theme
from ..files import FileEditor
from ..node import NodeDetailPage, NodePanel
from ..session.inspiration import open_inspiration
from ..settings import ModelPicker, ModelsDialog
from .history_actions import HistoryActions
from .model_actions import ModelActions
from .notifier import alert as alert_status
from .palette_actions import PaletteActions
from .run_actions import RunActions
from .session_actions import SessionActions
from .session_view import SessionView
from .sidebar import Sidebar
from .team_actions import TeamActions
from .workspace_actions import WorkspaceActions

DETAIL, SESSION = 0, 1


class MainWindow(
    SessionActions,
    TeamActions,
    RunActions,
    HistoryActions,
    WorkspaceActions,
    ModelActions,
    PaletteActions,
    QMainWindow,
):
    def __init__(
        self,
        store: Store,
        bridge: Bridge,
        backends: dict[str, Backend],
        project: str | None = None,
    ):
        super().__init__()
        self.store = store
        self.bridge = bridge
        self.backends = backends
        self.state = config.load_state()
        self.free_mode = self.state.get("mode", "free") == "free"
        self.project: Path | None = None
        self.run: Run | None = None
        self.run_id = ""
        self.serial = -1
        self.selected = ""
        self.return_to_panel = False
        self.ticks = 0
        self.sessions_key = None
        self.history_filter = "全部会话"
        self.group_mode = str(self.state.get("session_group", "project"))
        self.seen_status: dict[str, str] = {}
        self.requests: dict[int, object] = {}
        self.cancelled: set[int] = set()
        self.creating = 0
        self.dispatch_edits = {}
        self.confirming = set()
        self._init_outbox()
        self.quick_menu = None
        self.menu_request = 0
        self.notices = {}
        self.node_requests = set()
        QApplication.instance().setProperty(
            "reduceMotion", bool(self.state.get("reduce_motion"))
        )
        self.model_request = 0
        self.models_dialog: ModelsDialog | None = None
        self.picker_dialog: ModelPicker | None = None
        self.editors: dict[Path, FileEditor] = {}

        self.setWindowTitle("Relay")
        self.resize(1280, 820)
        self.setMinimumSize(960, 600)
        self._build()
        self._shortcuts()
        self._restore(project)
        self.composer.set_text(self._draft().text)
        self.composer.input.set_history(prompts.history()[::-1])
        self.composer.input.textChanged.connect(self.remember_text)
        self._sync_busy()
        self._clamp_screen()
        self.bridge.finished.connect(self._finished)
        self.bridge.failed.connect(self._failed)
        self.timer = QTimer(self)
        self.timer.setInterval(650)
        self.timer.timeout.connect(self.poll)
        self.timer.start()
        self.statusBar().setSizeGripEnabled(False)
        self.statusBar().messageChanged.connect(
            lambda text: self.statusBar().setVisible(bool(text))
        )
        self.statusBar().hide()

    # —— 构建 ——

    def _build(self):
        central = QWidget()
        outer = QVBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.sidebar = Sidebar()
        self.sessions = self.sidebar.sessions
        self.file_tree = self.sidebar.file_tree
        self._wire_sidebar()
        splitter.addWidget(self.sidebar)
        splitter.addWidget(self._center())
        self.panel = NodePanel()
        self.panel.action.connect(self.node_action)
        self.panel.open_change.connect(self.show_diff)
        self.panel.detail_requested.connect(self.open_detail)
        self.panel.edit_requested.connect(self.edit_plan)
        self.panel.retry_with_requested.connect(self.retry_with_model)
        self.panel.close_requested.connect(self.close_panel)
        splitter.addWidget(self.panel)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setStretchFactor(2, 0)
        splitter.setSizes([252, 900, 330])
        splitter.setChildrenCollapsible(False)
        splitter.setHandleWidth(1)
        self.splitter = splitter
        outer.addWidget(splitter, 1)
        self.setCentralWidget(central)
        self.panel.hide()
        self.clear_project()

    def _wire_sidebar(self):
        self.sidebar.modes.idClicked.connect(lambda index: self.switch_mode(index == 0))
        self.sidebar.task_menu.aboutToShow.connect(self._task_menu)
        self.sidebar.new_session.connect(self.new_session)
        self.sidebar.session_selected.connect(self._pick_session)
        self.sidebar.session_menu.connect(self._history_menu)
        self.sidebar.new_file.connect(self.new_file)
        self.sidebar.bind_workspace.connect(self.choose_workspace)
        self.sidebar.models_requested.connect(self.open_models)
        self.sidebar.settings_requested.connect(self.open_settings)
        self.sidebar.help_requested.connect(self.show_help)
        self.sidebar.search.textChanged.connect(self._filter_sessions)
        self.sidebar.filter_requested.connect(self._filter_menu)
        self.sidebar.panel_group.idClicked.connect(self._show_panel)
        self.sidebar.file_tree.open_file.connect(self.open_file)
        self.sidebar.file_tree.quote_file.connect(self.quote_file)

    def _wire_session(self):
        self.composer.assign.clicked.connect(self.delegate)
        self.session_view.guide.chosen.connect(self.try_example)
        self.composer.dismiss_brief.clicked.connect(self.dismiss_brief)
        self.composer.input.commands.connect(self.open_commands)
        self.composer.input.dropped.connect(self.drop_files)
        self.session_view.scenarios.chosen.connect(self.enter_scene)
        self.composer.depth_requested.connect(self.open_depth_picker)
        self.composer.queue.withdraw.connect(self.withdraw)
        self.composer.queue.resume.connect(self.resume_queue)
        self.composer.queue.pause.connect(self.pause_queue)
        self.composer.queue.manage.connect(self.edit_queue)
        self.composer.attachments.removed.connect(self.remove_attachment)
        self.thread.compare_requested.connect(self.compare_results)
        self.thread.delivery_requested.connect(self.export_delivery)
        self.thread.quote_requested.connect(self.quote_text)
        self.thread.bookmark_requested.connect(self.bookmark_text)
        self.session_view.send.connect(self.send_text)
        self.session_view.plan_requested.connect(self.request_plan)
        self.session_view.attach_requested.connect(self.pick_files)
        self.session_view.model_requested.connect(self.open_model_picker)
        self.session_view.cancel_requested.connect(self.cancel_current)
        self.session_view.start_requested.connect(self.begin_run)
        self.session_view.edit_requested.connect(self.edit_plan)
        self.session_view.node_requested.connect(self.select_node)
        self.session_view.output_requested.connect(self.open_detail)
        self.session_view.undo_requested.connect(self.undo_changes)
        self.session_view.retry_requested.connect(self.retry_run)
        self.session_view.template_requested.connect(self.template_menu)
        self.session_view.stop_requested.connect(self.stop_run)
        self.session_view.mode_changed.connect(self.show_board)
        self.session_view.more_menu_requested.connect(self._more_menu)
        self.session_view.workspace_menu_requested.connect(self._workspace_menu)

    def _show_panel(self, index: int):
        self.sidebar.show_panel(index)
        if index == 0:
            self.refresh_sessions()

    def _center(self):
        self.stack = QStackedWidget()
        self.detail = NodeDetailPage()
        self.detail.back_requested.connect(self.close_detail)
        self.detail.open_change.connect(self.show_diff)
        self.stack.addWidget(self.detail)
        self.session_view = SessionView()
        from ..session.team import TeamBoard

        self.team_board = TeamBoard(self)
        self.session_view.view_stack.addWidget(self.team_board)
        self.composer = self.session_view.composer
        self.thread = self.session_view.thread
        self.board = self.session_view.board
        self._wire_session()
        self.stack.addWidget(self.session_view)
        self.stack.setCurrentIndex(SESSION)
        self.stack.setMinimumWidth(350)
        return self.stack

    def _shortcuts(self):
        def action(text, slot, shortcut="", icon=""):
            item = QAction(text, self)
            if shortcut:
                item.setShortcut(QKeySequence(shortcut))
            if icon:
                item.setIcon(theme.icon(icon, theme.TEXT2, 16))
            item.triggered.connect(slot)
            self.addAction(item)
            return item

        action("新建会话", self.new_session, "Ctrl+N")
        action("快捷命令", self.open_commands, "Ctrl+/")
        action("命令面板", self.open_palette, "Ctrl+K")
        self.find_action = action("查找当前对话", self.find_messages, "Ctrl+F")
        action("回到最新消息", self.thread.jump_latest, "Ctrl+End")
        action("定位输入框", self._focus_input, "Ctrl+L")
        action("联合评审", self.open_review, "Ctrl+Shift+R")
        action("工作流模板", self.open_library, "Ctrl+Shift+T")
        self.results_action = action("结果对照与报告…", self.compare_results, "Ctrl+Shift+O")
        action("退出", self.close, "Ctrl+Q")
        action("刷新", self.reload_view, "F5")
        action("工作流", lambda: self.show_board(True), "Ctrl+B")
        action("对话", lambda: self.show_board(False), "Ctrl+Shift+B")
        action("会话列表", lambda: self._show_panel(0), "Ctrl+1")
        action("搜索会话", self.focus_search, "Ctrl+P")
        action("工作区文件", lambda: self._show_panel(1), "Ctrl+2")
        action("使用说明", self.show_help, "F1")
        self.next_action = action("下一项待处理", self.next_attention, "F6")
        self.delivery_action = action(
            "选择交付内容…", self.export_delivery, "Ctrl+Shift+E", "download"
        )
        self.export_action = action("导出完整记录…", self.export_run, "Ctrl+E", "download")
        self.undo_action = action("撤销运行", self.undo_changes, "Ctrl+Shift+Z", "undo-2")
        self.restore_action = action("还原检查点", self.restore_checkpoint, icon="clock-3")

    def find_messages(self):
        if self.run and not self.session_view.view_stack.isHidden():
            self._focus_input()
            self.session_view.finder.open()
        else:
            self.focus_search()

    def _focus_input(self):
        if self.stack.currentIndex() == DETAIL:
            self.close_detail()
        self.show_board(False)
        self.composer.focus()

    def reload_view(self):
        self.refresh_sessions()
        if self.project:
            self.file_tree.set_root(self.project)
        self.serial = -1
        self.poll()
        self.statusBar().showMessage("已刷新", 2000)

    # —— 工作区 ——

    def _restore(self, project: str | None):
        sizes = self.state.get("splitter")
        if isinstance(sizes, list) and len(sizes) == 3:
            self.splitter.setSizes(sizes)
        geometry = self.state.get("geometry")
        if isinstance(geometry, list) and len(geometry) == 4:
            self.resize(QSize(int(geometry[2]), int(geometry[3])))
        self.update_services()
        target = project or self.state.get("project")
        if target and Path(target).is_dir():
            try:
                self.open_project(Path(target), remember=False)
            except (RelayError, OSError):
                pass
        last = self.state.get("run") if not project else None
        if last and not self.store.trashed(str(last)):
            self.run_id = str(last)
            self.serial = -1
            self.poll()
        self.refresh_sessions()
        self.update_head()

    def _clamp_screen(self):
        screen = self.screen() or QApplication.primaryScreen()
        if not screen:
            return
        area = screen.availableGeometry()
        width = min(self.width(), area.width())
        height = min(self.height(), area.height())
        if width != self.width() or height != self.height():
            self.resize(width, height)
        frame = self.frameGeometry()
        if frame.right() > area.right() or frame.bottom() > area.bottom():
            self.move(area.x() + 4, area.y() + 4)

    def _remember(self, key, value):
        self.state[key] = value
        try:
            config.save_state(self.state)
        except OSError:
            pass

    # —— 刷新 ——

    def poll(self):
        if not self.run_id:
            self.ticks += 1
            if self.ticks % (3 if "running" in self.seen_status.values() else 8) == 0:
                self.refresh_sessions()
            return
        try:
            serial = self.store.serial(self.run_id)
            if serial == self.serial:
                self.ticks += 1
                if self.ticks % (3 if "running" in self.seen_status.values() else 12) == 0:
                    self.refresh_sessions()
                if self.run and self.run.status == "running":
                    if self.thread.isVisible() and self.thread.result:
                        self.thread.result.tick()
                    if self.board.isVisible():
                        self.board.set_run(self.run)
                return
            run = self.store.get(self.run_id)
        except Exception as exc:
            self.statusBar().showMessage(f"读取会话失败 · {exc}", 5000)
            return
        if run is None:
            self._activate(None)
            return
        self.serial = serial
        self.show_run(run)

    def show_run(self, run: Run):
        self.select_mode(run.team is not None)
        previous = self.run.list_status if self.run else None
        self.run = run
        if not run.job.project and self.project:
            self.clear_project()
        if run.job.project:
            try:
                path = Path(run.job.project)
                if not self.project or path.resolve() != self.project:
                    self.open_project(path, remember=False)
            except (RelayError, OSError) as exc:
                self.clear_project()
                self.statusBar().showMessage(f"项目不可用 · {exc}", 6000)
        self.thread.set_run(run)
        self.thread.set_busy(bool(self.current))
        self.board.set_run(run)
        if self.selected:
            if self.stack.currentIndex() == DETAIL:
                self.detail.set_run(run, self.selected)
            else:
                self.panel.set_run(run, self.selected)
        if previous != run.list_status:
            self.refresh_sessions()
            self._flash_status(run.list_status)
            if run.status in {"completed", "waiting", "failed", "cancelled"}:
                if self.project and run.job.project:
                    try:
                        if Path(run.job.project).resolve() == self.project:
                            self.file_tree.set_root(self.project)
                    except OSError:
                        pass
        self.update_head()

    def update_head(self):
        self.session_view.set_run(self.run, self.target_label(self.selection().target))
        self.update_services()
        self._sync_busy()
        self._refresh_actions()

    def _refresh_actions(self):
        run = self.run
        locked = bool(run and run.status in {"running", "waiting"})
        self.export_action.setEnabled(bool(run))
        self.delivery_action.setEnabled(
            bool(run and run.job.flow and run.steps and run.status != "running")
        )
        self.next_action.setEnabled(
            bool(
                run
                and run.job.flow
                and any(s.state in {"failed", "waiting"} for s in run.steps.values())
            )
        )
        self.results_action.setEnabled(bool(run and run.steps))
        self.undo_action.setEnabled(bool(run and run.applied) and not locked)
        self.restore_action.setEnabled(bool(run and run.checkpoint) and not locked)

    def close_panel(self):
        self.selected = ""
        self.panel.clear()
        self.panel.hide()
        if self.run:
            self.board.selected = ""
            self.board.set_run(self.run)

    def select_node(self, node_id: str):
        if not self.run or not node_id:
            return
        if self.run.draft:
            self.edit_plan(node_id)
            return
        self.selected = node_id
        if node_id in self.board.cards:
            self.board.select(node_id)
        self.panel.set_run(self.run, node_id)
        self.panel.show()
        sizes = self.splitter.sizes()
        if sizes[2] < 280:
            total = sum(sizes)
            sizes[2] = 330
            sizes[1] = max(520, total - sizes[0] - sizes[2])
            self.splitter.setSizes(sizes)

    def open_detail(self, node_id: str):
        if not self.run:
            return
        self.return_to_panel = not self.panel.isHidden()
        self.selected = node_id
        self.detail.set_run(self.run, node_id)
        self.panel.hide()
        sizes = self.splitter.sizes()
        if len(sizes) == 3 and sizes[2] > 0:
            sizes[1] += sizes[2]
            sizes[2] = 0
            self.splitter.setSizes(sizes)
        self.stack.setCurrentIndex(DETAIL)

    def close_detail(self):
        if self.run:
            self.detail.set_run(self.run, self.selected)
            self.stack.setCurrentIndex(SESSION)
            if self.selected and self.return_to_panel:
                self.panel.set_run(self.run, self.selected)
                self.panel.show()
                sizes = self.splitter.sizes()
                if len(sizes) == 3 and sizes[2] < 280:
                    sizes[1] = max(520, sizes[1] - 330)
                    sizes[2] = 330
                    self.splitter.setSizes(sizes)
        else:
            self.stack.setCurrentIndex(SESSION)

    def show_board(self, on: bool):
        if on and not (self.run and (self.run.job.flow or self.run.team)):
            return
        if self.stack.currentIndex() == DETAIL:
            self.close_detail()
        self.session_view.show_board(on)
        if on and self.run and self.run.team:
            self.team_board.refresh()
        elif on and self.run:
            self.board.set_run(self.run)
            self.board.select(self.selected)

    def quote_text(self, text: str):
        edit = self.composer.input
        self.composer.focus()
        quoted = "\n".join(f"> {line}" for line in text.splitlines())
        if edit.toPlainText().strip():
            quoted = "\n\n" + quoted
        edit.moveCursor(QTextCursor.MoveOperation.End)
        edit.insertPlainText(quoted)

    def quote_file(self, path: str):
        edit = self.composer.input
        self.composer.focus()
        reference = f"`{path}`"
        if edit.toPlainText().strip():
            reference = " " + reference
        edit.moveCursor(QTextCursor.MoveOperation.End)
        edit.insertPlainText(reference)
        edit.moveCursor(QTextCursor.MoveOperation.End)

    def bookmark_text(self, text: str, source: str):
        try:
            bookmarks.add(text, source, self.run.id if self.run else "")
        except OSError as exc:
            QMessageBox.warning(self, "收藏失败", str(exc))

    def _flash_status(self, status: str):
        alert_status(self, status)

    def open_inspiration(self):
        open_inspiration(self)

    def _more_menu(self):
        menu = self.session_view.more_menu
        menu.clear()
        menu.addAction(
            theme.icon("sparkles", theme.MUTED, 16), "灵感收集箱", self.open_inspiration
        )
        if not self.run:
            return
        menu.addSeparator()
        menu.addAction(self.find_action)
        if self.next_action.isEnabled():
            menu.addAction(self.next_action)
        if self.run.steps:
            menu.addAction(self.results_action)
        if self.run.draft or self.run.job.flow:
            menu.addAction("复制为新草稿", self.fork_session).setEnabled(not self.current)
        if self.run.draft and self.run.plans:
            history = menu.addMenu("恢复以前的方案")
            for i, plan in enumerate(reversed(self.run.plans), start=1):
                version = self.run.plan_version - i
                history.addAction(
                    f"v{version} · {plan.name}",
                    lambda _=False, flow=plan: self.attach_template(flow),
                )
            history.setEnabled(not self.current)
        if self.delivery_action.isEnabled():
            menu.addAction(self.delivery_action)
        menu.addAction(self.export_action)
        menu.addAction(self.undo_action)
        menu.addAction(self.restore_action)
        if self.project:
            menu.addAction(
                theme.icon("folder-open", theme.TEXT2, 16),
                "在资源管理器中显示",
                self.reveal_project,
            )
        menu.addSeparator()
        menu.addAction(
            theme.icon("trash", theme.MUTED, 16),
            "删除会话…",
            lambda: self._delete_session(self.run_id),
        )

    # —— 回调 ——

    def _finished(self, request: int, kind: str, payload):
        handler = self.requests.pop(request, None)
        if request in self.cancelled:
            self.cancelled.discard(request)
            return
        if handler:
            handler(True, payload)

    def _failed(self, request: int, message: str):
        handler = self.requests.pop(request, None)
        if request in self.cancelled:
            self.cancelled.discard(request)
            return
        if handler:
            handler(False, message)
        else:
            self.statusBar().showMessage(message, 7000)

    # —— 帮助与关闭 ——

    def show_help(self):
        QMessageBox.information(
            self,
            f"Relay {version()}",
            "选择 CLI Agent 和工作区。按 Enter 聊天，也可以直接生成方案。\n绑定工作区后，Agent 可自主查阅项目。附件标记优先阅读的路径。\n"
            "检查方案后点「开始运行」。进度与待确认事项会显示在对话中。\n"
            "点「工作流」查看分工与节点输出。\n"
            "自由协作可直接点名 CLI，或点「任务指派」，先让总控完善提示词。确认后才会执行。\n"
            "点「CLI 状态板」可暂停、改派或验收。只读分析无需 Git，分支开发只合入集成分支。\n"
            "回复时回车排队。点队列可暂停或撤回，重启后手动继续。\n"
            "模型、深度和附件只影响下一条。拖入项目文件可直接添加。\n"
            "模板里的「联合评审」支持多模型独立回答和交叉复核。\n"
            "悬停回复出现操作行：复制、引用、收藏与导出；右键选中段落可收集到灵感箱。\n"
            "长回复有目录和沉浸阅读，输入框为空时按 ↑ 调出历史，提示词库可保存常用提问。\n"
            "右键会话可重命名、置顶、归档、加标签或移入回收站。点搜索框右侧箭头筛选、分组。\n\n"
            "Ctrl+K 命令面板 · Ctrl+N 新会话 · Ctrl+L 输入 · Ctrl+B 工作流 · Ctrl+Shift+B 对话\n"
            "Ctrl+P 搜索会话 · Ctrl+1 会话列表 · Ctrl+2 项目文件\n"
            "Ctrl+/ 快捷命令 · Ctrl+F 查找消息 · Ctrl+End 回到最新\n"
            "Ctrl+Shift+R 联合评审 · Ctrl+Shift+O 结果对照 · F6 下一项待处理\n"
            "Ctrl+Shift+T 浏览、导入和编辑工作流模板\n"
            "Ctrl+Shift+E 选择交付内容 · Ctrl+E 导出完整记录\n\n"
            f"数据目录　{config.data_dir()}",
        )

    def closeEvent(self, event):
        if self.bridge_has_active_runs():
            choice = QMessageBox.question(
                self, "任务仍在运行", "关闭窗口会停止任务，确定关闭？"
            )
            if choice != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        for editor in list(self.editors.values()):
            if not editor.close():
                event.ignore()
                return
        self.timer.stop()
        self.save_drafts()
        self._remember("project", str(self.project) if self.project else "")
        self._remember("run", self.run_id)
        self._remember("splitter", self.splitter.sizes())
        self._remember("geometry", [self.x(), self.y(), self.width(), self.height()])
        self.bridge.close()
        super().closeEvent(event)

    def bridge_has_active_runs(self):
        return bool(
            (self.run and self.run.status == "running")
            or getattr(self.bridge, "has_running_tasks", False)
        )
