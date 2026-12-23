"""Typed application failures. Plain CLI diagnostics are opaque and stay verbatim."""

from enum import Enum


def QT_TRANSLATE_NOOP(_context: str, text: str) -> str:
    """Marker recognized by pyside6-lupdate without importing PySide6."""
    return text


class Fault(Enum):
    """Names identify failures. Values are English source strings for Qt translation."""

    QUOTA = QT_TRANSLATE_NOOP(
        "RelayError", "{} has used up its quota. Wait for a reset or switch models."
    )
    UNKNOWN_AGENT = QT_TRANSLATE_NOOP(
        "RelayError",
        "Agent “{}” was not found. Select a CLI again. Older API models can be accessed through OpenCode.",
    )
    MISSING_CLI = QT_TRANSLATE_NOOP("RelayError", "Could not find the {} executable")
    BIND_PROJECT = QT_TRANSLATE_NOOP("RelayError", "Bind a project before executing")
    INVALID_PROJECT = QT_TRANSLATE_NOOP(
        "RelayError", "Project folder unavailable. Choose another workspace."
    )
    TIMEOUT = QT_TRANSLATE_NOOP("RelayError", "{} timed out. This step was stopped.")
    BAD_RESPONSE = QT_TRANSLATE_NOOP(
        "RelayError", "Unexpected output from {}. Check the CLI version."
    )
    EMPTY_RESPONSE = QT_TRANSLATE_NOOP("RelayError", "The model returned no usable text")
    LONG_RESPONSE = QT_TRANSLATE_NOOP(
        "RelayError", "The response exceeds 120,000 characters. Narrow the task."
    )
    GEMINI_FAILED = QT_TRANSLATE_NOOP(
        "RelayError", "Gemini CLI returned an error. Check sign-in and permissions."
    )
    UNSUPPORTED_CLI = QT_TRANSLATE_NOOP("RelayError", "Unsupported CLI agent")
    EXIT_CODE = QT_TRANSLATE_NOOP(
        "RelayError", "{} exited with code {}. Check sign-in, permissions and CLI version."
    )
    TOO_MANY_FILES = QT_TRANSLATE_NOOP("RelayError", "Select up to 32 attachments")
    BIND_WORKSPACE = QT_TRANSLATE_NOOP("RelayError", "Bind a workspace first")
    MISSING_FILE = QT_TRANSLATE_NOOP("RelayError", "Attachment not found · {}")
    WORKSPACE_CHANGED = QT_TRANSLATE_NOOP(
        "RelayError",
        "Workspace changed. Withdraw the message and check its attachments before resending.",
    )
    WORKSPACE_UNAVAILABLE = QT_TRANSLATE_NOOP(
        "RelayError", "Workspace folder missing or inaccessible"
    )
    NODE_LIMIT = QT_TRANSLATE_NOOP("RelayError", "Use at most {} nodes. Simplify the workflow.")
    NO_SOURCE = QT_TRANSLATE_NOOP("RelayError", "No session to reuse")
    SESSION_MISSING = QT_TRANSLATE_NOOP(
        "RelayError", "Session missing. It may have been deleted."
    )
    NOT_EDITABLE = QT_TRANSLATE_NOOP(
        "RelayError", "Free collaboration and deleted sessions cannot be edited as workflows"
    )
    PLAN_LOCKED = QT_TRANSLATE_NOOP(
        "RelayError", "The session has started. Ask the lead agent to adjust the plan."
    )
    NODES_STARTED = QT_TRANSLATE_NOOP(
        "RelayError", "Some nodes have started. Direct editing is no longer available."
    )
    ALREADY_STARTED = QT_TRANSLATE_NOOP("RelayError", "This session has already started")
    INVALID_WORKFLOW = QT_TRANSLATE_NOOP(
        "RelayError", "Cannot launch a workflow in free collaboration or a deleted session"
    )
    NO_PLAN = QT_TRANSLATE_NOOP("RelayError", "Generate or select a plan before running")
    NO_WORKSPACE = QT_TRANSLATE_NOOP("RelayError", "Bind a workspace before running")
    NO_PLANNER = QT_TRANSLATE_NOOP("RelayError", "Choose a lead agent to generate a plan")
    STALE_REPLY = QT_TRANSLATE_NOOP(
        "RelayError", "Session changed or deleted. The earlier reply was discarded."
    )
    NO_LEAD = QT_TRANSLATE_NOOP("RelayError", "Choose a lead agent to chat")
    RUNNING = QT_TRANSLATE_NOOP("RelayError", "The task is already running")
    RUN_LIMIT = QT_TRANSLATE_NOOP(
        "RelayError", "Three tasks are running. Wait for one to finish."
    )
    PROJECT_BUSY = QT_TRANSLATE_NOOP(
        "RelayError", "A task is running in this project. Stop it or wait for it to finish."
    )
    REPLY_PENDING = QT_TRANSLATE_NOOP(
        "RelayError", "The previous lead agent reply is still in progress"
    )
    RUN_MISSING = QT_TRANSLATE_NOOP("RelayError", "Run missing. It may have been deleted.")
    LEGACY_CHAT = QT_TRANSLATE_NOOP(
        "RelayError", "Start a new task to chat. Legacy tasks do not support chat."
    )
    NO_CHAT = QT_TRANSLATE_NOOP(
        "RelayError", "This run has no lead agent. Choose one when starting a new task."
    )
    WAKE_LIMIT = QT_TRANSLATE_NOOP(
        "RelayError", "Lead agent wake limit of {} reached. Start a new task to continue."
    )
    TEXT_LENGTH = QT_TRANSLATE_NOOP("RelayError", "Enter 1 to 8,000 characters")
    CANNOT_SEND = QT_TRANSLATE_NOOP(
        "RelayError", "Messages cannot be sent in the current state"
    )
    CANNOT_RETRY = QT_TRANSLATE_NOOP(
        "RelayError", "Switch models only for a failed or stopped workflow"
    )
    COMMAND_TOO_LONG = QT_TRANSLATE_NOOP(
        "RelayError",
        "Context exceeds the Windows command-line limit. Shorten upstream output or choose an agent that supports stdin.",
    )
    INVALID_EVENT = QT_TRANSLATE_NOOP("RelayError", "{} returned an invalid event")
    CLI_FAILED = QT_TRANSLATE_NOOP("RelayError", "{} failed · {}")
    INCOMPLETE_STREAM = QT_TRANSLATE_NOOP(
        "RelayError", "Did not receive a completion event from {}"
    )
    DISK_FULL = QT_TRANSLATE_NOOP("RelayError", "Could not run {}: insufficient disk space")
    LAUNCH_FAILED = QT_TRANSLATE_NOOP(
        "RelayError", "Could not run {}. Check the executable and working directory."
    )
    CLI_NOT_INSTALLED = QT_TRANSLATE_NOOP(
        "RelayError", "Could not find {}. Install and sign in first."
    )
    CATALOG_TIMEOUT = QT_TRANSLATE_NOOP(
        "RelayError", "Timed out reading the {} model list. Check sign-in and network."
    )
    CATALOG_FAILED = QT_TRANSLATE_NOOP(
        "RelayError", "{} models did not succeed. Check sign-in and connection."
    )
    CODEX_CATALOG_EMPTY = QT_TRANSLATE_NOOP(
        "RelayError",
        "The local Codex model list is empty. Check disk space and sign-in. Kept the previous list.",
    )
    CATALOG_UNSUPPORTED = QT_TRANSLATE_NOOP(
        "RelayError", "This CLI supports model aliases or manually entered model IDs"
    )
    CATALOG_EMPTY = QT_TRANSLATE_NOOP(
        "RelayError", "The service returned no usable model IDs. Kept the previous list."
    )


class RelayError(Exception):
    """Only pass safe diagnostics here. Never include credentials or raw requests."""

    def __init__(self, problem: Fault | str, *values: object):
        self.fault = problem if isinstance(problem, Fault) else None
        self.values = values
        super().__init__(problem.value.format(*values) if self.fault else problem)
