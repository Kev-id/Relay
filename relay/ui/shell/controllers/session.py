"""会话动作：新建会话、首条消息发送、出方案、编辑方案、开始运行与附件。"""

from pathlib import Path

from PySide6.QtCore import QCoreApplication, QObject, Signal
from PySide6.QtWidgets import QMainWindow, QMessageBox

from .... import prompts
from ....application.requests import Requests
from ....core.sessions.models import Job
from ....core.turn import Turn
from ...files import FilePicker
from ...node import BlueprintDialog
from ..active import ActiveSession
from ..session_view import SessionView
from .chat import ChatController
from .history import HistoryController
from .models import ModelController
from .team import TeamController
from .workspace import WorkspaceController


class SessionController(QObject):
    activation_requested = Signal(object)
    board_requested = Signal(bool)

    def __init__(
        self,
        window: QMainWindow,
        active: ActiveSession,
        requests: Requests,
        view: SessionView,
        models: ModelController,
        history: HistoryController,
        chat: ChatController,
        workspace: WorkspaceController,
        team: TeamController,
    ):
        super().__init__(window)
        self.window = window
        self.active = active
        self.requests = requests
        self.view = view
        self.models = models
        self.history = history
        self.chat = chat
        self.workspace = workspace
        self.team = team

    def new_session(self, goal: str = ""):
        if isinstance(goal, str) and goal.strip():
            self.create_session(goal)
            return
        # 未发送内容之前不生成空的数据库记录。
        if not self.active.run:
            self.view.composer.focus()
            return
        self.activation_requested.emit(None)

    def fork_session(self):
        if self.active.run and not self.active.current:
            request = self.requests.bridge.fork(self.active.run_id)
            owner = self.active.run_id

            def done(ok, result):
                if self.active.run_id == owner:
                    self._started(ok, result)
                self.history.refresh_sessions()

            self.requests.watch(request, done)

    def new_session_in(self, path: Path, goal: str = ""):
        self.create_session(goal, str(path))

    def create_session(self, goal: str = "", project: str | None = None, *, then=None):
        if self.active.creating:
            return
        root = project if project is not None else str(self.active.project or "")
        target = self.models.default_target()
        request = (
            self.requests.bridge.session(root, target, free=True)
            if self.active.free_mode
            else self.requests.bridge.session(root, target)
        )
        key = self.active.draft_key
        self.active.outbox.creating[key] = request
        from_home = not self.active.run and project is None
        self.chat.sync_busy()

        def created(ok, payload):
            self.active.outbox.creating.pop(key)
            if from_home and ok:
                # 创建数据库记录也有延迟。这段时间继续收到的输入全部随原会话迁移。
                draft = self.active.outbox.promote(key, payload.id)
                if draft.choice:
                    draft.choice = draft.choice.model_copy(
                        update={"target": self.models.default_target()}
                    )
                if self.active.draft_key == key:
                    self.history.reset_filter()
                    self.activation_requested.emit(payload)
                    if goal:
                        self.send_text(goal)
                    if then:
                        then()
                self.chat.advance(payload.id)
                self.chat.schedule_save()
            elif from_home and not ok:
                self.active.outbox.creation_failed(key)
                self.chat.schedule_save()
                if key == self.active.draft_key:
                    self.view.composer.set_text(self.active.draft().text)
                    self.chat.sync_busy()
                    self._session_ready(False, payload, goal)
                else:
                    self.window.statusBar().showMessage(str(payload), 5000)
            elif key == self.active.draft_key:
                self.chat.sync_busy()
                self._session_ready(ok, payload, goal)
                if ok and then:
                    then()
            self.history.refresh_sessions()

        self.requests.watch(request, created)

    def _session_ready(self, ok: bool, payload, goal: str):
        if not ok:
            QMessageBox.warning(
                self.window,
                QCoreApplication.translate("SessionActions", "Could not create the session"),
                str(payload),
            )
            return
        initial = self.view.composer.input.toPlainText() if not self.active.run else ""
        self.history.reset_filter()
        key = self.active.draft_key
        self.activation_requested.emit(payload)
        if initial:
            self.active.outbox.discard(key)
        self.view.composer.set_text(goal or initial)
        if goal:
            self.send_text(goal)

    def send_text(self, text: str):
        if not text.strip() or not self.models.ready_to_send():
            return
        if self.active.run and not self.active.run.job.flow and not self.active.run.draft:
            return
        if self.active.free_mode:
            self.chat.enqueue(
                Turn(
                    kind="team",
                    text=text,
                    selection=self.models.selection(),
                    refine=self.active.draft().refine,
                    proposal=self.team.current_proposal(self.active.draft().refine),
                )
            )
            return
        try:
            prompts.remember(text)
            self.view.composer.input.set_history(prompts.history()[::-1])
        except OSError:
            self.window.statusBar().showMessage(
                QCoreApplication.translate(
                    "SessionActions", "Input history could not be saved. Sending anyway"
                ),
                5000,
            )
        pending = self.active.current_pending
        launching = pending and pending.turn and pending.turn.kind == "begin"
        kind = (
            "message"
            if launching or (self.active.run and not self.active.run.draft)
            else "consult"
        )
        self.chat.enqueue(Turn(kind=kind, text=text, selection=self.models.selection()))

    def request_plan(self):
        if self.active.free_mode:
            self.team.delegate()
            return
        if not self.models.ready_to_send():
            return
        prompt = self.view.composer.input.toPlainText().strip()
        if (
            not prompt
            and not (self.active.run and self.active.run.job.question)
            and not self.active.current
        ):
            self.window.statusBar().showMessage(
                QCoreApplication.translate(
                    "SessionActions", "Describe the task first, or pick a template"
                ),
                5000,
            )
            self.view.composer.focus()
            return
        if not self.active.run or self.active.run.draft:
            self.chat.enqueue(Turn(kind="plan", text=prompt, selection=self.models.selection()))

    def begin_run(self):
        if (
            self.active.current
            or self.active.draft().queue
            or not self.active.run
            or not self.active.run.draft
            or not self.active.run.job.flow
        ):
            return
        text = self.view.composer.input.toPlainText().strip()
        if not text and not self.active.run.job.question:
            self.window.statusBar().showMessage(
                QCoreApplication.translate(
                    "SessionActions", "Fill in the task in the input box before starting"
                ),
                5000,
            )
            self.view.composer.focus()
            return
        if not self.active.project and any(
            n.mode != "read" for n in self.active.run.job.flow.nodes
        ):
            self.workspace.choose_workspace(then=self.begin_run)
            return
        self.board_requested.emit(False)
        self.chat.enqueue(Turn(kind="begin", text=text, selection=self.models.selection()))

    def edit_plan(self, node_id: str = ""):
        if not isinstance(node_id, str):
            node_id = ""
        if not self.active.run or not self.active.run.draft or not self.active.run.job.flow:
            return
        if self.active.current:
            return
        snapshot = self.active.run
        version = snapshot.plan_version
        dialog = BlueprintDialog(snapshot.job.flow, self.models.backends, self.window)
        if node_id:
            dialog.select_node(node_id)
        accepted = dialog.exec() == BlueprintDialog.DialogCode.Accepted
        flow = dialog.blueprint
        dialog.deleteLater()
        if (
            not accepted
            or flow is None
            or self.active.run is not snapshot
            or self.active.run_id != snapshot.id
            or self.active.run.plan_version != version
            or not self.active.run.draft
            or self.active.current
        ):
            return
        request = self.requests.bridge.edit_plan(snapshot.id, flow, version=version)
        self.chat.track(
            request,
            QCoreApplication.translate("SessionActions", "Updating plan"),
            owner=snapshot.id,
            then=lambda: self.board_requested.emit(False),
        )

    def pick_files(self):
        if self.active.run and not self.active.run.draft:
            return
        if not self.active.project:
            self.workspace.choose_workspace(then=self.pick_files)
            return
        chosen = list(self.models.selection().files)
        dialog = FilePicker(self.active.project, list(chosen), self.window)
        accepted = dialog.exec() == FilePicker.DialogCode.Accepted
        dialog.deleteLater()
        if not accepted:
            return
        picked = dialog.selection()
        if chosen == picked:
            return

        self.models.choose_files(picked)

    def start_job(self, job: Job):
        request = self.requests.bridge.start(job)
        self.requests.watch(request, self._started)

    def _started(self, ok: bool, payload):
        if not ok:
            QMessageBox.warning(
                self.window,
                QCoreApplication.translate("SessionActions", "Could not start the task"),
                str(payload),
            )
            return
        self.activation_requested.emit(payload)
