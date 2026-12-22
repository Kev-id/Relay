"""用临时数据测量 Qt 会话列表、长对话打开与增量显示，不连接模型。"""

import os
import statistics
import tempfile
import time
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PySide6.QtWidgets import QApplication

from relay import config
from relay.application.bridge import Bridge
from relay.core.state import ChatLine, Job, Run, Store
from relay.ui.theme import apply_theme
from relay.ui.window import MainWindow


def sample(app, action):
    start = time.perf_counter()
    action()
    for _ in range(3):
        app.processEvents()
    return (time.perf_counter() - start) * 1000


def measure():
    app = QApplication.instance() or QApplication([])
    apply_theme(app)
    rows = [
        {
            "id": str(i),
            "title": f"项目审查 {i}",
            "created": time.time() - i * 60,
            "status": "completed",
            "project": f"demo-{i % 10}",
            "pinned": False,
        }
        for i in range(1000)
    ]
    run = Run(job=Job(template="draft"), status="draft")
    run.chat = [
        ChatLine(
            role="controller" if i % 2 else "user",
            text=f"第 {i} 条消息\n\n" + "任务说明与验证要求。" * 16,
        )
        for i in range(100)
    ]
    data = {"list_1000": [], "open_100": [], "append_one": []}
    previous = config.ROOT
    with tempfile.TemporaryDirectory() as folder:
        config.ROOT = Path(folder)
        store = Store(config.data_dir() / "bench.db")
        bridge = Bridge(store, {})
        try:
            window = MainWindow(store, bridge, {})
            window.timer.stop()
            window.show()
            for _ in range(8):
                window.thread.set_run(None)
                app.processEvents()
                data["list_1000"].append(
                    sample(app, lambda: window.history._fill_sessions(rows))
                )
                data["open_100"].append(sample(app, lambda: window.show_run(run)))
                updated = run.model_copy(deep=True)
                updated.add_line(
                    ChatLine(role="controller", text="### 新回复\n已完成全部核对。")
                )
                data["append_one"].append(
                    sample(app, lambda value=updated: window.show_run(value))
                )
            window.close()
        finally:
            bridge.close()
            config.ROOT = previous
    for key, samples in data.items():
        print(f"{key} median {statistics.median(samples[1:]):.1f} ms (7 warm runs)")


if __name__ == "__main__":
    measure()
