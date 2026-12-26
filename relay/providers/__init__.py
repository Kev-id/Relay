"""Agent adapters that leave inference, tool selection, and execution to the CLI."""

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
