"""自由协作的入口、任务确认与状态板。生成提案和启动成员分别走不同的请求。"""

from dataclasses import dataclass

from PySide6.QtCore import QT_TRANSLATE_NOOP, QCoreApplication, QObject, QTimer, Signal
from PySide6.QtWidgets import QMainWindow, QMessageBox
from shiboken6 import isValid

from ....application.requests import Requests
from ....core.sessions.models import Run, RunStore
from ....core.turn import Turn
from ...labels import stage_label
from ...session.dispatch import BriefDialog, DispatchCard
from ...session.team import TeamBoard
from ..active import ActiveSession
from ..session_view import SessionView
from ..sidebar import Sidebar
from .chat import ChatController
from .history import HistoryController
from .models import ModelController


@dataclass(frozen=True)
class PatchRequest:
    request_id: int
    run_id: str
    number: int
    commit: str

    @property
    def target(self) -> tuple[str, int, str]:
        return (self.run_id, self.number, self.commit)


class TeamController(QObject):
    activation_requested = Signal(object)
    board_requested = Signal(bool)
    head_changed = Signal()
    poll_requested = Signal()

    def __init__(
        self,
        window: QMainWindow,
        active: ActiveSession,
        requests: Requests,
        store: RunStore,
        view: SessionView,
        sidebar: Sidebar,
        models: ModelController,
        chat: ChatController,
        history: HistoryController,
    ):
        super().__init__(window)
        self.window = window
        self.active = active
        self.requests = requests
        self.store = store
        self.view = view
        self.sidebar = sidebar
        self.models = models
        self.chat = chat
        self.history = history
        self.guide_keys = None
        self.dispatch_edits = {}
        self._patch: PatchRequest | None = None
        board = self.team_board = TeamBoard(models.target_label)
        board.dispatch_requested.connect(self.delegate)
        board.proposal_requested.connect(self.show_proposal)
        board.verification_requested.connect(self.verify)
        board.reassignment_requested.connect(self.reassign)
        board.patch_requested.connect(self.request_patch)
        board.patch_cancelled.connect(self.cancel_patch)
        board.action_requested.connect(self.board_action)
        board.refresh_requested.connect(self.refresh_board)
        view.view_stack.addWidget(board)

    def select_mode(self, free):
        self.sidebar.modes.button(0 if free else 1).setChecked(True)
        if free != self.active.free_mode:
            self.active.free_mode = free
            self.active.remember("mode", "free" if free else "workflow")
            self.history.invalidate()

    def switch_mode(self, free):
        if self.active.free_mode == free:
            return
        self.keep_edits()
        self.select_mode(free)
        self.history.reset_filter()
        self.activation_requested.emit(None)

    def try_example(self, text):
        edit = self.view.composer.input
        if not edit.toPlainText().strip():
            self.view.composer.set_text(text)
        else:
            edit.insertPlainText(text)
        self.view.composer.focus()

    def delegate(self):
        if not self.active.free_mode or not self.models.ready_to_send():
            return
        choices = self.models.usable_backends()
        if not choices:
            self.models.open_models()
            return
        self.board_requested.emit(False)
        owner = self.active.draft_key
        initial = self.view.composer.input.toPlainText()
        dialog = BriefDialog(choices, initial, self.window)
        if dialog.exec() == dialog.DialogCode.Accepted and owner == self.active.draft_key:
            brief = dialog.brief()
            label = brief.provider
            if self.view.composer.input.toPlainText() == initial:
                self.view.composer.input.clear()
            self.active.draft().refine = None
            self.chat.enqueue(
                Turn(
                    kind="team",
                    text=QCoreApplication.translate(
                        "TeamActions", "Hand this to {}.\n\n{}"
                    ).format(label, brief.text),
                    selection=self.models.selection(),
                    brief=brief,
                )
            )
        dialog.deleteLater()

    def discuss(self, number):
        self.keep_edits()
        self.active.draft().refine = number
        self.chat.schedule_save()
        self.chat.sync_busy()
        self.view.composer.focus()

    def dismiss_brief(self):
        self.active.draft().refine = None
        self.chat.schedule_save()
        if self.active.run and self.active.run.team and self.active.run.team.brief:
            self.control_team(self.active.run.team.revision, "dismiss", [], None)
        self.head_changed.emit()

    def current_proposal(self, number: int | None):
        if number is None:
            return None
        return self.dispatch_edits.get(self.active.run_id, {}).get(number)

    def sync_team(self):
        team = self.active.run.team if self.active.run else None
        free = self.active.free_mode
        self.sidebar.modes.button(0 if free else 1).setChecked(True)
        self.view.composer.set_team(free, team)
        view = self.view
        empty = not view.welcome.isHidden()
        view.welcome.set_free(free)
        view.scene_host.setVisible(empty and not free)
        view.hint.setVisible(empty and not free)
        view.guide.setVisible(empty and free)
        if not free:
            if self._patch:
                self.cancel_patch()
            return
        if empty and self.guide_keys != tuple(self.models.backends):
            self.guide_keys = tuple(self.models.backends)
            view.guide.examples(
                [self.models.backends[k].label for k in self.models.usable_backends()]
            )
        if team:
            view.pill.setText(QCoreApplication.translate("TeamActions", "Free Collaboration"))
            if view.board_mode.isChecked():
                self.refresh_board()
            elif self._patch:
                self.cancel_patch()
            self.sync_card(team)
        elif self._patch:
            self.cancel_patch()

    def keep_edits(self):
        card = self.view.thread.dispatch_card
        if card and isValid(card):
            for index, n in enumerate(card.numbers):
                try:
                    self.dispatch_edits.setdefault(card.owner, {})[n] = card.editors.widget(
                        index
                    ).value()
                except ValueError:
                    continue

    def sync_card(self, team):
        proposed = [w for w in team.work if w.phase == "proposed"]
        numbers = [w.number for w in proposed]
        ref = self.active.draft().refine
        if ref and ref not in numbers:
            self.active.draft().refine = None
            ref = None
        if ref:
            self.view.composer.team_progress.setText(
                QCoreApplication.translate(
                    "TeamActions",
                    "Discussing #{} with the lead · write down what to adjust",
                ).format(ref)
            )
            self.view.composer.team_progress.show()
            self.view.composer.dismiss_brief.show()
            self.view.composer.input.setPlaceholderText(
                QCoreApplication.translate(
                    "TeamActions", "How should the lead adjust this assignment?"
                )
            )
        card = self.view.thread.dispatch_card
        if card and (card.numbers != numbers or card.owner != self.active.run_id):
            self.keep_edits()
            self.view.thread.box.removeWidget(card)
            card.hide()
            card.deleteLater()
            self.view.thread.dispatch_card = card = None
        if not proposed:
            self.dispatch_edits.pop(self.active.run_id, None)
            return
        if card is None:
            choices = {k: b for k, b in self.models.backends.items() if k != "offline"}
            if not choices:
                view = self.view
                view.set_error(
                    QCoreApplication.translate(
                        "TeamActions", "Add a CLI under Local Agents first"
                    )
                )
                return
            saved = self.dispatch_edits.get(self.active.run_id, {})
            card = DispatchCard(proposed, choices, saved)
            card.owner = self.active.run_id
            card.approve.connect(self.approve_assignments)
            card.cancel.connect(self.drop_assignment)
            card.refine.connect(self.discuss)
            self.view.thread.dispatch_card = card
            self.view.thread.box.addWidget(card)
            QTimer.singleShot(0, self.view.thread, self.view.thread.jump_latest)
        card.setVisible(not ref)
        card.setEnabled(
            not self.active.current and self.active.run_id not in self.active.confirming
        )

    def approve_assignments(self, edits):
        owner = self.active.run_id
        if (
            not self.active.run
            or not self.active.run.team
            or owner in self.active.confirming
            or self.active.current
        ):
            return
        card = self.view.thread.dispatch_card
        card.setEnabled(False)
        self.active.confirming.add(owner)
        request = self.requests.bridge.approve_team(owner, self.active.run.team.revision, edits)

        def done(ok, result):
            self.active.confirming.discard(owner)
            if self.active.run_id == owner:
                self.poll_requested.emit()
                self.chat.sync_busy()
                if not ok:
                    if card is self.view.thread.dispatch_card:
                        card.fail(str(result))
                    else:
                        self.view.set_error(str(result))
            elif not ok:
                self.history.notify_session(
                    owner,
                    QT_TRANSLATE_NOOP("TeamActions", "The assignment did not start"),
                    context="TeamActions",
                )
            self.history.refresh_sessions()

        self.requests.watch(request, done)

    def refresh_board(self):
        run = self.active.run
        if run and run.team:
            pending = self.active.current_pending
            stage = stage_label(pending.stage) if pending else ""
            self.team_board.set_run(run, self.models.target_label(run.job.controller), stage)
        if self._patch and not self._patch_current(self._patch.target):
            self.cancel_patch()

    def show_proposal(self, owner, number):
        if owner != self.active.run_id:
            return
        self.board_requested.emit(False)
        if self.active.draft().refine:
            self.dismiss_brief()
        card = self.view.thread.dispatch_card
        if card and number in card.numbers:
            card.choices.setCurrentIndex(card.numbers.index(number))
            self.view.thread.jump_latest()

    def verify(self, owner, head, text):
        run = self.active.run
        if not run or owner != run.id or not run.team or run.team.head != head:
            return
        self.board_requested.emit(False)
        self.chat.enqueue(
            Turn(kind="team", text=text, selection=self.models.selection(), verify_head=head)
        )

    def reassign(self, owner, revision, item, author):
        if owner != self.active.run_id:
            return
        backends = self.models.usable_backends()
        if not backends:
            self.team_board.status.setText(
                QCoreApplication.translate("TeamBoard", "Add an available local agent first")
            )
            return
        target = self.models.pick_target(
            backends, item.author if author else item.reviewer, retry=True
        )
        if (
            target
            and owner == self.active.run_id
            and self.active.run
            and self.active.run.team
            and self.active.run.team.revision == revision
        ):
            role = "author" if author else "reviewer"
            self.control_team(
                revision, role, [item.number], self.team_board, target, owner=owner
            )

    def cancel_patch(self) -> None:
        pending = self._patch
        self._patch = None
        if pending is not None:
            self.requests.cancel(pending.request_id)
        self.team_board.set_patch_loading(None)

    @staticmethod
    def _work_commit(run: Run | None, number: int) -> str | None:
        if not run or not run.team:
            return None
        item = next((w for w in run.team.work if w.number == number), None)
        return item.commit if item else None

    def _patch_current(
        self, target: tuple[str, int, str], *, check_store: bool = False
    ) -> bool:
        run_id, number, commit = target
        if (
            not commit
            or run_id != self.active.run_id
            or self.team_board.selected_patch() != target
            or self._work_commit(self.active.run, number) != commit
        ):
            return False
        if not check_store:
            return True
        try:
            if self.store.trashed(run_id):
                return False
            if self.store.serial(run_id) != self.active.serial:
                if self._work_commit(self.store.get(run_id), number) != commit:
                    self.poll_requested.emit()
                    return False
        except Exception:
            return False
        return True

    def request_patch(self, owner, item):
        if not item or not item.commit:
            return
        target = (owner, item.number, item.commit)
        if not self._patch_current(target, check_store=True):
            return
        self.cancel_patch()
        board = self.team_board
        request = self.requests.bridge.team_patch(owner, item.number, item.commit)
        pending = PatchRequest(request, owner, item.number, item.commit)
        self._patch = pending
        board.set_patch_loading(target)

        def loaded(ok, result):
            if self._patch != pending:
                return
            self._patch = None
            board.set_patch_loading(None)
            if self._patch_current(pending.target, check_store=True):
                board.show_patch(item, ok, result)

        self.requests.watch(request, loaded)

    def board_action(self, owner, revision, action, number):
        if owner == self.active.run_id:
            self.control_team(revision, action, [number], self.team_board, owner=owner)

    def drop_assignment(self, number):
        if not self.active.run or not self.active.run.team:
            return
        self.control_team(self.active.run.team.revision, "shelve", [number], None)

    def control_team(self, revision, action, numbers, dialog, target=None, *, owner: str = ""):
        owner = owner or (dialog.key if dialog else self.active.run_id)
        if (
            not owner
            or owner != self.active.run_id
            or not self.active.run
            or not self.active.run.team
            or self.active.run.team.revision != revision
        ):
            return
        request = self.requests.bridge.team_action(owner, revision, action, numbers, target)

        def result(ok, payload):
            if owner == self.active.run_id:
                self.poll_requested.emit()
                if dialog and isValid(dialog) and dialog.isVisible():
                    self.refresh_board()
                    if not ok:
                        QMessageBox.warning(
                            dialog,
                            QCoreApplication.translate(
                                "TeamActions", "The action did not finish"
                            ),
                            str(payload),
                        )
                elif not ok:
                    self.window.statusBar().showMessage(str(payload), 6000)
            elif not ok:
                self.history.notify_session(
                    owner,
                    QT_TRANSLATE_NOOP("TeamActions", "The action did not finish"),
                    context="TeamActions",
                )
            self.history.refresh_sessions()

        self.requests.watch(request, result)
