"""会话草稿和发送队列。只处理内存状态，由界面负责发请求、定时保存和刷新。"""

import time
from dataclasses import dataclass, field

from pydantic import BaseModel, Field

from ..core.turn import Selection, Turn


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
    """每个会话最多一个在途请求。首页创建完成后，草稿整体移交给新会话。"""

    def __init__(self):
        self._drafts: dict[str, Draft] = {}
        self.creating: dict[str, int] = {}
        self.pending: dict[str, Pending] = {}
        self.paused: set[str] = set()
        self.errors: dict[str, str] = {}

    @classmethod
    def restore(cls, values: dict) -> "Outbox":
        outbox = cls()
        for key, value in values.items():
            try:
                draft = Draft.model_validate(value)
            except ValueError:
                continue
            # 开始运行必须由用户重新确认。恢复普通消息也不能自动调用 CLI。
            draft.queue = [turn for turn in draft.queue if turn.kind != "begin"]
            outbox._drafts[key] = draft
            if draft.queue:
                outbox.paused.add(key)
        return outbox

    def snapshot(self) -> dict:
        return {
            key: draft.model_dump(mode="json")
            for key, draft in self._drafts.items()
            if draft.text or draft.queue or draft.choice or draft.refine is not None
        }

    def draft(self, owner: str) -> Draft:
        if owner not in self._drafts:
            self._drafts[owner] = Draft()
        return self._drafts[owner]

    def promote(self, key: str, run_id: str) -> Draft:
        draft = self._drafts.pop(key)
        self._drafts[run_id] = draft
        if key in self.paused:
            self.paused.remove(key)
            self.paused.add(run_id)
        return draft

    def creation_failed(self, owner: str) -> None:
        draft = self.draft(owner)
        if len(draft.queue) == 1 and not draft.text and draft.queue[0].text:
            draft.text = draft.queue.pop().text
            self.paused.discard(owner)
        elif draft.queue:
            self.paused.add(owner)

    def move_text(self, source: str, destination: str) -> None:
        """首次绑定项目只转移输入文字。另一个项目的附件或排队请求仍归原草稿。"""
        original = self._drafts.get(source)
        if original and original.text and not self.draft(destination).text:
            self.draft(destination).text, original.text = original.text, ""

    def archive(self, owner: str) -> None:
        self.errors.pop(owner, None)
        if owner in self._drafts and self._drafts[owner].queue:
            self.paused.add(owner)

    def discard(self, owner: str) -> None:
        self._drafts.pop(owner, None)
        self.errors.pop(owner, None)
        self.paused.discard(owner)

    def enqueue(self, owner: str, turn: Turn, default_model: str = "") -> None:
        snapshot = turn.model_copy(deep=True)
        target = snapshot.selection.target
        if target and not target.model:
            target.model = default_model
        self.draft(owner).queue.append(snapshot)

    def ready(self, owner: str) -> bool:
        return (
            owner not in self.pending
            and owner not in self.paused
            and bool(self.draft(owner).queue)
        )

    def withdraw(self, owner: str, turn: Turn) -> bool:
        # 菜单展开期间队列可能已前进。两条内容相同的消息也必须按对象区分。
        queue = self.draft(owner).queue
        for index, item in enumerate(queue):
            if item is turn:
                queue.pop(index)
                if not queue:
                    self.paused.discard(owner)
                return True
        return False

    def replace_queue(self, owner: str, original: list[Turn], turns: list[Turn]) -> bool:
        """仅替换编辑器打开时看到的队尾，保留期间发送失败后退回的队首。"""
        queue = self.draft(owner).queue
        offset = len(queue) - len(original)
        if offset < 0 or any(item is not queue[offset + i] for i, item in enumerate(original)):
            return False
        queue[offset:] = turns
        if not queue:
            self.paused.discard(owner)
        return True

    def track(self, owner: str, request: Pending) -> None:
        self.pending[owner] = request
        self.errors.pop(owner, None)

    def finish(
        self, owner: str, request: int, *, ok: bool, error: str = "", cancelled: bool = False
    ) -> bool:
        """丢弃旧回执。失败时保护新草稿并暂停后续消息，取消的请求不重新入队。"""
        pending = self.pending.get(owner)
        if pending is None or pending.request != request:
            return False
        del self.pending[owner]
        if ok:
            return True

        if error:
            self.errors[owner] = error
        draft = self.draft(owner)
        turn = pending.turn
        if turn and turn.text:
            retryable = not cancelled and turn.kind in {"consult", "plan", "message", "team"}
            if retryable and (draft.queue or draft.text):
                draft.queue.insert(0, turn)
            elif not draft.text:
                draft.text = turn.text
        if draft.queue:
            self.paused.add(owner)
        return True
