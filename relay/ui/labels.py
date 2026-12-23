"""Translate display labels from stable session codes without changing stored data."""

from PySide6.QtCore import QT_TRANSLATE_NOOP, QCoreApplication

from ..application.diagnostics import fault_text
from ..core.team.models import Work
from ..core.turn import TurnStage
from ..errors import Fault
from ..providers import Backend
from ..providers import unavailable as cli_unavailable

SUPERVISION_LABELS = {
    "milestone": QT_TRANSLATE_NOOP("labels", "At key milestones"),
    "adaptive": QT_TRANSLATE_NOOP("labels", "After each batch"),
    "manual": QT_TRANSLATE_NOOP("labels", "Only when I message"),
}

PHASES = {
    "proposed": QT_TRANSLATE_NOOP("labels", "Awaiting approval"),
    "working": QT_TRANSLATE_NOOP("labels", "Developing"),
    "reviewing": QT_TRANSLATE_NOOP("labels", "Reviewing"),
    "merging": QT_TRANSLATE_NOOP("labels", "Integrating"),
    "paused": QT_TRANSLATE_NOOP("labels", "Paused"),
    "blocked": QT_TRANSLATE_NOOP("labels", "Needs attention"),
    "changes": QT_TRANSLATE_NOOP("labels", "Changes requested"),
    "done": QT_TRANSLATE_NOOP("labels", "Merged"),
    "shelved": QT_TRANSLATE_NOOP("labels", "Shelved"),
    "delivered": QT_TRANSLATE_NOOP("labels", "Delivered"),
}
ANALYZING = QT_TRANSLATE_NOOP("labels", "Analyzing")


TURN_LABELS = {
    "consult": QT_TRANSLATE_NOOP("labels", "Chat"),
    "team": QT_TRANSLATE_NOOP("labels", "Free collaboration"),
    "plan": QT_TRANSLATE_NOOP("labels", "Generate plan"),
    "begin": QT_TRANSLATE_NOOP("labels", "Run workflow"),
    "message": QT_TRANSLATE_NOOP("labels", "Follow-up"),
    "template": QT_TRANSLATE_NOOP("labels", "Apply template"),
}


def turn_label(kind: str) -> str:
    return QCoreApplication.translate("labels", TURN_LABELS[kind])


def work_label(item: Work) -> str:
    analyzing = item.spec.mode == "read" and item.phase == "working"
    return QCoreApplication.translate("labels", ANALYZING if analyzing else PHASES[item.phase])


STAGES = {
    TurnStage.CONTEXT: QT_TRANSLATE_NOOP("TurnStage", "Preparing the context"),
    TurnStage.PLANNING: QT_TRANSLATE_NOOP("TurnStage", "Waiting for the plan"),
    TurnStage.VALIDATING: QT_TRANSLATE_NOOP("TurnStage", "Validating the plan"),
    TurnStage.WAITING: QT_TRANSLATE_NOOP("TurnStage", "Waiting for the response"),
    TurnStage.POLISHING: QT_TRANSLATE_NOOP("TurnStage", "Polishing the reply"),
    TurnStage.HANDOFF: QT_TRANSLATE_NOOP("TurnStage", "Handed to the lead agent"),
    TurnStage.LEAD_REPLY: QT_TRANSLATE_NOOP("TurnStage", "Waiting for the lead agent to reply"),
    TurnStage.BRIEF: QT_TRANSLATE_NOOP("TurnStage", "The lead is refining the assignment"),
    TurnStage.THINKING: QT_TRANSLATE_NOOP("TurnStage", "The lead is thinking"),
    TurnStage.RECEIVING: QT_TRANSLATE_NOOP("TurnStage", "Receiving answer"),
}

INITIAL_STAGES = {
    "consult": QT_TRANSLATE_NOOP("labels", "Requesting"),
    "team": QT_TRANSLATE_NOOP("labels", "The lead is reading the project"),
    "plan": QT_TRANSLATE_NOOP("labels", "Generating plan"),
    "message": QT_TRANSLATE_NOOP("labels", "Sending"),
    "begin": QT_TRANSLATE_NOOP("labels", "Starting"),
}
_INITIAL_STAGE_SOURCES = frozenset(INITIAL_STAGES.values())


def stage_label(stage: str) -> str:
    if source := STAGES.get(stage):
        return QCoreApplication.translate("TurnStage", source)
    if stage in _INITIAL_STAGE_SOURCES:
        return QCoreApplication.translate("labels", stage)
    return stage


def unavailable(backend: Backend) -> str:
    """Keep CLI detection in the provider and localize the reason only for display."""
    if cli_unavailable(backend):
        return fault_text(Fault.MISSING_CLI, backend.label)
    return ""


def catalog_source(source: str) -> str:
    """Localize model catalog source hints at the presentation boundary."""
    return QCoreApplication.translate("ModelCatalog", source) if source else ""
