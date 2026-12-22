"""模型目录查询、缓存隔离与文档附件入口。"""

import asyncio
import json

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLabel

from relay import config
from relay.core.review import review_flow
from relay.model_catalog import catalogue, parse_agy, refresh_models
from relay.providers import Backend, Target
from relay.ui.node.editor import BlueprintDialog
from relay.ui.session.review import ReviewDialog
from relay.ui.settings.models import ModelsDialog
from relay.ui.settings.picker import ModelPicker
from tests.core.test_documents import NAME, sample_word

from .test_conversation import session


def test_model_menu_survives_native_service_popup(window, app, monkeypatch):
    monkeypatch.setattr("relay.ui.settings.quick_picker.unavailable", lambda _: "")
    window.models.backends["deepseek"] = Backend(
        label="DeepSeek",
        kind="opencode",
    )
    window.composer.model.click()
    QTest.qWait(185)
    menu = window.models.quick_menu
    scope = menu.scope
    view = scope.view()
    QTest.mouseClick(scope, Qt.MouseButton.LeftButton)
    QTest.qWait(180)
    assert view.isVisible()
    index = scope.model().index(scope.findData("deepseek"), 0)
    pos = view.visualRect(index).center()
    QTest.mouseMove(view.viewport(), pos)
    QTest.qWait(60)
    QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=pos)
    app.processEvents()
    assert menu.isVisible() and scope.currentData() == "deepseek"
    assert menu.choices.count() > 1
    row = menu.choices.visualItemRect(menu.choices.item(1))
    QTest.mouseClick(menu.choices.viewport(), Qt.MouseButton.LeftButton, pos=row.center())
    assert window.models.default_target().provider == "deepseek"
    assert window.models.default_target().model == "deepseek/deepseek-flash"
    assert not window.bridge.turns


def test_codex_cache_shared_by_all_pickers_and_hidden_models_are_filtered(
    window, data_dir, monkeypatch
):
    monkeypatch.setenv("CODEX_HOME", str(data_dir))
    monkeypatch.setattr("relay.ui.settings.quick_picker.unavailable", lambda _: "")
    cache = data_dir / "models_cache.json"
    cache.write_text(
        json.dumps(
            {
                "models": [
                    {"slug": "local-fast", "visibility": "list"},
                    {"slug": "internal", "visibility": "hide"},
                    {"slug": "local-deep", "visibility": "list"},
                    {"slug": "local-deep", "visibility": "list"},
                ]
            }
        )
    )
    model = Target(provider="codex")
    services = window.models.backends
    window.models.open_model_picker()
    menu = window.models.quick_menu
    menu.scope.setCurrentIndex(menu.scope.findData("codex"))
    visible = [menu.choices.item(i).text() for i in range(menu.choices.count())]
    assert any("local-fast" in text for text in visible)
    assert not any("internal" in text for text in visible)
    menu.hide()
    review = ReviewDialog(services, model)
    edit = BlueprintDialog(review_flow([model, model], model), services)
    retry = ModelPicker(services, model)
    settings = ModelsDialog(services)
    for field in [review.members[0].model, edit.f_model, retry.model, settings.model]:
        assert field.findText("local-deep") >= 0
        assert field.findText("internal") == -1
    assert review.members[0].target().model == ""
    review.members[0].model.setCurrentText("local-fast")
    assert review.members[0].target().model == "local-fast"
    assert asyncio.run(refresh_models(services["codex"])) == ["local-fast", "local-deep"]
    cache.write_bytes(b"")
    assert catalogue(services["codex"])[0] == ["local-fast", "local-deep"]
    for widget in [review, edit, retry, settings]:
        widget.close()


def test_opencode_list_reused_after_restart(app, data_dir, monkeypatch):
    from relay.model_catalog import parse_opencode

    dialog = ModelsDialog({})
    dialog._add()
    received = []
    dialog.models_requested.connect(received.append)
    dialog._fetch_models()
    assert received[0].kind == "opencode"

    async def fake(kind):
        return parse_opencode("deepseek/model-a\nother/model-b\nlog line\ndeepseek/model-a")

    monkeypatch.setattr("relay.model_catalog._cli_models", fake)
    names = asyncio.run(refresh_models(received[0]))
    dialog.show_models(names)
    assert not dialog.model.currentText()
    assert catalogue(received[0])[0] == ["deepseek/model-a", "other/model-b"]
    dialog.close()


def test_agy_refresh_and_failure_do_not_clear_saved_list(window, data_dir, monkeypatch):
    assert parse_agy("IDs\n - gemini-3.8-flash-low\n  claude-opus-4-6-thinking") == [
        "gemini-3.8-flash-low",
        "claude-opus-4-6-thinking",
    ]
    backend = Backend(kind="agy", label="AGY")

    async def fake(kind):
        return ["gemini-custom"]

    monkeypatch.setattr("relay.model_catalog._cli_models", fake)
    assert asyncio.run(refresh_models(backend)) == ["gemini-custom"]
    assert catalogue(backend)[0] == ["gemini-custom"]
    assert config.cached_models("agy") == ["gemini-custom"]


def test_readonly_word_preview_attaches_to_draft_and_updates_run_preview(window, tmp_path, app):
    run = session(window, tmp_path)
    model = Target(provider="codex")
    run.job.flow = review_flow([model, model], model)
    window.show_run(run)
    card = window.thread.plan_card
    card.inspect.click()
    assert not card.preview.isHidden()
    data = sample_word()
    (tmp_path / NAME).write_bytes(data)
    window.workspace.open_file(NAME)
    editor = window.workspace.editors[tmp_path / NAME]
    assert editor.edit.isReadOnly() and not editor.save_button.isEnabled()
    assert "交通流量" in editor.edit.toPlainText()
    editor.attach.click()
    app.processEvents()
    assert window.models.selection().files == (NAME,)
    assert (tmp_path / NAME).read_bytes() == data
    assert any(NAME in item.text() for item in card.preview.findChildren(QLabel))
    assert not window.bridge.turns


def test_home_scenarios_use_selected_agent_model_and_depth(window, monkeypatch):
    monkeypatch.setattr("relay.providers.base.cli_command", lambda _: ["stub"])
    window.models.backends["oc"] = Backend(label="OpenCode", kind="opencode")
    selected = Target(provider="oc", model="deepseek/demo", reasoning="high")
    window.models.choose_target(selected)
    flows = window.templates.builtin_flows()
    for flow in flows:
        for node in flow.nodes:
            if node.target.provider == "oc":
                assert node.target.model == "deepseek/demo" and node.target.reasoning == "high"
    assert flows[0].nodes[0].target == selected


def test_non_previewable_attachment_still_routes_to_native_agent(window, tmp_path, app):
    session(window, tmp_path)
    (tmp_path / "photo.bin").write_bytes(b"\0\1")
    window.workspace.open_file("photo.bin")
    editor = window.workspace.editors[tmp_path / "photo.bin"]
    assert editor.edit.isReadOnly() and not editor.attach.isHidden()
    editor.attach.click()
    app.processEvents()
    assert window.models.selection().files == ("photo.bin",)


def test_agent_alias_can_be_removed_without_touching_old_api_config(app, data_dir, monkeypatch):
    monkeypatch.setattr("relay.ui.settings.models.ROOT", data_dir)
    legacy = data_dir / "models.local.toml"
    legacy.write_text('[old]\nkind="chat"\n', encoding="utf-8")
    dialog = ModelsDialog({"codex": Backend(kind="codex", label="Codex")})
    dialog._add()
    dialog.label.setText("Review")
    dialog.model.setCurrentText("deepseek/test")
    dialog._add()
    dialog.list.setCurrentRow(1)
    assert dialog.model.currentText() == "deepseek/test"
    dialog._remove()
    assert dialog.current == "agent2"
    dialog._save()
    assert set(dialog.result_backends()) == {"codex", "agent2"}
    assert legacy.read_text(encoding="utf-8") == '[old]\nkind="chat"\n'
    dialog.close()
