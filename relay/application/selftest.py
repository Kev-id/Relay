"""对安装包做离线自检。只接触临时数据和随包分发的资源。"""

import tempfile
from pathlib import Path
from zipfile import ZipFile

from PySide6.QtWidgets import QApplication

from .. import config, version
from ..core.review import review_flow
from ..core.sessions.models import Job, Run, Step
from ..core.workspace import Workspace
from ..providers import Target, load_backends
from ..storage.runs import Store
from ..ui.files.documents import extract
from ..ui.theme import apply_theme
from ..ui.window import MainWindow
from .bridge import Bridge


def check_desktop():
    app = QApplication.instance() or QApplication([])
    from ..i18n import activate

    if activate(app, "zh") != "zh":
        raise RuntimeError("中文语言包加载失败")
    activate(app, "en")
    app.setApplicationVersion(version())
    apply_theme(app)
    original = config.ROOT
    with tempfile.TemporaryDirectory(prefix="relay-check-") as folder:
        config.ROOT = Path(folder)
        try:
            name = "测试题目.docx"
            with ZipFile(config.ROOT / name, "w") as doc:
                doc.writestr(
                    "word/document.xml",
                    "<document><body><p><r><t>题目正文</t></r></p></body></document>",
                )
            if extract(name, Workspace(config.ROOT).read(name)) != "题目正文":
                raise RuntimeError("Word 材料读取失败")
            store = Store(config.data_dir() / "check.sqlite3")
            services = load_backends(config.ROOT)
            bridge = Bridge(store, services)
            try:
                window = MainWindow(store, bridge, services)
                window.show()
                target = Target(provider="codex")
                plan = review_flow([target, target], target)
                run = Run(
                    job=Job(template="draft", flow=plan, question="离线自检"), status="draft"
                )
                store.save(run)
                window.history.load_run(run.id)
                app.processEvents()
                if window.thread.plan_card is None or window.grab().isNull():
                    raise RuntimeError("会话页加载失败")
                window.show_board(True)
                app.processEvents()
                if len(window.board.cards) != 5:
                    raise RuntimeError("工作流节点加载失败")
                run.status = "completed"
                for node in plan.nodes:
                    run.steps[node.id] = Step(
                        title=node.name,
                        state="completed",
                        source="示例",
                        text="```python\nprint('Relay')\n```",
                    )
                store.save(run)
                window.show_board(False)
                window.show_run(run)
                app.processEvents()
                answer = window.thread.result.answers
                if answer.key != "conclusion" or not answer.reply.code_ranges:
                    raise RuntimeError("最终回答或代码排版加载失败")
                window.close()
            finally:
                bridge.close()
        finally:
            config.ROOT = original
