"""工作区动作：绑定/清除项目、最近工作区菜单、文件打开与新建、差异与单文件还原。"""

from pathlib import Path

from PySide6.QtCore import QCoreApplication, QObject, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication, QFileDialog, QInputDialog, QMainWindow, QMessageBox

from ....application.diagnostics import describe_error
from ....application.requests import Requests
from ....core.turn import checked_files
from ....core.workspace import Workspace
from ....providers import RelayError
from ...files import DiffDialog, FileEditor
from ..active import ActiveSession
from ..session_view import SessionView
from ..sidebar import Sidebar
from .chat import ChatController
from .models import ModelController


class WorkspaceController(QObject):
    new_requested = Signal()
    project_requested = Signal(object)
    project_changed = Signal()
    board_requested = Signal(bool)
    undo_finished = Signal(str, str, bool, object)

    def __init__(
        self,
        window: QMainWindow,
        active: ActiveSession,
        requests: Requests,
        sidebar: Sidebar,
        view: SessionView,
        models: ModelController,
        chat: ChatController,
    ):
        super().__init__(window)
        self.window = window
        self.active = active
        self.requests = requests
        self.sidebar = sidebar
        self.view = view
        self.models = models
        self.chat = chat
        self.editors: dict[Path, FileEditor] = {}

    def drop_files(self, paths):
        if not paths:
            return
        if self.active.run and not self.active.run.draft:
            self.window.statusBar().showMessage(
                QCoreApplication.translate(
                    "WorkspaceActions", "Add attachments in a new chat or draft"
                ),
                5000,
            )
            return
        try:
            if len(paths) == 1 and Path(paths[0]).is_dir():
                if self.active.current or self.active.draft().queue:
                    raise RelayError(
                        QCoreApplication.translate(
                            "WorkspaceActions",
                            "A message is being processed; the workspace cannot change now",
                        )
                    )
                self.bind_path(paths[0])
                return
            if not self.active.project:
                raise RelayError(
                    QCoreApplication.translate(
                        "WorkspaceActions",
                        "Drop a project folder or choose a workspace before adding files",
                    )
                )
            files = list(self.models.selection().files)
            for path in paths:
                if not Path(path).is_relative_to(self.active.project):
                    raise RelayError(
                        QCoreApplication.translate(
                            "WorkspaceActions",
                            "Only files inside the current workspace can be added",
                        )
                    )
                files.append(Path(path).relative_to(self.active.project).as_posix())
            self.models.choose_files(checked_files(str(self.active.project), files))
        except (OSError, ValueError, RelayError) as exc:
            self.window.statusBar().showMessage(
                QCoreApplication.translate("WorkspaceActions", "Cannot add · {}").format(
                    describe_error(exc)
                ),
                6500,
            )

    def open_project(self, path: Path, remember: bool = True):
        workspace = Workspace(path)
        old_key = self.active.draft_key
        self.active.project = workspace.root
        if remember and not self.active.run and old_key != self.active.draft_key:
            # 首次绑定保留已输入的任务，切换到其他项目则恢复那个项目自己的草稿。
            if old_key in {"new:", "new:free:"}:
                self.active.outbox.move_text(old_key, self.active.draft_key)
            self.view.composer.set_text(self.active.draft().text)
            self.models.update_services()
            self.chat.sync_busy()
        self.sidebar.file_tree.set_root(self.active.project)
        self.sidebar.project_name.set_full(self.active.project.name)
        self.sidebar.project_path.set_full(str(self.active.project))
        self.view.composer.set_project(self.active.project.name, str(self.active.project))
        self.sidebar.bind_button.hide()
        self.sidebar.file_tree.show()
        self.window.setWindowTitle(f"Relay · {self.active.project.name}")
        recent = [str(self.active.project)] + [
            item
            for item in self.active.settings.get("recent", [])
            if item != str(self.active.project)
        ]
        self.active.settings["recent"] = recent[:8]
        if remember:
            self.active.remember("project", str(self.active.project))
            self.active.remember("recent", recent[:8])
        self.project_changed.emit()

    def clear_project(self):
        self.active.project = None
        self.sidebar.file_tree.set_root(None)
        self.sidebar.file_tree.hide()
        self.sidebar.bind_button.show()
        self.sidebar.project_name.set_full(
            QCoreApplication.translate("WorkspaceActions", "No workspace")
        )
        self.sidebar.project_path.set_full("")
        self.view.composer.set_project("", "")
        self.window.setWindowTitle("Relay")
        self.project_changed.emit()

    def choose_workspace(self, *, then=None):
        start = str(self.active.project or self.active.settings.get("project") or Path.home())
        path = QFileDialog.getExistingDirectory(
            self.window, QCoreApplication.translate("WorkspaceActions", "Bind workspace"), start
        )
        if not path:
            return
        if (
            self.active.current
            or self.active.draft().queue
            or (
                self.active.run
                and self.active.run.team
                and (self.active.run.job.project or self.active.run.team.busy)
            )
        ):
            self.project_requested.emit(Path(path))
            return
        if not self.active.run:
            try:
                self.open_project(Path(path))
            except (RelayError, OSError) as exc:
                QMessageBox.warning(
                    self.window,
                    QCoreApplication.translate("WorkspaceActions", "Could not open the folder"),
                    describe_error(exc),
                )
                return
            if then:
                then()
            return
        if not self.active.run.draft:
            QMessageBox.information(
                self.window,
                QCoreApplication.translate("WorkspaceActions", "Running"),
                QCoreApplication.translate(
                    "WorkspaceActions",
                    "The workspace cannot change during a run. Start a new chat to bind it.",
                ),
            )
            return
        self.bind_path(path, then)

    def bind_path(self, path, then=None):
        if (
            self.active.current
            or self.active.draft().queue
            or (
                self.active.run
                and self.active.run.team
                and (self.active.run.job.project or self.active.run.team.busy)
            )
        ):
            self.project_requested.emit(Path(path))
            return
        if not self.active.run:
            self.open_project(Path(path))
            return
        request = self.requests.bridge.bind(self.active.run_id, path)
        self.chat.track(
            request,
            QCoreApplication.translate("WorkspaceActions", "Opening project"),
            then=then,
        )

    def workspace_menu(self):
        menu = self.view.workspace_menu
        menu.clear()
        changeable = (
            (
                not self.active.run
                or (
                    self.active.run.draft
                    and (
                        not self.active.run.team
                        or (not self.active.run.job.project and not self.active.run.team.busy)
                    )
                )
            )
            and not self.active.current
            and not self.active.draft().queue
        )
        if not self.active.run or self.active.run.draft:
            menu.addAction(
                QCoreApplication.translate("WorkspaceActions", "Open project folder…")
                if changeable
                else QCoreApplication.translate(
                    "WorkspaceActions", "Open project in a new chat…"
                ),
                self.choose_workspace,
            )
        if self.active.project:
            menu.addAction(
                QCoreApplication.translate("WorkspaceActions", "Show in Explorer"),
                self.reveal_project,
            )
            menu.addAction(
                QCoreApplication.translate("WorkspaceActions", "Copy path"),
                lambda: QApplication.clipboard().setText(str(self.active.project)),
            )
            menu.addSeparator()
        recent = [
            item for item in self.active.settings.get("recent", []) if Path(item).is_dir()
        ]
        for path in recent[:5]:
            if self.active.project and Path(path) == self.active.project:
                continue
            action = menu.addAction(
                Path(path).name
                if changeable
                else QCoreApplication.translate("WorkspaceActions", "New chat · {}").format(
                    Path(path).name
                ),
                lambda _=False, item=path: (
                    self.bind_path(item)
                    if changeable
                    else self.project_requested.emit(Path(item))
                ),
            )
            action.setToolTip(path)
        if recent:
            menu.addSeparator()
        menu.addAction(
            QCoreApplication.translate("WorkspaceActions", "New chat"),
            lambda: self.new_requested.emit(),
        )

    def reveal_project(self):
        if self.active.project:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.active.project)))

    def open_file(self, name: str):
        if not self.active.project:
            return
        self._editor(name)

    def _editor(self, name: str, create: bool = False):
        root = self.active.project
        key = root / name
        editor = self.editors.get(key)
        if editor is None:
            editor = FileEditor(root, name, create=create, parent=self.window)
            editor.attach_requested.connect(lambda: self._attach_document(editor))
            editor.finished.connect(lambda _: self.editors.pop(key, None))
            editor.finished.connect(editor.deleteLater)
            editor.saved.connect(
                lambda: (
                    self.sidebar.file_tree.set_root(root)
                    if root == self.active.project
                    else None
                )
            )
            self.editors[key] = editor
        editor.show()
        editor.raise_()
        editor.activateWindow()

    def _attach_document(self, editor):
        if editor.root != self.active.project or (
            self.active.run and not self.active.run.draft
        ):
            editor.status.setText(
                QCoreApplication.translate(
                    "WorkspaceActions",
                    "Switch back to the new chat or draft of this workspace before attaching.",
                )
            )
            return
        paths = [*self.models.selection().files, editor.name]
        try:
            self.models.choose_files(checked_files(str(self.active.project), paths))
        except (OSError, ValueError, RelayError) as exc:
            editor.status.setText(
                QCoreApplication.translate("WorkspaceActions", "Cannot add · {}").format(
                    describe_error(exc)
                )
            )
            return
        editor.close()
        self.board_requested.emit(False)
        self.view.composer.focus()

    def new_file(self):
        if not self.active.project:
            QMessageBox.information(
                self.window,
                QCoreApplication.translate("WorkspaceActions", "Bind a workspace first"),
                QCoreApplication.translate(
                    "WorkspaceActions", "Choose a folder before creating files."
                ),
            )
            return
        name, ok = QInputDialog.getText(
            self.window,
            QCoreApplication.translate("WorkspaceActions", "New file"),
            QCoreApplication.translate("WorkspaceActions", "Relative path"),
        )
        if not ok or not name.strip():
            return
        name = name.strip().replace("\\", "/")
        try:
            if Workspace(self.active.project).path(name).exists():
                raise RelayError(
                    QCoreApplication.translate(
                        "WorkspaceActions", "The file already exists. Open it to edit"
                    )
                )
        except (RelayError, OSError) as exc:
            QMessageBox.warning(
                self.window,
                QCoreApplication.translate("WorkspaceActions", "Invalid path"),
                describe_error(exc),
            )
            return
        self._editor(name, create=True)

    def show_diff(self, change):
        applied = bool(
            self.active.run
            and any(
                (item.path, item.before, item.after)
                == (change.path, change.before, change.after)
                for item in self.active.run.applied
            )
        )
        dialog = DiffDialog(
            change,
            self.window,
            can_revert=applied and self.active.run.status not in {"running", "waiting"},
        )
        dialog.edit_requested.connect(self.open_file)
        dialog.revert_requested.connect(self.revert_one)
        dialog.exec()

    def revert_one(self, path: str):
        if not self.active.run or self.active.run.status in {"running", "waiting"}:
            return
        snapshot = self.active.run
        serial = snapshot.saved_serial
        project = snapshot.job.project
        choice = QMessageBox.question(
            self.window,
            QCoreApplication.translate("WorkspaceActions", "Revert this file"),
            QCoreApplication.translate("WorkspaceActions", "Revert only {}?").format(path),
        )
        if (
            choice != QMessageBox.StandardButton.Yes
            or self.active.run is not snapshot
            or self.active.run_id != snapshot.id
            or self.active.run.saved_serial != serial
            or self.active.run.status in {"running", "waiting"}
        ):
            return
        request = self.requests.bridge.undo(snapshot.id, [path], serial=serial, project=project)
        self.requests.watch(
            request,
            lambda ok, data, o=snapshot.id, p=project: self.undo_finished.emit(o, p, ok, data),
        )
