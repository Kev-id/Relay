"""离线桌面测试使用隔离的数据目录和可编程的后台替身。"""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from relay import config
from relay.core.state import Store
from relay.providers import Backend
from relay.ui.theme import apply_theme
from relay.ui.window import MainWindow

from .support import Stub


@pytest.fixture(scope="session")
def app():
    # 整个桌面进程只应用一次主题。切换测试模块不需要重新排版所有存活控件。
    application = QApplication.instance() or QApplication([])
    apply_theme(application)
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
    monkeypatch.setattr("relay.ui.shell.model_actions.unavailable", lambda _: "")
    backend = Backend(label="Codex", kind="codex")
    window = MainWindow(Store(data_dir / "runs.sqlite3"), Stub(), {"codex": backend})
    window.show()
    app.processEvents()
    yield window
    window.close()
    window.deleteLater()
