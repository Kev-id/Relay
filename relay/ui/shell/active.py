"""Shared identity and draft of the selected session. Widgets live in their controllers."""

from pathlib import Path

from ... import config
from ...application.outbox import Draft, Outbox, Pending
from ...core.sessions.models import Run


class ActiveSession:
    def __init__(self, settings: dict, outbox: Outbox):
        self.settings = settings
        self.outbox = outbox
        self.free_mode = settings.get("mode", "free") == "free"
        self.project: Path | None = None
        self.confirming: set[str] = set()
        self.select(None)

    def select(self, run: Run | None) -> None:
        self.run = run
        self.run_id = run.id if run else ""
        self.serial = run.saved_serial if run else -1
        self.selected = ""

    def remember(self, key: str, value: object) -> None:
        self.settings[key] = value
        try:
            config.save_state(self.settings)
        except OSError:
            pass

    @property
    def draft_key(self) -> str:
        return self.run_id or ("new:free:" if self.free_mode else "new:") + str(
            self.project or ""
        )

    def draft(self, owner: str | None = None) -> Draft:
        return self.outbox.draft(self.draft_key if owner is None else owner)

    @property
    def creating(self) -> int:
        return self.outbox.creating.get(self.draft_key, 0)

    @property
    def current_pending(self) -> Pending | None:
        return self.outbox.pending.get(self.run_id)

    @property
    def current(self) -> int:
        pending = self.current_pending
        return pending.request if pending else 0
