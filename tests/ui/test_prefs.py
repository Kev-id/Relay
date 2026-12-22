"""外观偏好：独立存储、字体缩放与正文行距。"""

import pytest
from PySide6.QtWidgets import QApplication

from relay import config
from relay.providers import Backend
from relay.ui import theme
from relay.ui.settings import SettingsDialog
from relay.ui.widgets.markdown import Markdown


@pytest.fixture(autouse=True)
def restore_theme():
    yield
    theme.set_scale(1.0, 145, refresh=False)


def test_load_prefs_defaults_when_missing(data_dir):
    assert config.load_prefs() == {"font_scale": 1.0, "line_height": 145, "language": "system"}


def test_load_prefs_ignores_invalid_file(data_dir):
    (data_dir / "prefs.json").write_text("{not json", encoding="utf-8")
    assert config.load_prefs() == {"font_scale": 1.0, "line_height": 145, "language": "system"}


def test_load_prefs_ignores_wrong_types(data_dir):
    (data_dir / "prefs.json").write_text(
        '{"font_scale": "big", "line_height": "tall"}', encoding="utf-8"
    )
    assert config.load_prefs() == {"font_scale": 1.0, "line_height": 145, "language": "system"}


def test_load_prefs_clamps_out_of_range(data_dir):
    (data_dir / "prefs.json").write_text(
        '{"font_scale": 3.0, "line_height": 999, "language": "jp"}', encoding="utf-8"
    )
    assert config.load_prefs() == {"font_scale": 1.0, "line_height": 145, "language": "system"}


def test_save_and_load_prefs_roundtrip(data_dir):
    config.save_prefs({"font_scale": 0.9, "line_height": 125, "language": "en"})
    assert config.load_prefs() == {"font_scale": 0.9, "line_height": 125, "language": "en"}


def test_set_scale_updates_font_constants(app):
    theme.set_scale(1.2, refresh=False)
    assert theme.font_scale() == 1.2
    assert theme.BASE == round(15 * 1.2)
    assert theme.TITLE == round(18 * 1.2)
    assert theme.font().pixelSize() == theme.BASE


def test_set_scale_never_accumulates(app):
    theme.set_scale(1.1, refresh=False)
    assert theme.BASE == round(15 * 1.1)
    theme.set_scale(1.2, refresh=False)
    assert theme.BASE == round(15 * 1.2)


def test_set_scale_rejects_out_of_range(app):
    theme.set_scale(0.1, refresh=False)
    assert theme.font_scale() == 1.0
    theme.set_scale(3.0, refresh=False)
    assert theme.font_scale() == 1.0


def test_line_height_preference_changes_without_touching_scale(app):
    theme.set_scale(1.2, refresh=False)
    theme.set_scale(None, 165, refresh=False)
    assert theme.font_scale() == 1.2
    assert theme.line_height_percent() == 165


def test_qss_scales_font_sizes(app, tmp_path, monkeypatch):
    stylesheet = tmp_path / "relay.qss"
    stylesheet.write_text("QWidget { font-size: 15px; color: $BG; }", encoding="utf-8")
    monkeypatch.setattr(theme, "STATIC", tmp_path)
    theme.set_scale(1.2, refresh=False)
    result = theme.qss()
    assert "font-size: 18px" in result
    assert "font-size: 15px" not in result
    assert theme.BG in result


def test_apply_theme_reads_saved_prefs(app, data_dir):
    config.save_prefs({"font_scale": 0.9, "line_height": 125})
    theme.apply_theme(QApplication.instance())
    assert theme.font_scale() == 0.9
    assert theme.line_height_percent() == 125


def test_markdown_body_line_height_follows_prefs(app):
    theme.set_scale(None, 165, refresh=False)
    view = Markdown()
    view.show_text("一段正文")
    block = view.document().begin()
    assert block.blockFormat().lineHeight() == 165.0
    view.show_text("")
    view.deleteLater()


def test_settings_dialog_exposes_appearance_prefs(app, data_dir, monkeypatch):
    monkeypatch.setattr("relay.ui.settings.dialog.unavailable", lambda backend: "")
    backends = {"codex": Backend(label="Codex", kind="codex")}
    config.save_prefs({"font_scale": 0.9, "line_height": 125})
    dialog = SettingsDialog({}, backends)
    assert dialog.prefs() == {
        "font_scale": 0.9,
        "line_height": 125,
        "language": "system",
    }
    dialog.font_scale.setCurrentIndex(dialog.font_scale.findData(1.1))
    dialog.line_height.setCurrentIndex(dialog.line_height.findData(165))
    assert dialog.prefs() == {
        "font_scale": 1.1,
        "line_height": 165,
        "language": "system",
    }
    dialog.language.setCurrentIndex(dialog.language.findData("en"))
    assert dialog.prefs()["language"] == "en"
    dialog.close()


def test_settings_dialog_values_unchanged_by_prefs(app, data_dir, monkeypatch):
    monkeypatch.setattr("relay.ui.settings.dialog.unavailable", lambda backend: "")
    backends = {"codex": Backend(label="Codex", kind="codex")}
    dialog = SettingsDialog({}, backends)
    assert dialog.values() == {
        "reduce_motion": False,
        "checkpoint": False,
        "controller": "codex",
        "supervision": "milestone",
        "wake_limit": 24,
    }
    dialog.close()
