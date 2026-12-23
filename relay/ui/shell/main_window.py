"""主窗口负责组合控制器、连接信号、展示当前快照和管理窗口生命周期。"""

from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QAction, QTextCursor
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
from ...application.outbox import Outbox
from ...application.requests import Requests
from ...core.sessions.models import Run
from ...providers import Backend, RelayError
from ...storage.runs import Store
from .. import theme
from ..changes import ChangesView
from ..node import NodeDetailPage, NodePanel
from ..session.commands import CommandMenu
from ..session.inspiration import open_inspiration
from .active import ActiveSession
from .controllers.changes import ChangesController
from .controllers.chat import ChatController
from .controllers.history import HistoryController
from .controllers.models import ModelController
from .controllers.runs import RunController
from .controllers.session import SessionController
from .controllers.team import TeamController
from .controllers.templates import TemplateController
from .controllers.workspace import WorkspaceController
from .notifier import alert as alert_status
from .palette import CommandPalette
from .palette_actions import palette_commands, quick_commands, register_window_actions
from .session_view import SessionView
from .sidebar import Sidebar

DETAIL, SESSION = 0, 1


class MainWindow(QMainWindow):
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
        self.active = ActiveSession(config.load_state(), Outbox.restore(config.load_drafts()))
        self.return_to_panel = False
        self.ticks = 0
        self.requests = Requests(bridge, self)
        self.requests.error.connect(lambda message: self.statusBar().showMessage(message, 7000))
        QApplication.instance().setProperty(
            "reduceMotion", bool(self.active.settings.get("reduce_motion"))
        )

        self.setWindowTitle("Relay")
        self.resize(1280, 820)
        self.setMinimumSize(960, 600)
        self._shortcut_actions: list[tuple[QAction, str]] = []
        self._guarded_actions: list[tuple[QAction, Callable[[], bool]]] = []
        self._build()
        self._controllers(backends)
        self._wire_sidebar()
        self._wire_session()
        self.workspace.clear_project()
        self._shortcuts()
        self._restore(project)
        self.composer.set_text(self.active.draft().text)
        self.composer.input.set_history(prompts.history()[::-1])
        self.composer.input.textChanged.connect(self.chat.remember_text)
        self.chat.sync_busy()
        self._clamp_screen()
        self.timer = QTimer(self)
        self.timer.setInterval(650)
        self.timer.timeout.connect(self.poll)
        self.timer.start()
        self.statusBar().setSizeGripEnabled(False)
        self.statusBar().messageChanged.connect(
            lambda text: self.statusBar().setVisible(bool(text))
        )
        self.statusBar().hide()
        self.retranslate()
        from ... import i18n

        i18n.bind(self)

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
        splitter.addWidget(self.sidebar)
        splitter.addWidget(self._center())
        self.panel = NodePanel()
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

    def _controllers(self, backends: dict[str, Backend]):
        self.models = ModelController(
            self, self.active, self.requests, self.session_view, backends
        )
        self.history = HistoryController(self, self.active, self.sidebar, self.store)
        self.chat = ChatController(
            self, self.active, self.requests, self.session_view, self.models, self.history
        )
        self.workspace = WorkspaceController(
            self,
            self.active,
            self.requests,
            self.sidebar,
            self.session_view,
            self.models,
            self.chat,
        )
        self.runs = RunController(
            self,
            self.active,
            self.requests,
            self.session_view,
            self.sidebar,
            self.chat,
            self.history,
        )
        self.team = TeamController(
            self,
            self.active,
            self.requests,
            self.store,
            self.session_view,
            self.sidebar,
            self.models,
            self.chat,
            self.history,
        )
        self.changes_view = ChangesView()
        self.session_view.attach_changes(self.changes_view)
        self.changes = ChangesController(
            self.active,
            self.requests,
            self.changes_view,
            self,
        )
        self.templates = TemplateController(
            self,
            self.active,
            self.session_view,
            self.models,
            self.chat,
            self.team,
        )
        self.session = SessionController(
            self,
            self.active,
            self.requests,
            self.session_view,
            self.models,
            self.history,
            self.chat,
            self.workspace,
            self.team,
        )

        for source in (self.history, self.team, self.session):
            source.activation_requested.connect(self.activate_session)
        for source in (self.history, self.runs, self.workspace, self.team, self.session):
            source.board_requested.connect(self.show_board)
        for source in (self.chat, self.team, self.runs):
            source.poll_requested.connect(self.poll)

        self.history.forget_requested.connect(self.panel.forget_session)
        self.history.save_requested.connect(self.chat.save_drafts)
        self.history.stop_requested.connect(self.runs.stop_history)
        self.history.export_requested.connect(self.runs.export_history)
        self.chat.create_requested.connect(self.session.create_session)
        self.chat.team_changed.connect(self.team.sync_team)
        self.team.head_changed.connect(self.update_head)
        self.runs.attention_requested.connect(self._focus_node)
        self.models.save_requested.connect(self.chat.schedule_save)
        self.models.retry_started.connect(self.chat.track)
        self.workspace.project_requested.connect(self.session.new_session_in)
        self.workspace.project_changed.connect(self.changes.reset)
        self.workspace.new_requested.connect(self.session.new_session)
        self.workspace.undo_finished.connect(
            lambda owner, project, ok, payload: self.runs.undone(
                ok, payload, owner=owner, project=project
            )
        )
        self.changes.open_project_requested.connect(self.workspace.choose_workspace)
        self.changes.open_board_requested.connect(lambda: self.show_board(True))
        self.changes.open_file_requested.connect(self.workspace.open_file)
        self.changes.revert_file_requested.connect(self.workspace.revert_one)
        self.changes.team_action_requested.connect(
            lambda rev, act, nums: self.team.control_team(rev, act, nums, None)
        )

    def _focus_node(self, key: str):
        if self.stack.currentWidget() is self.detail:
            self.close_detail()
        self.select_node(key)

    def open_palette(self):
        CommandPalette(palette_commands(self), self).exec()

    def open_commands(self):
        self.models.show_menu(CommandMenu(self.composer.input, quick_commands(self)))

    def _wire_sidebar(self):
        self.sidebar.modes.idClicked.connect(lambda index: self.team.switch_mode(index == 0))
        self.sidebar.task_menu.aboutToShow.connect(self.history.task_menu)
        self.sidebar.new_session.connect(self.session.new_session)
        self.sidebar.session_selected.connect(self.history.pick_session)
        self.sidebar.session_menu.connect(self.history.history_menu)
        self.sidebar.new_file.connect(self.workspace.new_file)
        self.sidebar.bind_workspace.connect(self.workspace.choose_workspace)
        self.sidebar.models_requested.connect(self.models.open_models)
        self.sidebar.settings_requested.connect(self.models.open_settings)
        self.sidebar.help_requested.connect(self.show_help)
        self.sidebar.search.textChanged.connect(self.history.filter_sessions)
        self.sidebar.filter_requested.connect(self.history.filter_menu)
        self.sidebar.panel_group.idClicked.connect(self._show_panel)
        self.sidebar.file_tree.open_file.connect(self.workspace.open_file)
        self.sidebar.file_tree.quote_file.connect(self.quote_file)

    def _wire_session(self):
        self.panel.action.connect(self.runs.node_action)
        self.panel.open_change.connect(self.workspace.show_diff)
        self.panel.detail_requested.connect(self.open_detail)
        self.panel.edit_requested.connect(self.session.edit_plan)
        self.panel.retry_with_requested.connect(self.models.retry_with_model)
        self.panel.close_requested.connect(self.close_panel)
        self.detail.open_change.connect(self.workspace.show_diff)
        self.composer.assign.clicked.connect(self.team.delegate)
        self.session_view.guide.chosen.connect(self.team.try_example)
        self.composer.dismiss_brief.clicked.connect(self.team.dismiss_brief)
        self.composer.input.commands.connect(self.open_commands)
        self.composer.input.dropped.connect(self.workspace.drop_files)
        self.session_view.scenarios.chosen.connect(self.templates.enter_scene)
        self.composer.depth_requested.connect(self.models.open_depth_picker)
        self.composer.queue.withdraw.connect(self.chat.withdraw)
        self.composer.queue.resume.connect(self.chat.resume_queue)
        self.composer.queue.pause.connect(self.chat.pause_queue)
        self.composer.queue.manage.connect(self.chat.edit_queue)
        self.composer.attachments.removed.connect(self.models.remove_attachment)
        self.thread.compare_requested.connect(self.runs.compare_results)
        self.thread.delivery_requested.connect(self.runs.export_delivery)
        self.thread.quote_requested.connect(self.quote_text)
        self.thread.bookmark_requested.connect(self.bookmark_text)
        self.session_view.send.connect(self.session.send_text)
        self.session_view.plan_requested.connect(self.session.request_plan)
        self.session_view.attach_requested.connect(self.session.pick_files)
        self.session_view.model_requested.connect(self.models.open_model_picker)
        self.session_view.cancel_requested.connect(self.runs.cancel_current)
        self.session_view.start_requested.connect(self.session.begin_run)
        self.session_view.edit_requested.connect(self.session.edit_plan)
        self.session_view.node_requested.connect(self.select_node)
        self.session_view.output_requested.connect(self.open_detail)
        self.session_view.undo_requested.connect(self.runs.undo_changes)
        self.session_view.retry_requested.connect(self.runs.retry_run)
        self.session_view.template_requested.connect(self.templates.template_menu)
        self.session_view.stop_requested.connect(self.runs.stop_run)
        self.session_view.view_changed.connect(self._switch_view)
        self.session_view.more_menu_requested.connect(self._more_menu)
        self.session_view.workspace_menu_requested.connect(self.workspace.workspace_menu)

    def _show_panel(self, index: int):
        self.sidebar.show_panel(index)
        if index == 0:
            self.history.refresh_sessions()

    def _center(self):
        self.stack = QStackedWidget()
        self.detail = NodeDetailPage()
        self.detail.back_requested.connect(self.close_detail)
        self.stack.addWidget(self.detail)
        self.session_view = SessionView()
        self.composer = self.session_view.composer
        self.thread = self.session_view.thread
        self.board = self.session_view.board
        self.stack.addWidget(self.session_view)
        self.stack.setCurrentIndex(SESSION)
        self.stack.setMinimumWidth(350)
        return self.stack

    def _shortcuts(self):
        self._shortcut_actions, self._guarded_actions = register_window_actions(self)

    def retranslate(self):
        for item, source in self._shortcut_actions:
            item.setText(self.tr(source))
        if not self.active.project:
            self.workspace.clear_project()
        self.history.retranslate()
        if self.active.run:
            self.update_head()
        elif self.active.current_pending:
            self.chat.sync_busy()

    def find_messages(self):
        if self.active.run and not self.session_view.view_stack.isHidden():
            self._focus_input()
            self.session_view.finder.open()
        else:
            self.history.focus_search()

    def _focus_input(self):
        if self.stack.currentIndex() == DETAIL:
            self.close_detail()
        self.show_board(False)
        self.composer.focus()

    def reload_view(self):
        self.history.refresh_sessions()
        if self.active.project:
            self.file_tree.set_root(self.active.project)
        self.active.serial = -1
        self.poll()
        if self.session_view.changes_mode.isChecked():
            self.changes.refresh()
        self.statusBar().showMessage(self.tr("Refreshed"), 2000)

    # —— 工作区 ——

    def _restore(self, project: str | None):
        sizes = self.active.settings.get("splitter")
        if isinstance(sizes, list) and len(sizes) == 3:
            self.splitter.setSizes(sizes)
        geometry = self.active.settings.get("geometry")
        if isinstance(geometry, list) and len(geometry) == 4:
            self.resize(QSize(int(geometry[2]), int(geometry[3])))
        self.models.update_services()
        target = project or self.active.settings.get("project")
        if target and Path(target).is_dir():
            try:
                self.workspace.open_project(Path(target), remember=False)
            except (RelayError, OSError):
                pass
        last = self.active.settings.get("run") if not project else None
        if last:
            try:
                trashed = self.store.trashed(str(last))
                record = None if trashed else self.store.get(str(last))
            except Exception as exc:
                self.statusBar().showMessage(
                    self.tr("Failed to read the session · {}").format(exc), 5000
                )
            else:
                if record is not None:
                    self.active.select(record)
                    self.show_run(record)
                else:
                    self.active.remember("run", "")
        self.history.refresh_sessions()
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

    def activate_session(self, run: Run | None):
        self.team.keep_edits()
        self.models.close_menu()
        self.changes.reset()
        if run:
            self.team.select_mode(run.team is not None)
        self.active.select(run)
        self.board.selected = ""
        self.board.clear()
        self.panel.clear()
        self.panel.hide()
        self.detail.clear()
        self.session_view.finder.dismiss()
        self.thread.set_run(None)
        self.active.remember("run", self.active.run_id)
        if run:
            self.workspace.clear_project()
        self.stack.setCurrentWidget(self.session_view)
        self.show_board(False)
        self.composer.set_text(self.active.draft().text)
        self.history.mark_read(self.active.run_id)
        if run:
            self.show_run(run)
        else:
            self.update_head()
        self.chat.sync_busy()
        self.history.refresh_sessions(force=True)
        self.composer.focus()

    # —— 刷新 ——

    def poll(self):
        if not self.active.run_id:
            self.ticks += 1
            if self.ticks % (3 if self.history.has_running_sessions() else 8) == 0:
                self.history.refresh_sessions()
            return
        try:
            if self.store.trashed(self.active.run_id):
                self.activate_session(None)
                return
            serial = self.store.serial(self.active.run_id)
            if serial == self.active.serial and self.active.run is not None:
                self.ticks += 1
                if self.ticks % (3 if self.history.has_running_sessions() else 12) == 0:
                    self.history.refresh_sessions()
                if self.active.run.status == "running":
                    if self.thread.isVisible() and self.thread.result:
                        self.thread.result.tick()
                    if self.board.isVisible():
                        self.board.set_run(self.active.run)
                return
            run = self.store.get(self.active.run_id)
            trashed = run is not None and self.store.trashed(run.id)
        except Exception as exc:
            self.statusBar().showMessage(
                self.tr("Failed to read the session · {}").format(exc), 5000
            )
            return
        if run is None or trashed:
            self.activate_session(None)
            return
        self.show_run(run)

    def show_run(self, run: Run):
        if self.active.run_id and run.id != self.active.run_id:
            return
        if (
            self.active.run is not None
            and self.active.run.id == run.id
            and self.active.serial >= 0
            and run.saved_serial >= 0
            and run.saved_serial < self.active.serial
        ):
            return
        if not self.active.run_id:
            self.active.select(run)
        elif run.saved_serial >= 0:
            self.active.serial = run.saved_serial
        self.team.select_mode(run.team is not None)
        previous = self.active.run.list_status if self.active.run else None
        self.active.run = run
        if not run.job.project and self.active.project:
            self.workspace.clear_project()
        if run.job.project:
            try:
                path = Path(run.job.project)
                if not self.active.project or path.resolve() != self.active.project:
                    self.workspace.open_project(path, remember=False)
            except (RelayError, OSError) as exc:
                self.workspace.clear_project()
                self.statusBar().showMessage(
                    self.tr("Project unavailable · {}").format(exc), 6000
                )
        self.thread.set_run(run)
        self.thread.set_busy(bool(self.active.current))
        self.board.set_run(run)
        if self.active.selected:
            if self.stack.currentIndex() == DETAIL:
                self.detail.set_run(run, self.active.selected)
            else:
                self.panel.set_run(run, self.active.selected)
        if previous != run.list_status:
            self.history.refresh_sessions()
            self._flash_status(run.list_status)
            if run.status in {"completed", "waiting", "failed", "cancelled"}:
                if self.active.project and run.job.project:
                    try:
                        if Path(run.job.project).resolve() == self.active.project:
                            self.file_tree.set_root(self.active.project)
                    except OSError:
                        pass
        self.update_head()
        if self.session_view.changes_mode.isChecked():
            self.changes.refresh()

    def update_head(self):
        self.session_view.set_run(
            self.active.run, self.models.target_label(self.models.selection().target)
        )
        self.models.update_services()
        self.chat.sync_busy()
        self._refresh_actions()

    def _refresh_actions(self):
        for item, enabled in self._guarded_actions:
            item.setEnabled(enabled())

    def close_panel(self):
        self.active.selected = ""
        self.panel.clear()
        self.panel.hide()
        if self.active.run:
            self.board.selected = ""
            self.board.set_run(self.active.run)

    def select_node(self, node_id: str):
        if not self.active.run or not node_id:
            return
        if self.active.run.draft:
            self.session.edit_plan(node_id)
            return
        self.active.selected = node_id
        if node_id in self.board.cards:
            self.board.select(node_id)
        self.panel.set_run(self.active.run, node_id)
        self.panel.show()
        sizes = self.splitter.sizes()
        if sizes[2] < 280:
            total = sum(sizes)
            sizes[2] = 330
            sizes[1] = max(520, total - sizes[0] - sizes[2])
            self.splitter.setSizes(sizes)

    def open_detail(self, node_id: str):
        if not self.active.run:
            return
        self.return_to_panel = not self.panel.isHidden()
        self.active.selected = node_id
        self.detail.set_run(self.active.run, node_id)
        self.panel.hide()
        sizes = self.splitter.sizes()
        if len(sizes) == 3 and sizes[2] > 0:
            sizes[1] += sizes[2]
            sizes[2] = 0
            self.splitter.setSizes(sizes)
        self.stack.setCurrentIndex(DETAIL)

    def close_detail(self):
        if self.active.run:
            self.detail.set_run(self.active.run, self.active.selected)
            self.stack.setCurrentIndex(SESSION)
            if self.active.selected and self.return_to_panel:
                self.panel.set_run(self.active.run, self.active.selected)
                self.panel.show()
                sizes = self.splitter.sizes()
                if len(sizes) == 3 and sizes[2] < 280:
                    sizes[1] = max(520, sizes[1] - 330)
                    sizes[2] = 330
                    self.splitter.setSizes(sizes)
        else:
            self.stack.setCurrentIndex(SESSION)

    def _switch_view(self, index: int):
        if index == 2:
            self.show_changes(True)
        else:
            self.show_board(index == 1)

    def show_board(self, on: bool):
        if on and not (self.active.run and (self.active.run.job.flow or self.active.run.team)):
            return
        if self.stack.currentIndex() == DETAIL:
            self.close_detail()
        self.changes.set_visible(False)
        self.session_view.show_board(on)
        if on and self.active.run and self.active.run.team:
            self.team.refresh_board()
        elif on and self.active.run:
            self.board.set_run(self.active.run)
            self.board.select(self.active.selected)
        elif not on:
            self.team.sync_team()

    def show_changes(self, on: bool):
        if not on:
            self.show_board(False)
            return
        if self.stack.currentIndex() == DETAIL:
            self.close_detail()
        self.session_view.show_changes(True)
        self.changes.set_visible(True)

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
            bookmarks.add(text, source, self.active.run.id if self.active.run else "")
        except OSError as exc:
            QMessageBox.warning(self, self.tr("Bookmark failed"), str(exc))

    def _flash_status(self, status: str):
        alert_status(self, status)

    def open_inspiration(self):
        open_inspiration(self)

    def _more_menu(self):
        menu = self.session_view.more_menu
        menu.clear()
        menu.addAction(
            theme.icon("sparkles", theme.MUTED, 16),
            self.tr("Inspiration inbox"),
            self.open_inspiration,
        )
        if not self.active.run:
            return
        menu.addSeparator()
        menu.addAction(self.find_action)
        if self.next_action.isEnabled():
            menu.addAction(self.next_action)
        if self.active.run.steps:
            menu.addAction(self.results_action)
        if self.active.run.draft or self.active.run.job.flow:
            menu.addAction(
                self.tr("Duplicate as new draft"), self.session.fork_session
            ).setEnabled(not self.active.current)
        if self.active.run.draft and self.active.run.plans:
            history = menu.addMenu(self.tr("Restore previous plan"))
            for i, plan in enumerate(reversed(self.active.run.plans), start=1):
                version = self.active.run.plan_version - i
                history.addAction(
                    self.tr("v{} · {}").format(version, plan.name),
                    lambda _=False, flow=plan: self.templates.attach_template(flow),
                )
            history.setEnabled(not self.active.current)
        if self.delivery_action.isEnabled():
            menu.addAction(self.delivery_action)
        menu.addAction(self.export_action)
        menu.addAction(self.undo_action)
        menu.addAction(self.restore_action)
        if self.active.project:
            menu.addAction(
                theme.icon("folder-open", theme.TEXT2, 16),
                self.tr("Show in Explorer"),
                self.workspace.reveal_project,
            )
        menu.addSeparator()
        menu.addAction(
            theme.icon("trash", theme.MUTED, 16),
            self.tr("Delete session…"),
            lambda: self.history.delete_session(self.active.run_id),
        )

    # —— 帮助与关闭 ——

    def show_help(self):
        QMessageBox.information(
            self,
            f"Relay {version()}",
            self.tr(
                "Pick CLI agents and a workspace. Press Enter to chat, or generate a plan "
                "directly.\nAfter binding a workspace, agents can read the project on their "
                "own. Attached files mark preferred paths.\n"
                'Review the plan and click "Run workflow". Progress and pending '
                "confirmations appear in the conversation.\n"
                'Click "Workflows" to see the division of work and node output.\n'
                'In Free Collaboration you can name a CLI directly, or click "Assign task" '
                "to let the lead agent polish the prompt first. Execution starts only after "
                "you confirm.\n"
                'Click "Agent Activity" to pause, reassign or accept work. Read-only '
                "analysis needs no Git; branch development merges into the integration "
                "branch only.\n"
                "Press Enter to queue replies. Click the queue to pause or withdraw; resume "
                "manually after a restart.\n"
                "Model, depth and attachments apply to the next message only. Drop project "
                "files to add them.\n"
                'The "Collaborative review" template supports independent answers from '
                "multiple models with cross-checking.\n"
                "Hover over a reply for actions: copy, quote, bookmark and export; "
                "right-click a selection to collect it into the inspiration inbox.\n"
                "Long replies get an outline and immersive reading. Press ↑ on an empty "
                "input for history; the prompt library keeps frequent questions.\n"
                "Right-click a session to rename, pin, archive, tag or move it to the "
                "trash. Click the arrow next to the search box to filter and group.\n\n"
                "Ctrl+K command palette · Ctrl+N new chat · Ctrl+L input · Ctrl+B workflows "
                "· Ctrl+Shift+B chat\n"
                "Ctrl+P search sessions · Ctrl+1 session list · Ctrl+2 project files\n"
                "Ctrl+/ quick commands · Ctrl+F find messages · Ctrl+End jump to latest\n"
                "Ctrl+Shift+R collaborative review · Ctrl+Shift+O compare results · F6 next "
                "pending item\n"
                "Ctrl+Shift+T browse, import and edit workflow templates\n"
                "Ctrl+Shift+E select deliverables · Ctrl+E export full record\n\n"
                "Data directory {}"
            ).format(config.data_dir()),
        )

    def closeEvent(self, event):
        if self.bridge_has_active_runs():
            choice = QMessageBox.question(
                self,
                self.tr("A task is still running"),
                self.tr("Closing the window stops the task. Close anyway?"),
            )
            if choice != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        for editor in list(self.workspace.editors.values()):
            if not editor.close():
                event.ignore()
                return
        self.timer.stop()
        self.chat.save_drafts()
        self.active.remember("project", str(self.active.project) if self.active.project else "")
        self.active.remember("run", self.active.run_id)
        self.active.remember("splitter", self.splitter.sizes())
        self.active.remember("geometry", [self.x(), self.y(), self.width(), self.height()])
        self.models.close_menu()
        self.changes.cancel_pending()
        self.requests.close()
        super().closeEvent(event)

    def bridge_has_active_runs(self):
        return bool(
            (self.active.run and self.active.run.status == "running")
            or getattr(self.bridge, "has_running_tasks", False)
        )
