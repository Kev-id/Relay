"""按后端类型分派请求的 Providers。"""

import asyncio
from pathlib import Path

from .base import Backend, RelayError, Target, unavailable
from .cli import cli


class Providers:
    def __init__(self, backends: dict[str, Backend]):
        self.backends = backends

    def resolve(self, target: Target) -> Backend:
        backend = self.backends.get(target.provider)
        if not backend:
            raise RelayError(
                f"找不到 Agent「{target.provider}」，请在模型列表重新选择 CLI。旧 API 模型可通过 OpenCode 接入"
            )
        if error := unavailable(backend):
            raise RelayError(error)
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
            raise RelayError("执行前请先绑定项目")
        if folder is not None:
            folder = await asyncio.to_thread(folder.resolve)
            if not folder.is_dir() or folder == folder.parent:
                raise RelayError("项目目录不可用，请重新选择工作区")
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
            raise RelayError(f"{backend.label} 响应超时，已停止此步") from exc
        except OSError as exc:
            detail = (
                "磁盘空间不足"
                if getattr(exc, "winerror", None) == 112
                else "请检查程序和工作目录"
            )
            raise RelayError(f"无法运行 {backend.label}，{detail}") from exc
        except (KeyError, TypeError, IndexError, ValueError) as exc:
            raise RelayError(f"{backend.label} 的输出格式异常，请检查 CLI 版本") from exc
