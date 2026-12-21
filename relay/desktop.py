"""桌面入口：单实例锁、全局主题与后台事件循环。"""

import sys

from PySide6.QtCore import QLockFile
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QMessageBox

from . import ASSETS, config, version
from .application.bridge import Bridge
from .core.state import Store
from .providers import RelayError, load_backends
from .ui.theme import apply_theme
from .ui.window import MainWindow


def launch(project: str | None = None) -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("Relay")
    app.setApplicationVersion(version())
    app.setApplicationDisplayName("Relay")
    apply_theme(app)
    icon = ASSETS / "static" / "relay.svg"
    if icon.exists():
        app.setWindowIcon(QIcon(str(icon)))

    lock = QLockFile(str(config.data_dir() / "app.lock"))
    if not lock.tryLock(300):
        QMessageBox.information(
            None, "Relay 已在运行", "已经有一个 Relay 窗口，请切换到那个窗口。"
        )
        return 0
    try:
        try:
            store = Store(config.data_dir() / "runs.sqlite3")
        except OSError as exc:
            QMessageBox.critical(None, "无法读取运行记录", str(exc))
            return 1
        try:
            backends = load_backends()
        except (OSError, ValueError) as exc:
            QMessageBox.critical(None, "模型配置有误", str(exc))
            return 1
        bridge = Bridge(store, backends)
        try:
            window = MainWindow(store, bridge, backends, project)
            window.show()
            return app.exec()
        finally:
            bridge.close()
    except (RelayError, OSError, ValueError) as exc:
        QMessageBox.critical(None, "Relay 无法启动", str(exc))
        return 1
    finally:
        lock.unlock()
