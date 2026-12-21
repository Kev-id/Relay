"""每个会话有一个在途请求和一条 FIFO。只有成功回调能自动推进队列。"""

import time
from collections.abc import Callable
from dataclasses import dataclass, field

from pydantic import BaseModel, Field
from PySide6.QtCore import QTimer

from ... import config
from ...core.state import ChatLine
from ...core.turn import Selection, Turn
from ..session.queue_editor import QueueEditor


class Draft(BaseModel):
    text: str = ""
    refine: int | None = None
    choice: Selection | None = None

    queue: list[Turn] = Field(default_factory=list)


@dataclass
class Pending:
    request: int
    label: str
    turn: Turn | None = None
    started: float = field(default_factory=time.time)
    stage: str = ""
    preview: str = ""


class Outbox:
    def _init_outbox(self):
        self.creating_key = ""
        self.drafts: dict[str, Draft] = {}
        self.pending: dict[str, Pending] = {}
        self.paused: set[str] = set()
        self.errors: dict[str, str] = {}
        for key, value in config.load_drafts().items():
            try:
                draft = Draft.model_validate(value)
            except ValueError:
                continue
            draft.queue = [turn for turn in draft.queue if turn.kind != "begin"]
            self.drafts[key] = draft
            if draft.queue:
                self.paused.add(key)
        self.save_timer = QTimer(self)
        self.save_timer.setSingleShot(True)
        self.save_timer.setInterval(500)
        self.save_timer.timeout.connect(self.save_drafts)
        self.bridge.progress.connect(self._progress)
        self.bridge.preview.connect(self._preview)

    @property
    def draft_key(self):
        return self.run_id or ("new:free:" if self.free_mode else "new:") + str(
            self.project or ""
        )

    def _draft(self, owner=None):
        key = self.draft_key if owner is None else owner
        if key not in self.drafts:
            self.drafts[key] = Draft()
        return self.drafts[key]

    def remember_text(self):
        self._draft().text = self.composer.input.toPlainText()
        self.save_timer.start()

    def save_drafts(self):
        self.save_timer.stop()
        values = {
            k: d.model_dump(mode="json")
            for k, d in self.drafts.items()
            if d.text or d.queue or d.choice or d.refine
        }
        try:
            config.save_drafts(values)
        except OSError:
            self.statusBar().showMessage("无法保存本地草稿，关闭前请复制未发内容", 5000)

    def selection(self):
        if not self.run:
            choice = self._draft().choice
            return Selection(
                target=self.default_target(),
                project=str(self.project or ""),
                files=choice.files if choice else (),
            )
        choice = self._draft().choice
        if self.run.draft and choice and choice.project == self.run.job.project:
            return choice
        return Selection.from_run(self.run)

    def stage_choice(self, **changes):
        self._draft().choice = self.selection().model_copy(update=changes, deep=True)
        self.update_services()
        self.save_timer.start()

    @property
    def current(self):
        pending = self.pending.get(self.run_id)
        return pending.request if pending else 0

    def _progress(self, request, stage):
        for owner, pending in self.pending.items():
            if pending.request == request:
                pending.stage = stage
                if owner == self.run_id:
                    self._sync_busy()
                break

    def _preview(self, request: int, text: str):
        for owner, pending in self.pending.items():
            if request != pending.request or text == pending.preview:
                continue
            first = not pending.preview
            pending.preview = text
            if first:
                pending.stage = "正在接收回答"
            if owner == self.run_id:
                if first:
                    self._sync_busy()
                else:
                    self.thread.preview(text)
            break

    def _sync_busy(self):
        pending = self.pending.get(self.run_id)
        draft = self._draft()
        preparing = self.creating_key == self.draft_key
        self.composer.progress.cancel_button.setEnabled(not preparing)
        if preparing:
            self.composer.set_busy(True, "正在创建会话")
        elif pending:
            status = "  ·  ".join(filter(None, (pending.label, pending.stage)))
            self.composer.set_busy(True, status, started=pending.started)
        else:
            self.composer.set_busy(False)
        self.thread.set_busy(bool(pending or draft.queue))
        self.thread.preview(pending.preview if pending else "")
        items = draft.queue[1:] if preparing else draft.queue
        self.composer.queue.show_items(items, self.draft_key in self.paused)
        if self.run and self.run.draft and not self.session_view.run_head.isHidden():
            self.session_view.pill.setText(
                "处理中" if pending else ("方案" if self.run.job.flow else "对话")
            )
        self.sync_team()
        if self.run_id in self.errors:
            self.session_view.set_error(self.errors[self.run_id])

    def enqueue(self, turn: Turn):
        if len(turn.text) > 8000:
            self.statusBar().showMessage("单次最多发送 8000 个字符，长内容可作为附件", 5000)
            return
        if turn.text and not turn.verify_head and not turn.brief:
            self.composer.input.clear()
        snapshot = turn.model_copy(deep=True)
        target = snapshot.selection.target
        if target and not target.model and target.provider in self.backends:
            target.model = self.backends[target.provider].model
        self._draft().queue.append(snapshot)
        self.advance(self.draft_key)
        self._sync_busy()
        self.save_timer.start()

    def advance(self, owner):
        draft = self._draft(owner)
        if owner in self.pending or owner in self.paused or not draft.queue:
            return
        if owner.startswith("new:"):
            if owner == self.draft_key and not self.creating:
                self.create_session()
            return
        turn = draft.queue.pop(0)
        if turn.kind == "template":
            request = self.bridge.edit_plan(owner, turn.flow)
            label = "更新方案"
        else:
            request = self.bridge.submit_turn(owner, turn)
            label = self.target_label(turn.selection.target)
        self.track(request, label, owner=owner, turn=turn)

    def withdraw(self, turn):
        draft = self._draft()
        # 菜单展开期间队列可能已前进，不允许按旧行号撤回另一条消息。
        index = next((i for i, item in enumerate(draft.queue) if item is turn), None)
        if index is None:
            return
        draft.queue.pop(index)
        if not draft.queue:
            self.paused.discard(self.draft_key)
        if turn.text and not self.composer.input.toPlainText():
            self.composer.set_text(turn.text)
            self.composer.focus()
        self._sync_busy()
        self.save_timer.start()
        self.refresh_sessions()

    def pause_queue(self):
        if self._draft().queue:
            self.paused.add(self.draft_key)
            self._sync_busy()
            self.refresh_sessions()

    def edit_queue(self):
        owner = self.draft_key
        draft = self._draft(owner)
        if not draft.queue or self.creating_key == owner:
            return
        original = list(draft.queue)
        in_flight = owner in self.pending
        self.pause_queue()
        editor = QueueEditor(original, self, backends=self.backends)
        accepted = editor.exec() == editor.DialogCode.Accepted
        turns, resume = editor.turns, editor.resume
        editor.deleteLater()
        if not accepted or self.draft_key != owner:
            return
        # 编辑期间在途请求可能失败并插回队首。只能替换用户确实看见过的部分。
        offset = len(draft.queue) - len(original)
        if offset < 0 or any(
            item is not draft.queue[offset + i] for i, item in enumerate(original)
        ):
            self.statusBar().showMessage("队列已变化，请重新打开编辑", 4000)
            return
        draft.queue[offset:] = turns
        failed = offset > 0 or (in_flight and owner in self.errors)
        if not draft.queue or (resume and not failed):
            self.resume_queue()
            return
        if failed:
            self.statusBar().showMessage("上一条发送失败，修改已保存。请先核对队首消息。", 6000)
        self._sync_busy()
        self.refresh_sessions()
        self.save_timer.start()

    def resume_queue(self):
        self.paused.discard(self.draft_key)
        self.advance(self.draft_key)
        self._sync_busy()
        self.refresh_sessions()
        self.save_timer.start()

    def finish_pending(self, owner, ok, *, cancelled=False):
        pending = self.pending.pop(owner, None)
        draft = self._draft(owner)
        if not ok:
            if pending and (turn := pending.turn) and turn.text:
                if (
                    draft.queue
                    and not cancelled
                    and turn.kind in {"consult", "plan", "message", "team"}
                ):
                    draft.queue.insert(0, turn)
                elif not draft.text:
                    draft.text = turn.text
                    if owner == self.run_id:
                        self.composer.set_text(turn.text)
                elif not cancelled and turn.kind in {"consult", "plan", "message", "team"}:
                    draft.queue.insert(0, turn)
            if draft.queue:
                self.paused.add(owner)
        if ok:
            self.advance(owner)
        self.save_timer.start()
        if owner == self.run_id:
            self._sync_busy()

    def track(
        self,
        request: int,
        label: str,
        *,
        owner=None,
        turn: Turn | None = None,
        then: Callable | None = None,
    ):
        owner = owner or self.run_id
        pending = Pending(request, label, turn)
        if turn:
            pending.stage = {
                "consult": "正在请求",
                "team": "总控正在查看项目",
                "plan": "生成方案",
                "message": "发送中",
                "begin": "启动中",
            }.get(turn.kind, "")
        self.pending[owner] = pending
        self.errors.pop(owner, None)
        if self.run_id == owner:
            self.session_view.error_bar.hide()
            if turn and turn.text and len(turn.text) <= 8000 and self.run:
                preview = self.run.model_copy()
                line = ChatLine(role="user", text=turn.text)
                preview.chat = [*preview.chat, line]
                preview.job = preview.job.model_copy(
                    update={"question": preview.job.question or turn.text}
                )
                self.thread.set_run(preview)
                self.session_view.set_run(preview, label)
                self.update_services()
            self._sync_busy()
        self.refresh_sessions()

        def finished(ok, result):
            if not ok:
                self.errors[owner] = str(result)
            self.finish_pending(owner, ok)
            self.refresh_sessions()
            if self.run_id != owner:
                if turn and owner not in self.pending:
                    self.notify_session(owner, "回复已就绪" if ok else "发送失败")
                return
            self.serial = -1
            self.poll()
            if not ok:
                self.session_view.set_error(str(result))
                return
            if then:
                then()

        self.requests[request] = finished
