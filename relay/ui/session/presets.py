"""模板读写界面共用校验和覆盖确认。"""

from pathlib import Path

from PySide6.QtWidgets import QMessageBox

from ... import config
from ...core.blueprint import Blueprint
from ...core.state import MAX_NODES


def read_flow(path: Path) -> Blueprint:
    with path.open("rb") as source:
        raw = source.read(1024 * 1024 + 1)
    if len(raw) > 1024 * 1024:
        raise ValueError("流程文件过大，请选择不超过 1 MB 的 JSON")
    flow = Blueprint.model_validate_json(raw.decode("utf-8-sig"))
    if len(flow.nodes) > MAX_NODES:
        raise ValueError(f"当前版本支持最多 {MAX_NODES} 个节点")
    return flow


def save_template(parent, flow: Blueprint) -> bool:
    try:
        if config.preset_exists(flow.name):
            reply = QMessageBox.question(
                parent,
                "覆盖已有模板",
                f"要用当前流程替换「{flow.name}」吗？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return False
        config.save_preset(flow)
    except (OSError, ValueError) as exc:
        QMessageBox.warning(parent, "保存模板失败", str(exc))
        return False
    return True
