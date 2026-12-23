"""Render structured failures at the desktop boundary without parsing diagnostic text."""

from PySide6.QtCore import QCoreApplication

from ..errors import Fault, RelayError


def fault_text(fault: Fault, *values: object) -> str:
    return QCoreApplication.translate("RelayError", fault.value).format(*values)


def describe_error(exc: BaseException) -> str:
    if isinstance(exc, RelayError) and exc.fault is not None:
        return fault_text(exc.fault, *exc.values)
    return str(exc)
