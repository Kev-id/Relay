"""Route provider requests by backend type."""

import asyncio
from pathlib import Path

from ..errors import Fault
from .base import Backend, RelayError, Target, unavailable
from .cli import cli


class Providers:
    def __init__(self, backends: dict[str, Backend]):
        self.backends = backends

    def resolve(self, target: Target) -> Backend:
        backend = self.backends.get(target.provider)
        if not backend:
            raise RelayError(Fault.UNKNOWN_AGENT, target.provider)
        if unavailable(backend):
            raise RelayError(Fault.MISSING_CLI, backend.label)
        return backend

    async def ask(
        self,
        target: Target,
        system: str,
        user: str,
        *,
        folder: Path | None = None,
        writable: bool = False,
        seconds: int = 240,
        log=None,
        usage=None,
        preview=None,
    ) -> str:
        backend = self.resolve(target)
        if writable and folder is None:
            raise RelayError(Fault.BIND_PROJECT)
        if folder is not None:
            folder = await asyncio.to_thread(folder.resolve)
            if not folder.is_dir() or folder == folder.parent:
                raise RelayError(Fault.INVALID_PROJECT)
        try:
            async with asyncio.timeout(seconds):
                return await cli(
                    backend.kind,
                    target.model or backend.model,
                    target.prompt_for(system),
                    user,
                    folder=folder,
                    writable=writable,
                    log=log,
                    usage=usage,
                    reasoning=target.reasoning,
                    preview=preview,
                )
        except TimeoutError as exc:
            raise RelayError(Fault.TIMEOUT, backend.label) from exc
        except OSError as exc:
            fault = (
                Fault.DISK_FULL
                if getattr(exc, "winerror", None) == 112
                else Fault.LAUNCH_FAILED
            )
            raise RelayError(fault, backend.label) from exc
        except (KeyError, TypeError, IndexError, ValueError) as exc:
            raise RelayError(Fault.BAD_RESPONSE, backend.label) from exc
