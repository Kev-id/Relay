"""离线桌面测试使用隔离的数据目录和可编程的后台替身。"""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from relay import config
from relay.core.state import Store
from relay.i18n import activate as activate_language
from relay.providers import Backend
from relay.ui.theme import apply_theme
from relay.ui.window import MainWindow

from .support import Stub


@pytest.fixture(scope="session")
def app():
    # One theme application per test process; modules do not re-polish widgets.
    application = QApplication.instance() or QApplication([])
    apply_theme(application)
    # Existing assertions use the English source texts. Language-switch tests
    # activate Chinese explicitly and restore English afterwards.
    activate_language(application, "en")
    yield application


@pytest.fixture()
def data_dir(tmp_path, monkeypatch):
    target = tmp_path / "data"
    target.mkdir()
    monkeypatch.setattr(config, "data_dir", lambda: target)
    # 既有桌面场景针对方案工作流。自由协作用单独的首次启动场景覆盖。
    config.save_state({"mode": "workflow"})
    return target


@pytest.fixture()
def window(app, data_dir, tmp_path, monkeypatch):
    monkeypatch.setattr("relay.ui.shell.controllers.models.unavailable", lambda _: "")
    backend = Backend(label="Codex", kind="codex")
    window = MainWindow(Store(data_dir / "runs.sqlite3"), Stub(), {"codex": backend})
    window.show()
    app.processEvents()
    yield window
    window.close()
    window.deleteLater()
