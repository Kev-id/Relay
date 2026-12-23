import pytest
from PySide6.QtWidgets import QMessageBox

from relay import config
from relay.core.blueprint import presets
from relay.providers import Backend, Target
from relay.ui.node import BlueprintDialog
from relay.ui.session.library import TemplateLibrary
from relay.ui.session.presets import read_flow
from relay.ui.session.review import ReviewDialog
from relay.ui.settings.role import PERSPECTIVES


@pytest.fixture()
def team():
    return {
        "local": Backend(label="Local", kind="codex"),
        "peer": Backend(label="Peer", kind="claude"),
    }


def test_review_recipe_respects_roles_and_depth_and_saves_only_the_plan(app, data_dir, team):
    chair = Target(provider="local", model="primary", reasoning="high")
    review = ReviewDialog(team, chair)
    review.members[0].role.setCurrentText("Counterexamples")
    review.members[1].role.setEditText("根据附件检查参考文献")
    assert review.members[1].depth.isEnabled()
    review.remember.setChecked(True)
    review.accept()
    assert "name" in review.summary.text() and not config.list_presets()
    review.name.setText("Academic review")
    review.accept()
    flow = config.list_presets()[0]
    assert flow.name == "Academic review"
    assert flow.nodes[0].target.reasoning == "high"
    assert flow.nodes[0].target.instruction == PERSPECTIVES["Counterexamples"]
    assert flow.nodes[2].target == flow.nodes[0].target
    assert flow.nodes[3].target.instruction == "根据附件检查参考文献"
    assert flow.nodes[-1].target == chair
    assert read_flow(config.preset_dir() / "Academic review.json") == flow
    assert set(flow.model_dump()) == {"name", "nodes", "parallel"}


def test_template_library_filter_load_and_delete(app, data_dir, team, monkeypatch):
    flows = presets("local", "peer", "local")
    saved = flows[1].model_copy(update={"name": "试验模板"})
    config.save_preset(saved)
    dialog = TemplateLibrary(flows, team, team)
    dialog.show()
    dialog.search.setText("试验")
    assert dialog.list.count() == 1
    assert dialog.use.isEnabled() and not dialog.remove.isHidden()
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.No)
    dialog.remove.click()
    assert config.list_presets() == [saved]
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Yes)
    dialog.remove.click()
    assert not config.list_presets()
    dialog.search.setText("不存在的模板")
    assert not dialog.use.isEnabled() and dialog.list.count() == 0
    dialog.search.setText("开发与评审")
    assert dialog.list.count() == 1
    assert dialog.remove.isHidden()
    dialog.use.click()
    assert dialog.flow == flows[2]


def test_conditional_response_round_survives_editing(app, data_dir, team):
    dialog = ReviewDialog(team, Target(provider="local"))
    assert not dialog.respond.isChecked()
    dialog.respond.setChecked(True)
    assert "0–2" in dialog.summary.text()
    dialog.cross.setChecked(False)
    assert not dialog.respond.isEnabled()
    dialog.cross.setChecked(True)
    dialog.count.setCurrentIndex(2)
    assert not dialog.respond.isEnabled()
    dialog.count.setCurrentIndex(0)
    dialog.accept()
    assert len(dialog.flow.nodes) == 7
    editor = BlueprintDialog(dialog.flow, team)
    editor.select_node("response_1")
    assert editor.f_trigger.currentData() == "review_2"
    assert editor._build(silent=True) == dialog.flow
    editor.close()


def test_unavailable_member_prevents_loading_but_not_editing(app, data_dir, team):
    dialog = TemplateLibrary(presets("local", "missing", "local"), team, team)
    dialog.search.setText("并行研讨")
    assert not dialog.use.isEnabled()
    assert dialog.edit.isEnabled() and "missing" in dialog.reason.text()
    dialog.close()


def test_editor_preserves_each_members_custom_role(app, data_dir, team):
    flow = presets("local", "peer", "local")[1]
    dialog = BlueprintDialog(flow, team)
    dialog.depth.setCurrentIndex(3)
    dialog.role.setEditText("做可复现实验")
    dialog.select_node("b")
    assert dialog.depth.isEnabled()
    dialog.role.setCurrentText("Independent review")
    dialog.select_node("a")
    assert dialog.role.value() == "做可复现实验" and dialog.depth.currentData() == "high"
    assert dialog._build().nodes[1].target.instruction == PERSPECTIVES["Independent review"]
    dialog.close()


def test_colliding_windows_filenames_cannot_overwrite_another_template(data_dir):
    flow = presets("local", "peer")[1]
    first = flow.model_copy(update={"name": "a/b"})
    config.save_preset(first)
    with pytest.raises(ValueError, match="conflicts"):
        config.save_preset(flow.model_copy(update={"name": "a:b"}))
    assert not config.delete_preset("a:b")
    assert config.list_presets() == [first]


def test_import_validates_size_before_parsing(tmp_path):
    path = tmp_path / "large.json"
    path.write_bytes(b" " * (1024 * 1024 + 1))
    with pytest.raises(ValueError, match="1 MB"):
        read_flow(path)
