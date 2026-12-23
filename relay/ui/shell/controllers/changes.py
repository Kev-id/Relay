"""Controller managing async Git/worktree inspection and inline diff requests."""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QObject, Signal

from ....application.requests import Requests
from ....core.team.changes import WorkspaceChanges
from ...changes import ChangesView
from ..active import ActiveSession


@dataclass(frozen=True)
class _InspectToken:
    request_id: int
    run_id: str
    project: str


@dataclass(frozen=True)
class _DiffToken:
    request_id: int
    run_id: str
    project: str
    file_path: str
    commit: str
    base: str


class ChangesController(QObject):
    """Owns ChangesView async lifecycle, cancelling stale worktree/diff requests."""

    open_project_requested = Signal()
    open_board_requested = Signal()
    open_file_requested = Signal(str)
    revert_file_requested = Signal(str)
    team_action_requested = Signal(int, str, list)

    def __init__(
        self,
        active: ActiveSession,
        requests: Requests,
        view: ChangesView,
        parent: QObject | None = None,
    ):
        super().__init__(parent)
        self.active = active
        self.requests = requests
        self.view = view
        self._visible = False
        self._inspect: _InspectToken | None = None
        self._diff: _DiffToken | None = None

        view.refresh_requested.connect(self.refresh)
        view.diff_requested.connect(self.request_diff)
        view.action_requested.connect(self.team_action_requested.emit)
        view.open_board_requested.connect(self.open_board_requested.emit)
        view.open_project_requested.connect(self.open_project_requested.emit)
        view.open_file_requested.connect(self.open_file_requested.emit)
        view.revert_file_requested.connect(self.revert_file_requested.emit)

    def _current_project(self) -> str:
        if self.active.project:
            return str(self.active.project)
        if self.active.run and self.active.run.job.project:
            return self.active.run.job.project
        return ""

    def set_visible(self, on: bool) -> None:
        if self._visible == on:
            if on:
                self.refresh()
            return
        self._visible = on
        if not on:
            self.cancel_pending()
            return
        self.refresh()

    def cancel_pending(self) -> None:
        inspect_req = self._inspect
        self._inspect = None
        if inspect_req is not None:
            self.requests.cancel(inspect_req.request_id)

        diff_req = self._diff
        self._diff = None
        if diff_req is not None:
            self.requests.cancel(diff_req.request_id)

    def reset(self) -> None:
        """Cancel in-flight requests and clear view state on session/project switch."""
        self.cancel_pending()
        self.view.clear()
        if self._visible:
            self.refresh()

    def refresh(self) -> None:
        self.cancel_pending()
        run = self.active.run
        run_id = self.active.run_id
        project = self._current_project()
        request_id = self.requests.bridge.inspect_changes(project or None, run)
        token = _InspectToken(request_id=request_id, run_id=run_id, project=project)
        self._inspect = token
        self.view.set_loading(True)

        def done(ok: bool, payload: object) -> None:
            if self._inspect != token:
                return
            self._inspect = None
            if (
                not self._visible
                or self.active.run_id != token.run_id
                or self._current_project() != token.project
            ):
                return
            if not ok:
                self.view.set_error(str(payload))
                return
            if not isinstance(payload, WorkspaceChanges):
                return
            current_run = self.active.run
            revision = current_run.team.revision if current_run and current_run.team else -1
            applied = {c.path for c in current_run.applied} if current_run else set()
            can_revert = bool(
                current_run and applied and current_run.status not in {"running", "waiting"}
            )
            has_team = bool(current_run and current_run.team)
            self.view.set_changes(
                payload,
                revision=revision,
                applied_paths=applied,
                can_revert=can_revert,
                has_team=has_team,
            )

        self.requests.watch(request_id, done)

    def request_diff(self, file_path: str, commit: str, base: str) -> None:
        diff_req = self._diff
        self._diff = None
        if diff_req is not None:
            self.requests.cancel(diff_req.request_id)

        project = self._current_project()
        if not project:
            self.view.set_diff(file_path, commit, "")
            return
        run_id = self.active.run_id
        request_id = self.requests.bridge.file_diff(
            project,
            file_path=file_path,
            commit=commit or None,
            base=base or None,
        )
        token = _DiffToken(
            request_id=request_id,
            run_id=run_id,
            project=project,
            file_path=file_path,
            commit=commit,
            base=base,
        )
        self._diff = token
        self.view.set_diff_loading(file_path, commit)

        def loaded(ok: bool, payload: object) -> None:
            if self._diff != token:
                return
            self._diff = None
            if (
                not self._visible
                or self.active.run_id != token.run_id
                or self._current_project() != token.project
            ):
                return
            if not ok:
                self.view.set_diff_error(str(payload))
                return
            self.view.set_diff(token.file_path, token.commit, str(payload or ""))

        self.requests.watch(request_id, loaded)
