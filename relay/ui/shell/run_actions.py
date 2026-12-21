"""运行动作：节点操作、停止/重试、撤销与检查点、导出、取消当前请求。"""

import time

from PySide6.QtCore import QIODevice, QSaveFile
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QFileDialog, QMessageBox

from ...core.progress import Progress
from ...core.recovery import omittable
from ...core.results import outputs
from ..session.delivery import DeliveryDialog
from ..session.results import ResultsDialog


class RunActions:
    def next_attention(self):
        if self.run and self.run.job.flow:
            key = Progress.of(self.run).next_attention(self.selected)
            if key:
                if self.stack.currentWidget() is self.detail:
                    self.close_detail()
                self.select_node(key)
                return
        self.statusBar().showMessage("当前会话没有待处理的步骤", 3500)

    def export_delivery(self):
        if not self.run or not self.run.job.flow:
            return
        if self.run.status == "running":
            self.statusBar().showMessage("等待当前运行结束后再选择交付内容", 4000)
            return
        dialog = DeliveryDialog(self.run, self)
        accepted = dialog.exec() == dialog.DialogCode.Accepted
        items = dialog.chosen()
        dialog.deleteLater()
        if not accepted or not items:
            return
        request = self.bridge.export_delivery(items)
        self.requests[request] = lambda ok, data: self._exported(ok, data, delivery=True)

    def compare_results(self):
        if not self.run or not outputs(self.run):
            self.statusBar().showMessage("暂时没有可阅读的输出", 3000)
            return
        owner = self.run_id
        editor = self.composer.input
        draft = editor.toPlainText()
        separator = "\n\n" if draft else ""
        dialog = ResultsDialog(self.run, self, draft_size=len(draft + separator))
        accepted = dialog.exec() == dialog.DialogCode.Accepted
        reference = dialog.reference
        dialog.deleteLater()
        if not accepted or not reference or self.run_id != owner:
            return
        if draft != editor.toPlainText():
            self.statusBar().showMessage("输入框内容已变化，请重新选择引用", 4000)
            return
        self.show_board(False)
        cursor = editor.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        cursor.insertText(separator + reference)
        editor.setTextCursor(cursor)
        self.composer.focus()

    def node_action(self, action: str, feedback: str):
        if not self.run or not self.selected or not self.run_id:
            return
        owner = self.run_id
        if owner in self.node_requests:
            self.statusBar().showMessage("上一个操作正在提交", 2500)
            return
        selected = self.selected
        if action == "omit":
            affected = omittable(self.run, selected)
            if not affected:
                return
            names = "、".join(
                node.name for node in self.run.job.flow.nodes if node.id in affected
            )
            choice = QMessageBox.question(
                self,
                "用其余结果继续",
                f"将略过「{names}」。后续步骤只能使用其余结果，原失败记录会保留。继续执行吗？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if choice != QMessageBox.StandardButton.Yes or owner != self.run_id:
                return
        request = self.bridge.change(owner, action, feedback, selected)
        self.node_requests.add(owner)

        def changed(ok, result):
            self.node_requests.discard(owner)
            if owner == self.run_id:
                self._changed(ok, result)
            elif not ok:
                self.notify_session(owner, "提交失败")
            else:
                self.refresh_sessions()

        self.requests[request] = changed

    def _changed(self, ok: bool, payload):
        if not ok:
            self.statusBar().showMessage(str(payload), 8000)
            return
        self.serial = -1
        self.poll()
        self.refresh_sessions()

    def stop_run(self):
        if not self.run or self.run.status not in {"running", "waiting"}:
            return
        request = self.bridge.change(self.run_id, "cancel")
        self.requests[request] = self._changed

    def retry_run(self):
        if not self.run or self.run.status not in {"failed", "cancelled"}:
            return
        request = self.bridge.change(self.run_id, "retry")
        self.requests[request] = self._changed

    def undo_changes(self):
        if not self.run or not self.run.applied:
            return
        if self.run.status in {"running", "waiting"}:
            return
        count = len(self.run.applied)
        choice = QMessageBox.question(
            self,
            "撤销本次运行",
            f"还原 {count} 处文件改动？外部修改过的文件会跳过。",
        )
        if choice != QMessageBox.StandardButton.Yes:
            return
        request = self.bridge.undo(self.run_id)
        self.requests[request] = self._undone

    def restore_checkpoint(self):
        if not self.run or not self.run.checkpoint:
            return
        if self.run.status in {"running", "waiting"}:
            return
        choice = QMessageBox.question(
            self,
            "还原检查点",
            f"把已跟踪文件还原到 {self.run.checkpoint[:7]}？",
        )
        if choice != QMessageBox.StandardButton.Yes:
            return
        request = self.bridge.restore(self.run_id)
        self.requests[request] = self._restored

    def _restored(self, ok: bool, payload):
        if not ok:
            QMessageBox.warning(self, "还原未完成", str(payload))
            return
        self.serial = -1
        self.poll()
        if self.project:
            self.file_tree.set_root(self.project)

    def _undone(self, ok: bool, payload):
        if not ok:
            QMessageBox.warning(self, "撤销未完成", str(payload))
            return
        done = (payload or {}).get("done", [])
        skipped = (payload or {}).get("skipped", [])
        self.statusBar().showMessage(
            f"已撤销 {len(done)} 个文件" + (f"，跳过 {len(skipped)} 个" if skipped else ""),
            6000,
        )
        self.serial = -1
        self.poll()
        if self.project:
            self.file_tree.set_root(self.project)

    def export_run(self):
        if not self.run_id:
            return
        request = self.bridge.export(self.run_id)
        self.requests[request] = self._exported

    def _exported(self, ok: bool, payload, *, delivery=False):
        if not ok:
            QMessageBox.warning(self, "导出失败", str(payload))
            return
        prefix = "relay-delivery" if delivery else "relay-record"
        default = f"{prefix}-{time.strftime('%Y%m%d-%H%M')}.zip"
        caption = "保存交付包" if delivery else "保存完整记录（含提示、上下文和文件快照）"
        path, _ = QFileDialog.getSaveFileName(self, caption, default, "ZIP (*.zip)")
        if not path:
            return
        target = QSaveFile(path)
        if (
            not target.open(QIODevice.OpenModeFlag.WriteOnly)
            or target.write(payload) != len(payload)
            or not target.commit()
        ):
            target.cancelWriting()
            QMessageBox.warning(self, "保存失败", target.errorString())
            return
        self.statusBar().showMessage("已保存 · " + path, 6000)

    def cancel_current(self):
        request = self.current
        if not request:
            return
        self.cancelled.add(request)
        self.requests.pop(request, None)
        self.bridge.cancel(request)
        self.finish_pending(self.run_id, False, cancelled=True)
        self.refresh_sessions()
        self.serial = -1
        self.poll()
        self.statusBar().showMessage("已取消", 3000)
