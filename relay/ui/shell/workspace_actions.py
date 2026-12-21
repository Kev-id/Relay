"""工作区动作：绑定/清除项目、最近工作区菜单、文件打开与新建、差异与单文件还原。"""

from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication, QFileDialog, QInputDialog, QMessageBox

from ...core.turn import checked_files
from ...core.workspace import Workspace
from ...providers import RelayError
from ..files import DiffDialog, FileEditor


class WorkspaceActions:
    def drop_files(self, paths):
        if not paths:
            return
        if self.run and not self.run.draft:
            self.statusBar().showMessage("请在新会话或草稿里添加附件", 5000)
            return
        try:
            if len(paths) == 1 and Path(paths[0]).is_dir():
                if self.current or self._draft().queue:
                    raise RelayError("正在处理消息，暂时无法更换工作区")
                self.bind_path(paths[0])
                return
            if not self.project:
                raise RelayError("请先拖入项目文件夹，或选择工作区，再添加文件")
            files = list(self.selection().files)
            for path in paths:
                if not Path(path).is_relative_to(self.project):
                    raise RelayError("只能添加当前工作区内的文件")
                files.append(Path(path).relative_to(self.project).as_posix())
            self.choose_files(checked_files(str(self.project), files))
        except (OSError, ValueError, RelayError) as exc:
            self.statusBar().showMessage(f"无法添加 · {exc}", 6500)

    def open_project(self, path: Path, remember: bool = True):
        workspace = Workspace(path)
        old_key = self.draft_key
        self.project = workspace.root
        if remember and not self.run and old_key != self.draft_key:
            # 首次绑定保留已输入的任务，切换到其他项目则恢复那个项目自己的草稿。
            if old_key in {"new:", "new:free:"} and not self._draft().text:
                self._draft().text = (
                    self.drafts.pop(old_key, None).text if old_key in self.drafts else ""
                )
            self.composer.set_text(self._draft().text)
            self.update_services()
            self._sync_busy()
        self.file_tree.set_root(self.project)
        self.sidebar.project_name.set_full(self.project.name)
        self.sidebar.project_path.set_full(str(self.project))
        self.composer.set_project(self.project.name, str(self.project))
        self.sidebar.bind_button.hide()
        self.file_tree.show()
        self.setWindowTitle(f"Relay · {self.project.name}")
        recent = [str(self.project)] + [
            item for item in self.state.get("recent", []) if item != str(self.project)
        ]
        self.state["recent"] = recent[:8]
        if remember:
            self._remember("project", str(self.project))
            self._remember("recent", recent[:8])

    def clear_project(self):
        self.project = None
        self.file_tree.set_root(None)
        self.file_tree.hide()
        self.sidebar.bind_button.show()
        self.sidebar.project_name.set_full("未绑定工作区")
        self.sidebar.project_path.set_full("")
        self.composer.set_project("", "")
        self.setWindowTitle("Relay")

    def choose_workspace(self, *, then=None):
        start = str(self.project or self.state.get("project") or Path.home())
        path = QFileDialog.getExistingDirectory(self, "绑定工作区", start)
        if not path:
            return
        if (
            self.current
            or self._draft().queue
            or (self.run and self.run.team and (self.run.job.project or self.run.team.busy))
        ):
            self.new_session_in(Path(path))
            return
        if not self.run:
            try:
                self.open_project(Path(path))
            except (RelayError, OSError) as exc:
                QMessageBox.warning(self, "无法打开文件夹", str(exc))
                return
            if then:
                then()
            return
        if not self.run.draft:
            QMessageBox.information(
                self, "运行中", "运行开始后不能更换工作区；可以新建会话后再绑定。"
            )
            return
        self.bind_path(path, then)

    def bind_path(self, path, then=None):
        if (
            self.current
            or self._draft().queue
            or (self.run and self.run.team and (self.run.job.project or self.run.team.busy))
        ):
            self.new_session_in(Path(path))
            return
        if not self.run:
            self.open_project(Path(path))
            return
        request = self.bridge.bind(self.run_id, path)
        self.track(request, "正在打开项目", then=then)

    def _workspace_menu(self):
        menu = self.session_view.workspace_menu
        menu.clear()
        changeable = (
            (
                not self.run
                or (
                    self.run.draft
                    and (
                        not self.run.team
                        or (not self.run.job.project and not self.run.team.busy)
                    )
                )
            )
            and not self.current
            and not self._draft().queue
        )
        if not self.run or self.run.draft:
            menu.addAction(
                "打开项目文件夹…" if changeable else "在新会话中打开项目…",
                self.choose_workspace,
            )
        if self.project:
            menu.addAction("在资源管理器中显示", self.reveal_project)
            menu.addAction(
                "复制路径", lambda: QApplication.clipboard().setText(str(self.project))
            )
            menu.addSeparator()
        recent = [item for item in self.state.get("recent", []) if Path(item).is_dir()]
        for path in recent[:5]:
            if self.project and Path(path) == self.project:
                continue
            action = menu.addAction(
                Path(path).name if changeable else "新会话 · " + Path(path).name,
                lambda _=False, item=path: (
                    self.bind_path(item) if changeable else self.new_session_in(Path(item))
                ),
            )
            action.setToolTip(path)
        if recent:
            menu.addSeparator()
        menu.addAction("新建会话", self.new_session)

    def reveal_project(self):
        if self.project:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.project)))

    def open_file(self, name: str):
        if not self.project:
            return
        self._editor(name)

    def _editor(self, name: str, create: bool = False):
        root = self.project
        key = root / name
        editor = self.editors.get(key)
        if editor is None:
            editor = FileEditor(root, name, create=create, parent=self)
            editor.attach_requested.connect(lambda: self._attach_document(editor))
            editor.finished.connect(lambda _: self.editors.pop(key, None))
            editor.finished.connect(editor.deleteLater)
            editor.saved.connect(
                lambda: self.file_tree.set_root(root) if root == self.project else None
            )
            self.editors[key] = editor
        editor.show()
        editor.raise_()
        editor.activateWindow()

    def _attach_document(self, editor):
        if editor.root != self.project or (self.run and not self.run.draft):
            editor.status.setText("请先切回对应工作区的新会话或草稿，再添加附件。")
            return
        paths = [*self.selection().files, editor.name]
        try:
            self.choose_files(checked_files(str(self.project), paths))
        except (OSError, ValueError, RelayError) as exc:
            editor.status.setText(f"无法添加 · {exc}")
            return
        editor.close()
        self.show_board(False)
        self.composer.focus()

    def new_file(self):
        if not self.project:
            QMessageBox.information(self, "先绑定工作区", "新建文件需要先选择文件夹。")
            return
        name, ok = QInputDialog.getText(self, "新建文件", "相对路径")
        if not ok or not name.strip():
            return
        name = name.strip().replace("\\", "/")
        try:
            if Workspace(self.project).path(name).exists():
                raise RelayError("文件已存在，请直接打开编辑")
        except (RelayError, OSError) as exc:
            QMessageBox.warning(self, "路径不可用", str(exc))
            return
        self._editor(name, create=True)

    def show_diff(self, change):
        applied = bool(
            self.run
            and any(
                (item.path, item.before, item.after)
                == (change.path, change.before, change.after)
                for item in self.run.applied
            )
        )
        dialog = DiffDialog(
            change,
            self,
            can_revert=applied and self.run.status not in {"running", "waiting"},
        )
        dialog.edit_requested.connect(self.open_file)
        dialog.revert_requested.connect(self.revert_one)
        dialog.exec()

    def revert_one(self, path: str):
        if not self.run or self.run.status in {"running", "waiting"}:
            return
        choice = QMessageBox.question(self, "还原这个文件", f"只还原 {path}？")
        if choice != QMessageBox.StandardButton.Yes:
            return
        request = self.bridge.undo(self.run_id, [path])
        self.requests[request] = self._undone
