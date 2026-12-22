"""Deliver each bridge result once on the Qt thread that owns the requests."""

from collections.abc import Callable

from PySide6.QtCore import QObject, Signal, Slot

from .bridge import Bridge

Callback = Callable[[bool, object], None]


class Requests(QObject):
    error = Signal(str)

    def __init__(self, bridge: Bridge, parent: QObject | None = None):
        super().__init__(parent)
        self.bridge = bridge
        self._handlers: dict[int, Callback] = {}
        bridge.finished.connect(self._finished)
        bridge.failed.connect(self._failed)

    def watch(self, request: int, callback: Callback | None = None) -> None:
        if request in self._handlers:
            raise ValueError(f"Duplicate bridge request {request}")
        self._handlers[request] = callback or self._report_error

    def _report_error(self, ok: bool, payload: object) -> None:
        if not ok:
            self.error.emit(str(payload))

    def cancel(self, request: int) -> None:
        # Forget the callback first. A cancellation can itself produce a reply.
        if self._handlers.pop(request, None) is not None:
            self.bridge.cancel(request)

    def close(self) -> None:
        self._handlers.clear()
        self.bridge.close()

    @Slot(int, str, object)
    def _finished(self, request: int, kind: str, payload: object) -> None:
        if handler := self._handlers.pop(request, None):
            handler(True, payload)

    @Slot(int, str)
    def _failed(self, request: int, message: str) -> None:
        if handler := self._handlers.pop(request, None):
            handler(False, message)
