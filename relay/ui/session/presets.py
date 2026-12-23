"""模板读写界面共用校验和覆盖确认。"""

from pathlib import Path

from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QMessageBox

from ... import config
from ...core.blueprint import Blueprint
from ...core.sessions.models import MAX_NODES


def read_flow(path: Path) -> Blueprint:
    with path.open("rb") as source:
        raw = source.read(1024 * 1024 + 1)
    if len(raw) > 1024 * 1024:
        raise ValueError(
            QCoreApplication.translate(
                "presets", "The flow file is too large; choose a JSON of 1 MB or less"
            )
        )
    flow = Blueprint.model_validate_json(raw.decode("utf-8-sig"))
    if len(flow.nodes) > MAX_NODES:
        raise ValueError(
            QCoreApplication.translate(
                "presets", "This version supports at most {} nodes"
            ).format(MAX_NODES)
        )
    return flow


def save_template(parent, flow: Blueprint) -> bool:
    try:
        if config.preset_exists(flow.name):
            reply = QMessageBox.question(
                parent,
                QCoreApplication.translate("presets", "Overwrite template"),
                QCoreApplication.translate(
                    "presets", 'Replace "{}" with the current flow?'
                ).format(flow.name),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return False
        config.save_preset(flow)
    except (OSError, ValueError) as exc:
        QMessageBox.warning(
            parent,
            QCoreApplication.translate("presets", "Could not save the template"),
            QCoreApplication.translate("presets", str(exc)),
        )
        return False
    return True
