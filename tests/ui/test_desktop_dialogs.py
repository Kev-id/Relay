import pytest
from PySide6.QtCore import Qt

from relay.core.blueprint import presets
from relay.providers import Backend, Target
from relay.ui.node import BlueprintDialog
from relay.ui.settings import ModelPicker, ModelsDialog, SettingsDialog, describe_error


def test_model_picker_returns_model_and_reasoning(app, data_dir):
    picker = ModelPicker(
        {"codex": Backend(label="Codex", kind="codex")},
        Target(provider="codex", model="gpt-5.2-codex", reasoning="medium"),
    )
    assert picker.model.currentText() == "gpt-5.2-codex"
    assert picker.reasoning.currentData() == "medium"
    picker.model.setCurrentText("gpt-5.3-codex")
    picker.reasoning.setCurrentIndex(picker.reasoning.findData("high"))
    target = picker.target()
    assert target is not None
    assert target.model == "gpt-5.3-codex"
    assert target.reasoning == "high"
    picker.close()


def test_model_picker_does_not_fabricate_models(app, data_dir, monkeypatch):
    monkeypatch.setenv("CODEX_HOME", str(data_dir))
    picker = ModelPicker({"codex": Backend(label="Codex", kind="codex")})
    items = [picker.model.itemText(i) for i in range(picker.model.count())]
    assert items == ["Default"], items
    picker.close()


def test_model_picker_lists_unavailable_service(app, data_dir, monkeypatch):
    monkeypatch.setattr("relay.ui.settings.picker.unavailable", lambda _: "未安装 CLI")
    picker = ModelPicker({"agy": Backend(label="Antigravity", kind="agy")})
    assert picker.service.count() == 1
    assert "Not configured" in picker.service.itemText(0)
    assert "unavailable" in picker.status.text()
    assert "Default" in [picker.model.itemText(i) for i in range(picker.model.count())]
    picker.close()


def test_models_dialog_shows_progress_and_cancel(app, data_dir):
    dialog = ModelsDialog({"codex": Backend(label="Codex", kind="codex")})
    dialog.list.setCurrentRow(0)
    dialog._probe()
    assert dialog.progress.timer.isActive()
    assert not dialog.progress.isHidden()
    cancelled = []
    dialog.cancel_requested.connect(lambda: cancelled.append(True))
    dialog.progress.cancel.emit()
    assert cancelled
    dialog.close()


def test_blueprint_dialog_edits_node(app, data_dir):
    flow = presets("codex", "claude", "codex")[0]
    backends = {"codex": Backend(label="Codex", kind="codex")}
    dialog = BlueprintDialog(flow, backends)
    dialog.f_name.setText("项目助手 B")
    dialog.f_instruction.setPlainText("先读代码，再修改。")
    dialog._accept()
    assert dialog.blueprint is not None
    assert dialog.blueprint.nodes[0].name == "项目助手 B"
    assert "先读代码" in dialog.blueprint.nodes[0].instruction
    dialog.close()


def test_blueprint_dialog_keeps_dependencies(app, data_dir):
    flow = presets("codex", "claude", "codex")[2]
    backends = {"codex": Backend(label="Codex", kind="codex")}
    dialog = BlueprintDialog(flow, backends)
    dialog.list.setCurrentRow(1)
    for index in range(dialog.f_needs.count()):
        item = dialog.f_needs.item(index)
        keep = item.data(Qt.ItemDataRole.UserRole) == "design"
        item.setCheckState(Qt.CheckState.Checked if keep else Qt.CheckState.Unchecked)
    dialog._accept()
    assert dialog.blueprint is not None
    build = next(node for node in dialog.blueprint.nodes if node.id == "build")
    assert build.needs == ["design"]
    dialog.close()


def test_settings_dialog_saves_controller(app, data_dir, monkeypatch):
    monkeypatch.setattr("relay.ui.settings.dialog.unavailable", lambda backend: "")
    backends = {
        "codex": Backend(label="Codex", kind="codex"),
        "claude": Backend(label="Claude", kind="claude"),
    }
    dialog = SettingsDialog({"controller": "claude", "checkpoint": True}, backends)
    assert dialog.values() == {
        "reduce_motion": False,
        "checkpoint": True,
        "controller": "claude",
        "supervision": "milestone",
        "wake_limit": 24,
    }
    dialog.limit.setValue(5)
    dialog.supervision.setCurrentIndex(dialog.supervision.findData("manual"))
    assert dialog.values()["supervision"] == "manual"
    assert dialog.values()["wake_limit"] == 5
    dialog.checkpoint.setChecked(False)
    assert dialog.values()["checkpoint"] is False
    dialog.close()


def test_models_dialog_saves_local_override(app, data_dir, tmp_path, monkeypatch):
    monkeypatch.setattr("relay.ui.settings.models.ROOT", tmp_path)
    dialog = ModelsDialog({"codex": Backend(label="Codex", kind="codex")})
    dialog.model.setCurrentText("gpt-5")
    dialog._save()
    text = (tmp_path / "agents.local.toml").read_text(encoding="utf-8")
    assert "[codex]" in text and 'model = "gpt-5"' in text
    assert dialog.result_backends()["codex"].model == "gpt-5"


def test_models_dialog_adds_opencode_and_preserves_default(app, data_dir):
    dialog = ModelsDialog({"codex": Backend(label="Codex", kind="codex")})
    dialog._add()
    assert dialog.kind.currentData() == "opencode"
    dialog.show_models(["deepseek/a", "glm/b"])
    assert not dialog.model.currentText()
    assert "2 models" in dialog.state.text()
    assert not hasattr(dialog, "secret")
    dialog.close()


def test_settings_errors_are_readable():
    with pytest.raises(ValueError) as info:
        Backend(label="x", kind="codex", model="--invalid")
    text = describe_error(info.value)
    assert "Model ID" in text
    assert "errors.pydantic.dev" not in text


def test_models_dialog_rejects_bad_cli_model(app, data_dir, tmp_path, monkeypatch):
    monkeypatch.setattr("relay.ui.settings.models.ROOT", tmp_path)
    monkeypatch.setattr(
        "relay.ui.settings.models.QMessageBox.warning", lambda *args, **kwargs: None
    )
    dialog = ModelsDialog({"codex": Backend(label="Codex", kind="codex")})
    dialog._add()
    dialog.model.setCurrentText("--bad")
    dialog._save()
    assert not (tmp_path / "agents.local.toml").exists()
    dialog.close()
