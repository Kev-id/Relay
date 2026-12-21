"""后台枚举项目文件。所有筛选与附件选择走同一套工作区规则。"""

from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal

from ...core.workspace import Workspace
from ...providers import RelayError


class ScanResult(QObject):
    ready = Signal(object, list, str)


class FileScan(QRunnable):
    def __init__(self, root: Path):
        super().__init__()
        self.root = root
        self.result = ScanResult()

    def run(self):
        try:
            files = Workspace(self.root).files()
        except (OSError, RelayError) as exc:
            self.result.ready.emit(self.root, [], str(exc))
        else:
            self.result.ready.emit(self.root, files, "")


def scan(root, slot):
    task = FileScan(root)
    task.result.ready.connect(slot)
    QThreadPool.globalInstance().start(task)
