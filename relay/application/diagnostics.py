"""Render structured failures at the desktop boundary without parsing diagnostic text."""

from PySide6.QtCore import QT_TRANSLATE_NOOP, QCoreApplication

from ..errors import Fault, RelayError

MESSAGES = {
    Fault.QUOTA: QT_TRANSLATE_NOOP(
        "RelayError", "{} has used up its quota. Wait for a reset or switch models."
    ),
    Fault.UNKNOWN_AGENT: QT_TRANSLATE_NOOP(
        "RelayError",
        "Agent “{}” was not found. Select a CLI again. Older API models can be accessed through OpenCode.",
    ),
    Fault.MISSING_CLI: QT_TRANSLATE_NOOP("RelayError", "Could not find the {} executable"),
    Fault.BIND_PROJECT: QT_TRANSLATE_NOOP("RelayError", "Bind a project before executing"),
    Fault.INVALID_PROJECT: QT_TRANSLATE_NOOP(
        "RelayError", "Project folder unavailable. Choose another workspace."
    ),
    Fault.TIMEOUT: QT_TRANSLATE_NOOP("RelayError", "{} timed out. This step was stopped."),
    Fault.BAD_RESPONSE: QT_TRANSLATE_NOOP(
        "RelayError", "Unexpected output from {}. Check the CLI version."
    ),
    Fault.EMPTY_RESPONSE: QT_TRANSLATE_NOOP("RelayError", "The model returned no usable text"),
    Fault.LONG_RESPONSE: QT_TRANSLATE_NOOP(
        "RelayError", "The response exceeds 120,000 characters. Narrow the task."
    ),
    Fault.GEMINI_FAILED: QT_TRANSLATE_NOOP(
        "RelayError", "Gemini CLI returned an error. Check sign-in and permissions."
    ),
    Fault.UNSUPPORTED_CLI: QT_TRANSLATE_NOOP("RelayError", "Unsupported CLI agent"),
    Fault.EXIT_CODE: QT_TRANSLATE_NOOP(
        "RelayError", "{} exited with code {}. Check sign-in, permissions and CLI version."
    ),
    Fault.TOO_MANY_FILES: QT_TRANSLATE_NOOP("RelayError", "Select up to 32 attachments"),
    Fault.BIND_WORKSPACE: QT_TRANSLATE_NOOP("RelayError", "Bind a workspace first"),
    Fault.MISSING_FILE: QT_TRANSLATE_NOOP("RelayError", "Attachment not found · {}"),
    Fault.WORKSPACE_CHANGED: QT_TRANSLATE_NOOP(
        "RelayError",
        "Workspace changed. Withdraw the message and check its attachments before resending.",
    ),
    Fault.WORKSPACE_UNAVAILABLE: QT_TRANSLATE_NOOP(
        "RelayError", "Workspace folder missing or inaccessible"
    ),
    Fault.NODE_LIMIT: QT_TRANSLATE_NOOP(
        "RelayError", "Use at most {} nodes. Simplify the workflow."
    ),
    Fault.NO_SOURCE: QT_TRANSLATE_NOOP("RelayError", "No session to reuse"),
    Fault.SESSION_MISSING: QT_TRANSLATE_NOOP(
        "RelayError", "Session missing. It may have been deleted."
    ),
    Fault.NOT_EDITABLE: QT_TRANSLATE_NOOP(
        "RelayError", "Free collaboration and deleted sessions cannot be edited as workflows"
    ),
    Fault.PLAN_LOCKED: QT_TRANSLATE_NOOP(
        "RelayError", "The session has started. Ask the lead agent to adjust the plan."
    ),
    Fault.NODES_STARTED: QT_TRANSLATE_NOOP(
        "RelayError", "Some nodes have started. Direct editing is no longer available."
    ),
    Fault.ALREADY_STARTED: QT_TRANSLATE_NOOP("RelayError", "This session has already started"),
    Fault.INVALID_WORKFLOW: QT_TRANSLATE_NOOP(
        "RelayError", "Cannot launch a workflow in free collaboration or a deleted session"
    ),
    Fault.NO_PLAN: QT_TRANSLATE_NOOP("RelayError", "Generate or select a plan before running"),
    Fault.NO_WORKSPACE: QT_TRANSLATE_NOOP("RelayError", "Bind a workspace before running"),
    Fault.NO_PLANNER: QT_TRANSLATE_NOOP("RelayError", "Choose a lead agent to generate a plan"),
    Fault.STALE_REPLY: QT_TRANSLATE_NOOP(
        "RelayError", "Session changed or deleted. The earlier reply was discarded."
    ),
    Fault.NO_LEAD: QT_TRANSLATE_NOOP("RelayError", "Choose a lead agent to chat"),
    Fault.RUNNING: QT_TRANSLATE_NOOP("RelayError", "The task is already running"),
    Fault.RUN_LIMIT: QT_TRANSLATE_NOOP(
        "RelayError", "Three tasks are running. Wait for one to finish."
    ),
    Fault.PROJECT_BUSY: QT_TRANSLATE_NOOP(
        "RelayError", "A task is running in this project. Stop it or wait for it to finish."
    ),
    Fault.REPLY_PENDING: QT_TRANSLATE_NOOP(
        "RelayError", "The previous lead agent reply is still in progress"
    ),
    Fault.RUN_MISSING: QT_TRANSLATE_NOOP(
        "RelayError", "Run missing. It may have been deleted."
    ),
    Fault.LEGACY_CHAT: QT_TRANSLATE_NOOP(
        "RelayError", "Start a new task to chat. Legacy tasks do not support chat."
    ),
    Fault.NO_CHAT: QT_TRANSLATE_NOOP(
        "RelayError", "This run has no lead agent. Choose one when starting a new task."
    ),
    Fault.WAKE_LIMIT: QT_TRANSLATE_NOOP(
        "RelayError", "Lead agent wake limit of {} reached. Start a new task to continue."
    ),
    Fault.TEXT_LENGTH: QT_TRANSLATE_NOOP("RelayError", "Enter 1 to 8,000 characters"),
    Fault.CANNOT_SEND: QT_TRANSLATE_NOOP(
        "RelayError", "Messages cannot be sent in the current state"
    ),
    Fault.CANNOT_RETRY: QT_TRANSLATE_NOOP(
        "RelayError", "Switch models only for a failed or stopped workflow"
    ),
}


def fault_text(fault: Fault, *values: object) -> str:
    source = MESSAGES[fault]
    return QCoreApplication.translate("RelayError", source).format(*values)


def describe_error(exc: BaseException) -> str:
    if isinstance(exc, RelayError) and exc.fault is not None:
        return fault_text(exc.fault, *exc.values)
    return str(exc)
