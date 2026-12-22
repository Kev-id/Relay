"""按任务图调度。只有显式依赖可以传递上游内容和已写入的文件版本。"""

import asyncio
from collections.abc import Callable

from ...providers import Providers
from ..sessions.models import Run
from .node import NodeMixin
from .reply import Reply
from .runner import RunnerMixin
from .supervisor import SupervisorMixin


class Pipeline(RunnerMixin, NodeMixin, SupervisorMixin):
    def __init__(
        self,
        run: Run,
        providers: Providers,
        save: Callable,
        pool: asyncio.Semaphore,
        lock: asyncio.Lock | None = None,
    ):
        self.run, self.providers, self.save, self.pool = run, providers, save, pool
        self.lock = lock or asyncio.Lock()
        self.flow = run.job.flow
        self.supervised = bool(run.job.controller)
        self.wake = asyncio.Event()
        self.reply: Reply | None = None
        self.events: list[str] = []
        self.stop_reason = ""
        self.capped_logged = False
