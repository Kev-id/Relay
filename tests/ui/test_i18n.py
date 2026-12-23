"""Language preference, switching, fallback and component refresh."""

import gc

import pytest

from relay import config
from relay.i18n import manager as i18n
from relay.providers import Backend
from relay.ui.settings import SettingsDialog


@pytest.fixture()
def en(app):
    i18n.activate(app, "en")
    yield "en"
    i18n.activate(app, "en")


def test_pref_defaults_and_validation(data_dir):
    assert config.load_prefs()["language"] == "system"
    (data_dir / "prefs.json").write_text('{"language": "jp"}', encoding="utf-8")
    assert config.load_prefs()["language"] == "system"
    config.save_prefs({"language": "zh", "font_scale": 1.0, "line_height": 145})
    assert i18n.stored_pref() == "zh"


def test_resolve_explicit_codes(data_dir):
    assert i18n.resolve("zh") == "zh"
    assert i18n.resolve("en") == "en"


def test_resolve_system_follows_locale(data_dir, monkeypatch):
    monkeypatch.setattr(i18n, "_system_language", lambda: "en")
    assert i18n.resolve() == "en"
    assert i18n.resolve("") == "en"
    assert i18n.resolve("system") == "en"
    monkeypatch.setattr(i18n, "_system_language", lambda: "zh")
    assert i18n.resolve() == "zh"
    assert i18n.resolve("") == "zh"
    assert i18n.resolve("system") == "zh"


def test_resolve_rejects_unknown_explicit_code(app, data_dir, monkeypatch):
    for locale in ("en", "zh"):
        monkeypatch.setattr(i18n, "_system_language", lambda loc=locale: loc)
        with pytest.raises(ValueError, match="zh_CN"):
            i18n.resolve("zh_CN")
        with pytest.raises(ValueError, match="fr"):
            i18n.activate(app, "fr")
    # Invalid persisted prefs still normalize safely to "system".
    (data_dir / "prefs.json").write_text('{"language": "zh_CN"}', encoding="utf-8")
    assert i18n.stored_pref() == "system"
    monkeypatch.setattr(i18n, "_system_language", lambda: "en")
    assert i18n.resolve() == "en"


def test_english_ui_defaults_and_catalog_sources_localize(app, data_dir):
    from relay.model_catalog import catalogue
    from relay.ui.labels import catalog_source
    from relay.ui.node.editor import blank_draft
    from relay.ui.widgets.common import ProgressRow

    backend = Backend(label="Claude", kind="claude")
    try:
        i18n.activate(app, "en")
        row = ProgressRow()
        assert row.cancel_button.text() == "Cancel"
        assert blank_draft("n1")["instruction"] == "Describe what this node should do."
        assert catalog_source(catalogue(backend)[1]) == (
            "Preset suggestions; actual access depends on the service"
        )
        row.deleteLater()

        i18n.activate(app, "zh")
        row_zh = ProgressRow()
        assert row_zh.cancel_button.text() == "取消"
        assert blank_draft("n1")["instruction"] == "描述这个节点要完成的工作。"
        assert catalog_source(catalogue(backend)[1]) == "预设候选，实际权限以服务为准"
        row_zh.deleteLater()
    finally:
        i18n.activate(app, "en")


def test_activate_switches_language_and_notifies_components(app):
    calls = []

    class Panel:
        def retranslate(self):
            calls.append("run")

    panel = Panel()
    i18n.bind(panel)
    i18n.activate(app, "en")
    assert calls == []
    assert i18n.activate(app, "zh") == "zh"
    assert i18n.current() == "zh"
    assert calls == ["run"]
    assert i18n.activate(app, "zh") == "zh"  # idempotent
    assert calls == ["run"]
    assert i18n.activate(app, "en") == "en"
    assert calls == ["run", "run"]
    i18n.activate(app, "en")
    assert calls == ["run", "run"]


def test_activate_en_is_always_available(app):
    assert i18n.activate(app, "en") == "en"
    assert i18n._translator is None  # English is the source language


def test_missing_translation_falls_back_to_english(app, tmp_path, monkeypatch):
    monkeypatch.setattr(i18n, "TRANSLATION_DIR", tmp_path)
    assert i18n.activate(app, "zh") == "en"
    assert i18n.current() == "en"
    i18n.activate(app, "en")


def test_chinese_translation_loads(app):
    try:
        assert i18n.activate(app, "zh") == "zh"
        assert i18n._translator is not None
    finally:
        i18n.activate(app, "en")


def test_catalog_tracks_current_source_keys(tmp_path):
    from xml.etree import ElementTree

    from tools.translations import TS_FILE, extract

    def keys(path):
        return {
            (context.findtext("name"), entry.findtext("source"))
            for context in ElementTree.parse(path).iter("context")
            for entry in context.iter("message")
        }

    snapshot = tmp_path / TS_FILE.name
    extract(snapshot)
    assert keys(snapshot) == keys(TS_FILE)


def test_catalog_matches_compiled_translations(app):
    from string import Formatter
    from xml.etree import ElementTree

    from PySide6.QtCore import QTranslator

    def fields(text):
        return sorted(
            (key, spec, conversion or "")
            for _, key, spec, conversion in Formatter().parse(text)
            if key is not None
        )

    path = i18n.TRANSLATION_DIR / "relay_zh_CN.ts"
    translator = QTranslator()
    assert translator.load(str(path.with_suffix(".qm")))
    catalog = ElementTree.parse(path)
    assert catalog.find("context/message") is not None
    for context in catalog.iter("context"):
        name = context.findtext("name")
        for message in context.iter("message"):
            source = message.findtext("source")
            translation = message.find("translation")
            assert translation.get("type") is None and translation.text, (name, source)
            assert translator.translate(name, source) == translation.text, (name, source)
            assert fields(source) == fields(translation.text), (name, source)


def test_plural_backfills_number(app):
    text = i18n.plural("labels", "%n file(s)", 3)
    assert "3" in text
    assert "%n" not in text


def test_dead_components_are_pruned(app):
    class Panel:
        def retranslate(self):
            pass

    panel = Panel()
    i18n.bind(panel)
    del panel
    gc.collect()
    i18n.retranslate()  # must not raise


def test_retranslate_does_not_touch_user_text(app):
    from PySide6.QtWidgets import QLabel

    label = QLabel("User content")
    i18n.bind(label)  # components without retranslate() are skipped safely
    i18n.retranslate()
    assert label.text() == "User content"
    label.deleteLater()


def test_settings_dialog_language_roundtrip(app, data_dir, monkeypatch):
    monkeypatch.setattr("relay.ui.settings.dialog.unavailable", lambda backend: "")
    dialog = SettingsDialog({}, {"codex": Backend(label="Codex", kind="codex")})
    assert dialog.prefs()["language"] == "system"
    dialog.language.setCurrentIndex(dialog.language.findData("zh"))
    assert dialog.prefs()["language"] == "zh"
    dialog.language.setCurrentIndex(dialog.language.findData("system"))
    assert dialog.prefs()["language"] == "system"
    dialog.close()


def test_switch_preserves_free_mode_controls_and_draft(window, app):
    window.team.switch_mode(True)
    bar = window.composer
    bar.set_text("Keep this draft 我的草稿")
    try:
        for language in ("zh", "en"):
            i18n.activate(app, language)
            window.models.update_services()
            app.processEvents()
            assert bar.input.toPlainText() == "Keep this draft 我的草稿"
            assert bar.assign.isVisible()
            assert bar.template.isHidden() and bar.plan.isHidden()
            assert "CLI" in bar.input.placeholderText()
        window.team.switch_mode(False)
        assert bar.template.isVisible() and bar.plan.isVisible()
        assert bar.assign.isHidden()
    finally:
        i18n.activate(app, "en")


def test_chinese_startup_shortcuts_switch_back_to_english(app, data_dir, monkeypatch):
    from relay.core.state import Store
    from relay.ui.window import MainWindow

    from .support import Stub

    monkeypatch.setattr("relay.ui.shell.controllers.models.unavailable", lambda _: "")
    i18n.activate(app, "zh")
    window = MainWindow(
        Store(data_dir / "runs.sqlite3"),
        Stub(),
        {"codex": Backend(label="Codex", kind="codex")},
    )
    try:
        action = next(a for a in window.actions() if a.shortcut().toString() == "Ctrl+N")
        assert action.text() == "新建会话"
        i18n.activate(app, "en")
        assert action.text() == "New chat"
    finally:
        window.close()
        window.deleteLater()
        i18n.activate(app, "en")


def test_switch_during_a_reply_keeps_the_active_turn_and_queue(window, app, tmp_path):
    from .test_conversation import send, session

    session(window, tmp_path)
    send(window, "query")
    request = window.active.current
    window.bridge.progress.emit(request, "waiting")
    send(window, "第二问")
    window.composer.set_text("unsent")
    try:
        for language, expected in [("zh", "等待响应"), ("en", "Waiting for the response")]:
            i18n.activate(app, language)
            app.processEvents()
            assert expected in window.composer.progress.label.text()
            assert window.active.current == request
            assert window.composer.input.toPlainText() == "unsent"
            assert [item.text for item in window.composer.queue.items] == ["第二问"]
            assert len(window.bridge.turns) == 1
    finally:
        i18n.activate(app, "en")


def test_diagnostics_are_localized_only_for_display(app):
    from PySide6.QtCore import QCoreApplication

    from relay.application.bridge import message
    from relay.errors import Fault, RelayError

    name = "题目 {01}.docx"
    error = RelayError(Fault.MISSING_FILE, name)
    raw = RelayError("external CLI text · 原始信息")
    try:
        for language, prefix in [("zh", "附件不存在"), ("en", "Attachment not found")]:
            i18n.activate(app, language)
            assert message(error) == f"{prefix} · {name}"
            assert message(raw) == str(raw)
            assert str(error) == f"Attachment not found · {name}"
        i18n.activate(app, "zh")
        for fault in Fault:
            translated = QCoreApplication.translate("RelayError", fault.value)
            assert translated != fault.value, fault
    finally:
        i18n.activate(app, "en")


def test_history_waiting_count_and_cached_notices_retranslate_from_stable_state(
    window, app, tmp_path
):
    from PySide6.QtCore import QT_TRANSLATE_NOOP

    from relay.ui.shell.sidebar import SESSION_ID_ROLE, SESSION_META_ROLE

    from .support import build_run

    waiting_run = build_run(tmp_path)
    waiting_run.status = "waiting"
    other_run = build_run(tmp_path)
    other_run.status = "completed"
    window.store.save(waiting_run)
    window.store.save(other_run)
    window.history.refresh_sessions(force=True)

    def item_stamp(run_id: str) -> str:
        for idx in range(window.sessions.count()):
            item = window.sessions.item(idx)
            if item.data(SESSION_ID_ROLE) == run_id:
                return item.data(SESSION_META_ROLE)[1]
        raise AssertionError(f"Session {run_id} missing from sidebar")

    try:
        i18n.activate(app, "zh")
        assert "1 待确认" in window.sidebar.tasks.text()

        i18n.activate(app, "en")
        assert "1 waiting for you" in window.sidebar.tasks.text()

        # Cached notice stored as stable (context, source) retranslates across switches.
        window.history.notify_session(
            other_run.id, QT_TRANSLATE_NOOP("Outbox", "Reply ready"), context="Outbox"
        )
        assert item_stamp(other_run.id) == "Reply ready"
        assert "1 new updates" in window.sidebar.tasks.text()

        i18n.activate(app, "zh")
        assert item_stamp(other_run.id) == "回复已就绪"
        assert "1 条新动态" in window.sidebar.tasks.text()

        i18n.activate(app, "en")
        assert item_stamp(other_run.id) == "Reply ready"
    finally:
        i18n.activate(app, "en")


def test_initial_progress_and_workflow_plan_card_retranslate_after_chinese_startup(
    app, data_dir, tmp_path, monkeypatch
):
    from relay.core.blueprint import presets
    from relay.core.sessions.models import Job, Run
    from relay.core.turn import Selection, Turn
    from relay.providers import Target
    from relay.storage.runs import Store
    from relay.ui.window import MainWindow

    from .support import Stub

    monkeypatch.setattr("relay.ui.shell.controllers.models.unavailable", lambda _: "")
    store = Store(data_dir / "runs.sqlite3")
    run = Run(
        job=Job(
            template="draft",
            question="Plan task",
            flow=presets("codex", "codex")[0],
            project=str(tmp_path),
            controller=Target(provider="codex", reasoning="high"),
        ),
        status="draft",
    )
    store.save(run)

    i18n.activate(app, "zh")
    win = MainWindow(store, Stub(), {"codex": Backend(label="Codex", kind="codex")})
    try:
        win.activate_session(run)
        assert win.thread.plan_card is not None
        assert win.thread.plan_card.start.text() != "Run workflow"

        # Enqueue a turn and stay on initial stage (before any bridge progress signal).
        turn = Turn(
            kind="consult",
            text="check",
            selection=Selection(
                target=Target(provider="codex", reasoning="high"), project=str(tmp_path)
            ),
        )
        win.chat.enqueue(turn)
        assert "高" in win.composer.progress.label.text()
        assert "正在请求" in win.composer.progress.label.text()

        i18n.activate(app, "en")
        app.processEvents()
        assert win.thread.plan_card is not None
        assert win.thread.plan_card.edit.text() == "Edit plan"
        assert win.thread.plan_card.inspect.text() == "Pre-run check"
        assert win.thread.plan_card.start.text() == "Run workflow"
        assert "High" in win.composer.progress.label.text()
        assert "Requesting" in win.composer.progress.label.text()

        # Non-draft workflow session with StatusCard also retranslates cleanly.
        from .support import build_run

        completed = build_run(tmp_path)
        completed.status = "completed"
        store.save(completed)
        win.activate_session(completed)
        assert win.thread.result is not None
        i18n.activate(app, "zh")
        i18n.activate(app, "en")
        assert win.thread.result is not None
    finally:
        win.close()
        win.deleteLater()
        i18n.activate(app, "en")


def test_thread_keeps_both_english_and_chinese_system_error_lines(app):
    from relay.core.sessions.models import ChatLine, Job, Run
    from relay.ui.session.thread import ThreadView

    run = Run(
        job=Job(template="draft", question="check"),
        chat=[
            ChatLine(role="user", text="check"),
            ChatLine(role="system", text="Workspace bound to /tmp/demo"),
            ChatLine(role="system", text="Codex timed out. This step was stopped."),
            ChatLine(role="system", text="总控唤醒已达上限"),
            ChatLine(role="system", text="Execution failed with code 1"),
        ],
    )
    texts = [line.text for line in ThreadView._visible_lines(run)]
    assert "Workspace bound to /tmp/demo" not in texts
    assert "Codex timed out. This step was stopped." in texts
    assert "总控唤醒已达上限" in texts
    assert "Execution failed with code 1" in texts
