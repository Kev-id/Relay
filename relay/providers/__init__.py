"""CLI Agent 接入。模型推理、工具选择与执行由 CLI 完成。"""

from .base import (
    Backend,
    QuotaExceeded,
    RelayError,
    Target,
    cli_command,
    load_backends,
    unavailable,
)
from .cli import cli_flags, parse_cli, stop_process
from .pool import Providers

__all__ = [
    "Backend",
    "Providers",
    "QuotaExceeded",
    "RelayError",
    "Target",
    "cli_command",
    "cli_flags",
    "load_backends",
    "parse_cli",
    "stop_process",
    "unavailable",
]
