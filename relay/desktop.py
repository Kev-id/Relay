"""桌面入口：单实例锁、全局主题与后台事件循环。"""

import sys

from PySide6.QtCore import QCoreApplication, QLockFile
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QMessageBox

from . import ASSETS, config, version
from .application.bridge import Bridge
from .i18n import activate as activate_language
from .providers import RelayError, load_backends
from .storage.runs import Store
from .ui.theme import apply_theme
from .ui.window import MainWindow


def launch(project: str | None = None) -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("Relay")
    app.setApplicationVersion(version())
    app.setApplicationDisplayName("Relay")
    apply_theme(app)
    activate_language(app)
    icon = ASSETS / "static" / "relay.svg"
    if icon.exists():
        app.setWindowIcon(QIcon(str(icon)))

    lock = QLockFile(str(config.data_dir() / "app.lock"))
    if not lock.tryLock(300):
        QMessageBox.information(
            None,
            QCoreApplication.translate("errors", "Relay is already running"),
            QCoreApplication.translate(
                "errors", "A Relay window is already open; switch to that window."
            ),
        )
        return 0
    try:
        try:
            store = Store(config.data_dir() / "runs.sqlite3")
        except OSError as exc:
            QMessageBox.critical(
                None,
                QCoreApplication.translate("errors", "Cannot read the run records"),
                str(exc),
            )
            return 1
        try:
            backends = load_backends()
        except (OSError, ValueError) as exc:
            QMessageBox.critical(
                None,
                QCoreApplication.translate("errors", "The model configuration is invalid"),
                str(exc),
            )
            return 1
        bridge = Bridge(store, backends)
        try:
            window = MainWindow(store, bridge, backends, project)
            window.show()
            return app.exec()
        finally:
            bridge.close()
    except (RelayError, OSError, ValueError) as exc:
        QMessageBox.critical(
            None, QCoreApplication.translate("errors", "Relay cannot start"), str(exc)
        )
        return 1
    finally:
        lock.unlock()
