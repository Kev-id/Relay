"""每个会话有一个在途请求和一条 FIFO。只有成功回调能自动推进队列。"""

from collections.abc import Callable

from PySide6.QtCore import QT_TRANSLATE_NOOP, QCoreApplication, QObject, QTimer, Signal, Slot
from PySide6.QtWidgets import QMainWindow

from .... import config
from ....application.outbox import Pending
from ....application.requests import Requests
from ....core.sessions.models import ChatLine
from ....core.turn import Turn, TurnStage
from ...labels import INITIAL_STAGES, stage_label
from ...session.queue_editor import QueueEditor
from ..active import ActiveSession
from ..session_view import SessionView
from .history import HistoryController
from .models import ModelController


class ChatController(QObject):
    create_requested = Signal()
    team_changed = Signal()
    poll_requested = Signal()

    def __init__(
        self,
        window: QMainWindow,
        active: ActiveSession,
        requests: Requests,
        view: SessionView,
        models: ModelController,
        history: HistoryController,
    ):
        super().__init__(window)
        self.window = window
        self.active = active
        self.requests = requests
        self.view = view
        self.models = models
        self.history = history
        self.save_timer = QTimer(self)
        self.save_timer.setSingleShot(True)
        self.save_timer.setInterval(500)
        self.save_timer.timeout.connect(self.save_drafts)
        requests.bridge.progress.connect(self._progress)
        requests.bridge.preview.connect(self._preview)

    def schedule_save(self):
        self.save_timer.start()

    def remember_text(self):
        text = self.view.composer.input.toPlainText()
        if text == self.active.draft().text:
            return
        self.active.draft().text = text
        self.schedule_save()

    def save_drafts(self):
        self.save_timer.stop()
        try:
            config.save_drafts(self.active.outbox.snapshot())
        except OSError:
            self.window.statusBar().showMessage(
                QCoreApplication.translate(
                    "Outbox", "Local drafts could not be saved. Copy unsent text before closing"
                ),
                5000,
            )

    @Slot(int, str)
    def _progress(self, request, stage):
        for owner, pending in self.active.outbox.pending.items():
            if pending.request == request:
                pending.stage = stage
                if owner == self.active.run_id:
                    self.sync_busy()
                break

    @Slot(int, str)
    def _preview(self, request: int, text: str):
        for owner, pending in self.active.outbox.pending.items():
            if request != pending.request or text == pending.preview:
                continue
            first = not pending.preview
            pending.preview = text
            if first:
                pending.stage = TurnStage.RECEIVING
            if owner == self.active.run_id:
                if first:
                    self.sync_busy()
                else:
                    self.view.thread.preview(text)
            break

    def sync_busy(self):
        pending = self.active.current_pending
        draft = self.active.draft()
        preparing = bool(self.active.creating)
        self.view.composer.progress.cancel_button.setEnabled(not preparing)
        if preparing:
            self.view.composer.set_busy(
                True, QCoreApplication.translate("Outbox", "Creating session")
            )
        elif pending:
            label = (
                self.models.target_label(pending.turn.selection.target)
                if pending.turn and pending.turn.kind != "template"
                else pending.label
            )
            status = "  ·  ".join(filter(None, (label, stage_label(pending.stage))))
            self.view.composer.set_busy(True, status, started=pending.started)
        else:
            self.view.composer.set_busy(False)
        self.view.thread.set_busy(bool(pending or draft.queue))
        self.view.thread.preview(pending.preview if pending else "")
        items = draft.queue[1:] if preparing else draft.queue
        self.view.composer.queue.show_items(
            items, self.active.draft_key in self.active.outbox.paused
        )
        if self.active.run and self.active.run.draft and not self.view.run_head.isHidden():
            self.view.pill.setText(
                QCoreApplication.translate("Outbox", "Processing")
                if pending
                else (
                    QCoreApplication.translate("Outbox", "Plan")
                    if self.active.run.job.flow
                    else QCoreApplication.translate("Outbox", "Chat")
                )
            )
        self.team_changed.emit()
        if self.active.run_id in self.active.outbox.errors:
            self.view.set_error(self.active.outbox.errors[self.active.run_id])

    def enqueue(self, turn: Turn):
        if len(turn.text) > 8000:
            self.window.statusBar().showMessage(
                QCoreApplication.translate(
                    "Outbox",
                    "Up to 8000 characters per message. Attach longer content as a file",
                ),
                5000,
            )
            return
        if turn.text and not turn.verify_head and not turn.brief:
            self.view.composer.input.clear()
        target = turn.selection.target
        backend = self.models.backends.get(target.provider) if target else None
        self.active.outbox.enqueue(
            self.active.draft_key, turn, backend.model if backend else ""
        )
        self.advance(self.active.draft_key)
        self.sync_busy()
        self.schedule_save()

    def advance(self, owner):
        if not self.active.outbox.ready(owner):
            return
        if owner.startswith("new:"):
            if owner == self.active.draft_key and not self.active.creating:
                self.create_requested.emit()
            return
        turn = self.active.draft(owner).queue.pop(0)
        if turn.kind == "template":
            request = self.requests.bridge.edit_plan(owner, turn.flow)
            label = QCoreApplication.translate("Outbox", "Updating plan")
        else:
            request = self.requests.bridge.submit_turn(owner, turn)
            label = self.models.target_label(turn.selection.target)
        self.track(request, label, owner=owner, turn=turn)

    def withdraw(self, turn):
        if not self.active.outbox.withdraw(self.active.draft_key, turn):
            return
        if turn.text and not self.view.composer.input.toPlainText():
            self.view.composer.set_text(turn.text)
            self.view.composer.focus()
        self.sync_busy()
        self.schedule_save()
        self.history.refresh_sessions()

    def pause_queue(self):
        if self.active.draft().queue:
            self.active.outbox.paused.add(self.active.draft_key)
            self.sync_busy()
            self.history.refresh_sessions()

    def edit_queue(self):
        owner = self.active.draft_key
        draft = self.active.draft(owner)
        if not draft.queue or self.active.creating:
            return
        original = list(draft.queue)
        in_flight = owner in self.active.outbox.pending
        self.pause_queue()
        editor = QueueEditor(original, self.window, backends=self.models.backends)
        accepted = editor.exec() == editor.DialogCode.Accepted
        turns, resume = editor.turns, editor.resume
        editor.deleteLater()
        if not accepted or self.active.draft_key != owner:
            return
        if not self.active.outbox.replace_queue(owner, original, turns):
            self.window.statusBar().showMessage(
                QCoreApplication.translate("Outbox", "The queue changed. Reopen the editor"),
                4000,
            )
            return
        failed = len(draft.queue) > len(turns) or (
            in_flight and owner in self.active.outbox.errors
        )
        if not draft.queue or (resume and not failed):
            self.resume_queue()
            return
        if failed:
            self.window.statusBar().showMessage(
                QCoreApplication.translate(
                    "Outbox",
                    "The previous message failed to send. Edits are saved. Check the first "
                    "message first.",
                ),
                6000,
            )
        self.sync_busy()
        self.history.refresh_sessions()
        self.schedule_save()

    def resume_queue(self):
        self.active.outbox.paused.discard(self.active.draft_key)
        self.advance(self.active.draft_key)
        self.sync_busy()
        self.history.refresh_sessions()
        self.schedule_save()

    def finish_pending(self, owner, request, ok, *, error="", cancelled=False):
        if not self.active.outbox.finish(
            owner, request, ok=ok, error=error, cancelled=cancelled
        ):
            return False
        if ok:
            self.advance(owner)
        elif owner == self.active.run_id and not self.view.composer.input.toPlainText():
            self.view.composer.set_text(self.active.draft().text)
        self.schedule_save()
        if owner == self.active.run_id:
            self.sync_busy()
        return True

    def track(
        self,
        request: int,
        label: str,
        *,
        owner=None,
        turn: Turn | None = None,
        then: Callable | None = None,
    ):
        owner = owner or self.active.run_id
        pending = Pending(request, label, turn)
        if turn:
            pending.stage = INITIAL_STAGES.get(turn.kind, "")
        self.active.outbox.track(owner, pending)
        if self.active.run_id == owner:
            self.view.error_bar.hide()
            if turn and turn.text and len(turn.text) <= 8000 and self.active.run:
                preview = self.active.run.model_copy()
                line = ChatLine(role="user", text=turn.text)
                preview.chat = [*preview.chat, line]
                preview.job = preview.job.model_copy(
                    update={"question": preview.job.question or turn.text}
                )
                self.view.thread.set_run(preview)
                self.view.set_run(preview, label)
                self.models.update_services()
            self.sync_busy()
        self.history.refresh_sessions()

        def finished(ok, result):
            state = self.history.session_state(owner)
            if state != "live":
                if not self.active.outbox.finish(owner, request, ok=False, cancelled=True):
                    return
                if state == "trashed":
                    self.active.outbox.archive(owner)
                else:
                    self.active.outbox.discard(owner)
                self.schedule_save()
                if self.active.run_id == owner:
                    self.active.serial = -1
                    self.poll_requested.emit()
                self.history.refresh_sessions()
                return
            if not self.finish_pending(owner, request, ok, error="" if ok else str(result)):
                return
            self.history.refresh_sessions()
            if self.active.run_id != owner:
                if turn and owner not in self.active.outbox.pending:
                    self.history.notify_session(
                        owner,
                        QT_TRANSLATE_NOOP("Outbox", "Reply ready")
                        if ok
                        else QT_TRANSLATE_NOOP("Outbox", "Send failed"),
                        context="Outbox",
                    )
                return
            self.active.serial = -1
            self.poll_requested.emit()
            if self.active.run_id != owner:
                return
            if not ok:
                self.view.set_error(str(result))
                return
            if then:
                then()

        self.requests.watch(request, finished)
