"""运行动作：节点操作、停止/重试、撤销与检查点、导出、取消当前请求。"""

import time
from pathlib import Path

from PySide6.QtCore import (
    QT_TRANSLATE_NOOP,
    QCoreApplication,
    QIODevice,
    QObject,
    QSaveFile,
    Signal,
)
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QFileDialog, QMainWindow, QMessageBox

from ....application.requests import Requests
from ....core.progress import Progress
from ....core.recovery import omittable
from ....core.results import outputs
from ...session.delivery import DeliveryDialog
from ...session.results import ResultsDialog
from ..active import ActiveSession
from ..session_view import SessionView
from ..sidebar import Sidebar
from .chat import ChatController
from .history import HistoryController


class RunController(QObject):
    attention_requested = Signal(str)
    poll_requested = Signal()
    board_requested = Signal(bool)

    def __init__(
        self,
        window: QMainWindow,
        active: ActiveSession,
        requests: Requests,
        view: SessionView,
        sidebar: Sidebar,
        chat: ChatController,
        history: HistoryController,
    ):
        super().__init__(window)
        self.window = window
        self.active = active
        self.requests = requests
        self.view = view
        self.sidebar = sidebar
        self.chat = chat
        self.history = history
        self.node_requests: set[str] = set()

    def next_attention(self):
        if self.active.run and self.active.run.job.flow:
            key = Progress.of(self.active.run).next_attention(self.active.selected)
            if key:
                self.attention_requested.emit(key)
                return
        self.window.statusBar().showMessage(
            QCoreApplication.translate("RunActions", "No pending steps in this session"), 3500
        )

    def export_delivery(self):
        if not self.active.run or not self.active.run.job.flow:
            return
        if self.active.run.status == "running":
            self.window.statusBar().showMessage(
                QCoreApplication.translate(
                    "RunActions",
                    "Wait for the current run to finish before choosing deliverables",
                ),
                4000,
            )
            return
        snapshot = self.active.run
        dialog = DeliveryDialog(snapshot, self.window)
        accepted = dialog.exec() == dialog.DialogCode.Accepted
        items = dialog.chosen()
        dialog.deleteLater()
        if not accepted or not items:
            return
        request = self.requests.bridge.export_delivery(items)
        self.requests.watch(
            request,
            lambda ok, data, owner=snapshot.id: self.exported(
                ok, data, delivery=True, owner=owner
            ),
        )

    def compare_results(self):
        if not self.active.run or not outputs(self.active.run):
            self.window.statusBar().showMessage(
                QCoreApplication.translate("RunActions", "No output to read yet"), 3000
            )
            return
        owner = self.active.run_id
        editor = self.view.composer.input
        draft = editor.toPlainText()
        separator = "\n\n" if draft else ""
        dialog = ResultsDialog(self.active.run, self.window, draft_size=len(draft + separator))
        accepted = dialog.exec() == dialog.DialogCode.Accepted
        reference = dialog.reference
        dialog.deleteLater()
        if not accepted or not reference or self.active.run_id != owner:
            return
        if draft != editor.toPlainText():
            self.window.statusBar().showMessage(
                QCoreApplication.translate(
                    "RunActions", "The input box changed. Pick the reference again"
                ),
                4000,
            )
            return
        self.board_requested.emit(False)
        cursor = editor.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        cursor.insertText(separator + reference)
        editor.setTextCursor(cursor)
        self.view.composer.focus()

    def node_action(self, action: str, feedback: str):
        if not self.active.run or not self.active.selected or not self.active.run_id:
            return
        owner = self.active.run_id
        if owner in self.node_requests:
            self.window.statusBar().showMessage(
                QCoreApplication.translate(
                    "RunActions", "The previous action is still submitting"
                ),
                2500,
            )
            return
        selected = self.active.selected
        snapshot = self.active.run
        if action == "omit":
            affected = omittable(snapshot, selected)
            if not affected:
                return
            names = "、".join(
                node.name for node in snapshot.job.flow.nodes if node.id in affected
            )
            choice = QMessageBox.question(
                self.window,
                QCoreApplication.translate("RunActions", "Continue with the remaining results"),
                QCoreApplication.translate(
                    "RunActions",
                    'Skip "{}"? Later steps can only use the remaining results; '
                    "the original failure record is kept. Continue?",
                ).format(names),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if (
                choice != QMessageBox.StandardButton.Yes
                or self.active.run is not snapshot
                or self.active.selected != selected
            ):
                return
        request = self.requests.bridge.change(owner, action, feedback, selected)
        self.node_requests.add(owner)

        def changed(ok, result):
            self.node_requests.discard(owner)
            self.changed(ok, result, owner=owner)

        self.requests.watch(request, changed)

    def _same_project(self, project: str) -> bool:
        if not project or not self.active.project:
            return False
        try:
            return Path(project).resolve() == self.active.project.resolve()
        except OSError:
            return str(self.active.project) == project

    def changed(self, ok: bool, payload, *, owner: str = ""):
        same = not owner or owner == self.active.run_id
        if not ok:
            if same:
                self.window.statusBar().showMessage(str(payload), 8000)
            else:
                self.history.notify_session(
                    owner,
                    QT_TRANSLATE_NOOP("RunActions", "Submit failed"),
                    context="RunActions",
                )
            return
        if same:
            self.active.serial = -1
            self.poll_requested.emit()
        self.history.refresh_sessions()

    def stop_run(self):
        if not self.active.run or self.active.run.status not in {"running", "waiting"}:
            return
        owner = self.active.run_id
        request = self.requests.bridge.change(owner, "cancel")
        self.requests.watch(request, lambda ok, data, o=owner: self.changed(ok, data, owner=o))

    def retry_run(self):
        if not self.active.run or self.active.run.status not in {"failed", "cancelled"}:
            return
        owner = self.active.run_id
        request = self.requests.bridge.change(owner, "retry")
        self.requests.watch(request, lambda ok, data, o=owner: self.changed(ok, data, owner=o))

    def undo_changes(self):
        if not self.active.run or not self.active.run.applied:
            return
        if self.active.run.status in {"running", "waiting"}:
            return
        count = len(self.active.run.applied)
        snapshot = self.active.run
        serial = snapshot.saved_serial
        project = snapshot.job.project
        choice = QMessageBox.question(
            self.window,
            QCoreApplication.translate("RunActions", "Undo this run"),
            QCoreApplication.translate(
                "RunActions",
                "Revert {} file changes? Externally modified files are skipped.",
            ).format(count),
        )
        if (
            choice != QMessageBox.StandardButton.Yes
            or self.active.run is not snapshot
            or self.active.run_id != snapshot.id
            or self.active.run.saved_serial != serial
            or self.active.run.status in {"running", "waiting"}
        ):
            return
        request = self.requests.bridge.undo(snapshot.id, serial=serial, project=project)
        self.requests.watch(
            request,
            lambda ok, data, o=snapshot.id, p=project: self.undone(
                ok, data, owner=o, project=p
            ),
        )

    def restore_checkpoint(self):
        if not self.active.run or not self.active.run.checkpoint:
            return
        if self.active.run.status in {"running", "waiting"}:
            return
        snapshot = self.active.run
        serial = snapshot.saved_serial
        project = snapshot.job.project
        checkpoint = snapshot.checkpoint
        choice = QMessageBox.question(
            self.window,
            QCoreApplication.translate("RunActions", "Restore checkpoint"),
            QCoreApplication.translate("RunActions", "Restore tracked files to {}?").format(
                checkpoint[:7]
            ),
        )
        if (
            choice != QMessageBox.StandardButton.Yes
            or self.active.run is not snapshot
            or self.active.run_id != snapshot.id
            or self.active.run.saved_serial != serial
            or self.active.run.checkpoint != checkpoint
            or self.active.run.status in {"running", "waiting"}
        ):
            return
        request = self.requests.bridge.restore(
            snapshot.id, serial=serial, project=project, checkpoint=checkpoint
        )
        self.requests.watch(
            request,
            lambda ok, data, o=snapshot.id, p=project: self._restored(
                ok, data, owner=o, project=p
            ),
        )

    def _refresh_tree(self, project: str, same: bool) -> None:
        if project:
            if self._same_project(project):
                self.sidebar.file_tree.set_root(self.active.project)
        elif same and self.active.project:
            self.sidebar.file_tree.set_root(self.active.project)

    def _restored(self, ok: bool, payload, *, owner: str = "", project: str = ""):
        same = not owner or owner == self.active.run_id
        if not ok:
            if same:
                QMessageBox.warning(
                    self.window,
                    QCoreApplication.translate("RunActions", "Restore did not finish"),
                    str(payload),
                )
            else:
                self.history.notify_session(
                    owner,
                    QT_TRANSLATE_NOOP("RunActions", "Restore did not finish"),
                    context="RunActions",
                )
            return
        if same:
            self.active.serial = -1
            self.poll_requested.emit()
        else:
            self.history.refresh_sessions()
        self._refresh_tree(project, same)

    def undone(self, ok: bool, payload, *, owner: str = "", project: str = ""):
        same = not owner or owner == self.active.run_id
        if not ok:
            if same:
                QMessageBox.warning(
                    self.window,
                    QCoreApplication.translate("RunActions", "Undo did not finish"),
                    str(payload),
                )
            else:
                self.history.notify_session(
                    owner,
                    QT_TRANSLATE_NOOP("RunActions", "Undo did not finish"),
                    context="RunActions",
                )
            return
        done = (payload or {}).get("done", [])
        skipped = (payload or {}).get("skipped", [])
        message = QCoreApplication.translate("RunActions", "Reverted {} files").format(
            len(done)
        )
        if skipped:
            message += QCoreApplication.translate("RunActions", ", skipped {}").format(
                len(skipped)
            )
        if same:
            self.window.statusBar().showMessage(message, 6000)
            self.active.serial = -1
            self.poll_requested.emit()
        else:
            self.history.refresh_sessions()
        self._refresh_tree(project, same)

    def export_run(self):
        if not self.active.run_id:
            return
        owner = self.active.run_id
        request = self.requests.bridge.export(owner)
        self.requests.watch(request, lambda ok, data, o=owner: self.exported(ok, data, owner=o))

    def exported(self, ok: bool, payload, *, delivery=False, owner: str = ""):
        if not ok:
            if owner and owner != self.active.run_id:
                self.history.notify_session(
                    owner,
                    QT_TRANSLATE_NOOP("RunActions", "Export failed"),
                    context="RunActions",
                )
            else:
                QMessageBox.warning(
                    self.window,
                    QCoreApplication.translate("RunActions", "Export failed"),
                    str(payload),
                )
            return
        prefix = "relay-delivery" if delivery else "relay-record"
        stem = f"{prefix}-{owner[:8]}" if owner else prefix
        default = f"{stem}-{time.strftime('%Y%m%d-%H%M')}.zip"
        caption = (
            QCoreApplication.translate("RunActions", "Save delivery package")
            if delivery
            else QCoreApplication.translate(
                "RunActions", "Save full record (prompts, context and file snapshots)"
            )
        )
        path, _ = QFileDialog.getSaveFileName(self.window, caption, default, "ZIP (*.zip)")
        if not path:
            return
        target = QSaveFile(path)
        if (
            not target.open(QIODevice.OpenModeFlag.WriteOnly)
            or target.write(payload) != len(payload)
            or not target.commit()
        ):
            target.cancelWriting()
            QMessageBox.warning(
                self.window,
                QCoreApplication.translate("RunActions", "Save failed"),
                target.errorString(),
            )
            return
        self.window.statusBar().showMessage(
            QCoreApplication.translate("RunActions", "Saved · {}").format(path), 6000
        )

    def cancel_current(self):
        request = self.active.current
        if not request:
            return
        self.requests.cancel(request)
        self.chat.finish_pending(self.active.run_id, request, False, cancelled=True)
        self.history.refresh_sessions()
        self.active.serial = -1
        self.poll_requested.emit()
        self.window.statusBar().showMessage(
            QCoreApplication.translate("RunActions", "Cancelled"), 3000
        )

    def stop_history(self, run_id: str):
        self.requests.watch(
            self.requests.bridge.change(run_id, "cancel"),
            lambda ok, data, o=run_id: self.changed(ok, data, owner=o),
        )

    def export_history(self, run_id: str):
        self.requests.watch(
            self.requests.bridge.export(run_id),
            lambda ok, data, o=run_id: self.exported(ok, data, owner=o),
        )
