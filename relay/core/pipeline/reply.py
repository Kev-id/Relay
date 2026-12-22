"""一次用户追问的回执。只存在于后台事件循环，不写入运行快照。"""

import asyncio
from collections.abc import Callable

from ...providers import RelayError
from ..sessions.models import ChatLine
from ..turn import TurnStage


class Reply:
    def __init__(self, progress: Callable[[str], None]):
        self.progress = progress
        self.done = asyncio.Event()
        self.error = ""
        self.request: asyncio.Task | None = None
        self.line: ChatLine | None = None
        self.cancelled = False

    async def ask(self, call):
        self.progress(TurnStage.LEAD_REPLY)
        self.request = asyncio.create_task(call)
        answer = await self.request
        # 服务可能在本地停止之后才返回，不能让这份答案再修改流程。
        if self.cancelled or asyncio.current_task().cancelling():
            raise asyncio.CancelledError
        return answer

    def resolve(self, error=""):
        if not self.done.is_set():
            self.error = error
            self.done.set()

    async def wait(self):
        await self.done.wait()
        if self.error:
            raise RelayError(self.error)

    def cancel(self):
        self.cancelled = True
        if self.request and not self.request.done():
            self.request.cancel()
