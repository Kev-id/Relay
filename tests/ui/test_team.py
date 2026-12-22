"""跨越 Qt、队列、Bridge、事件循环、SQLite 与 Git 的自由协作场景。"""

import json
import time

from PySide6.QtWidgets import QMessageBox

from relay import config
from relay.application.bridge import Bridge
from relay.core.state import Job, Run, Store
from relay.core.team import protocol
from relay.core.team.git import Branches, git
from relay.core.turn import Turn
from relay.providers import Backend, Providers, Target
from relay.ui.session.dispatch import BriefDialog
from relay.ui.window import MainWindow


def wait_until(app, check):
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        app.processEvents()
        if check():
            return
        time.sleep(0.02)
    raise AssertionError("等待团队状态超时")


def test_chat_to_review_and_handoff(app, data_dir, tmp_path, monkeypatch):
    root = tmp_path / "project"
    root.mkdir()
    git(root, "init", "-b", "main")
    git(root, "commit", "--allow-empty", "-m", "baseline")
    calls = []

    async def ask(self, target, system, user, *, folder, writable, **kwargs):
        calls.append((target.provider, writable, folder))
        if system == protocol.LEAD:
            if len(calls) > 1:
                return '{"message":"已检查集成结果"}'
            return json.dumps(
                dict(
                    message="准备进行",
                    tasks=[
                        dict(
                            provider="codex",
                            mode="write",
                            title="新功能",
                            goal="增加模块",
                            paths=["lib.py"],
                            acceptance="可以导入",
                        )
                    ],
                )
            )
        if system == protocol.AUTHOR:
            (folder / "lib.py").write_text("value = 42\n")
            return "已完成"
        return json.dumps(
            dict(decision="approve", commit=json.loads(user)["commit"], evidence="导入已检查")
        )

    monkeypatch.setattr("relay.providers.base.cli_command", lambda _: ["demo"])
    monkeypatch.setattr(Providers, "ask", ask)
    agents = {
        "codex": Backend(label="Codex", kind="codex"),
        "agy": Backend(label="AGY", kind="agy"),
    }
    store = Store(data_dir / "runs.sqlite")
    bridge = Bridge(store, agents)
    win = MainWindow(store, bridge, agents, str(root))
    win.show()
    try:
        win.sidebar.modes.button(0).click()
        assert win.composer.plan.isHidden()
        win.composer.set_text("请增加一个模块")
        win.composer.submit()
        wait_until(
            app, lambda: win.active.run and win.active.run.team and not win.active.current
        )
        assert len(calls) == 1 and not calls[0][1]
        card = win.thread.dispatch_card
        assert card.isVisible()
        editor = card.editors.currentWidget()
        editor.author.service.setCurrentIndex(1)
        editor.goal.setPlainText("按指定范围增加模块")
        card.start.click()
        win.session_view.board_mode.click()
        dialog = win.team.team_board
        assert dialog.isVisible() and win.board.isHidden()
        wait_until(app, lambda: win.active.run.team.work[0].phase in {"done", "blocked"})
        assert win.active.run.team.work[0].phase == "done", win.active.run.team.work[0]
        assert win.active.run.team.work[0].spec.goal == "按指定范围增加模块"
        win.team.refresh_board()
        assert dialog.diff.isVisible() and dialog.verify.isVisible()
        repo = Branches(str(root), win.active.run_id)
        assert calls[1:] == [("agy", True, repo.folder(1)), ("codex", False, repo.folder(1))]
        assert "+value = 42" in repo.patch(win.active.run.team.work[0])
        win.composer.set_text("未发送的下一条")
        dialog.verify.click()
        wait_until(app, lambda: len(calls) == 4 and not win.active.current)
        assert win.composer.input.toPlainText() == "未发送的下一条"
        assert calls[-1] == ("codex", False, repo.folder())
        assert not (root / "lib.py").exists()
        assert win.active.run.chat[-1].text == "已检查集成结果"
        assert not (data_dir / "prompt_history.json").exists()
    finally:
        bridge.close()
        win.close()


def test_free_home_and_brief_to_readonly_task(app, data_dir, monkeypatch):
    # 首次使用不需要预设任何成员、不需要 Git。
    config.save_state({})
    calls = []

    async def ask(self, target, system, user, *, folder, writable, **kwargs):
        body = json.loads(user)
        calls.append((target, system, body))
        assert not writable and folder is None
        if system == protocol.READ:
            return "审查完成"
        if len(calls) == 1:
            return json.dumps({"message": "希望重点核查哪一点？"})
        return json.dumps(
            {
                "message": "已整理好提示词，请确认。",
                "tasks": [
                    dict(
                        provider="codex",
                        title="核查",
                        mode="read",
                        goal="核查给定的数学假设",
                        acceptance="给出反例",
                    )
                ],
            }
        )

    monkeypatch.setattr("relay.providers.base.cli_command", lambda _: ["demo"])
    monkeypatch.setattr(Providers, "ask", ask)
    backends = {
        "codex": Backend(label="Codex", kind="codex"),
        "agy": Backend(label="AGY", kind="agy"),
    }
    bridge = Bridge(Store(data_dir / "runs.db"), backends)
    win = MainWindow(bridge.store, bridge, backends)
    win.show()
    try:
        assert win.active.free_mode and win.composer.assign.isVisible()
        assert (
            win.session_view.guide.isVisible() and not win.session_view.scene_host.isVisible()
        )
        win.session_view.guide.buttons[0].click()
        free_text = win.composer.input.toPlainText()
        assert free_text and not calls
        win.sidebar.modes.button(1).click()
        assert win.composer.plan.isVisible() and not win.composer.assign.isVisible()
        assert not win.composer.input.toPlainText()
        win.composer.set_text("工作流草稿")
        win.sidebar.modes.button(0).click()
        assert win.composer.input.toPlainText() == free_text

        def accept(dialog):
            dialog.service.setCurrentIndex(1)
            dialog.prompt.setPlainText("帮我核查假设")
            return dialog.DialogCode.Accepted

        monkeypatch.setattr(BriefDialog, "exec", accept)
        win.composer.assign.click()
        wait_until(app, lambda: len(calls) == 1 and not win.active.current)
        assert calls[0][2]["brief"]["provider"] == "agy"
        assert not win.thread.dispatch_card and win.active.run.team.brief
        win.composer.set_text("找个反例")
        win.composer.submit()
        wait_until(app, lambda: len(calls) == 2 and not win.active.current)
        assert calls[1][2]["brief"] == calls[0][2]["brief"]
        card = win.thread.dispatch_card
        assert card and card.isVisible() and not win.active.run.team.brief
        editor = card.editors.currentWidget()
        assert editor.author.target().provider == "agy"
        editor.author.model.setText("example")
        editor.goal.setPlainText("只分析第三条假设")
        card.start.click()
        wait_until(app, lambda: win.active.run.team.work[0].phase == "delivered")
        assert len(calls) == 3 and calls[2][0].model == "example"
        assert (
            calls[2][0].provider == "agy" and calls[2][2]["task"]["goal"] == "只分析第三条假设"
        )
        assert win.thread.dispatch_card is None and "审查完成" in win.active.run.chat[-1].text
        win.sidebar.modes.button(1).click()
        assert win.composer.input.toPlainText() == "工作流草稿" and win.sessions.count() == 0
        win.sidebar.modes.button(0).click()
        assert win.sessions.count() == 2
    finally:
        bridge.close()
        win.close()


def test_atomic_write_recovers_from_transient_windows_lock(data_dir, monkeypatch):
    from pathlib import Path

    from relay import config

    replace = Path.replace
    attempts = []

    def busy_once(temp, target):
        attempts.append(temp)
        if len(attempts) == 1:
            error = PermissionError()
            error.winerror = 5
            raise error
        return replace(temp, target)

    monkeypatch.setattr(Path, "replace", busy_once)
    config.save_drafts({"a": {"text": "keep"}})
    assert len(attempts) == 2 and config.load_drafts()["a"]["text"] == "keep"
    assert not list(data_dir.glob("*.tmp"))


def test_trash_keeps_queue_but_does_not_launch(window, monkeypatch):
    run = Run(job=Job(template="draft", controller=Target(provider="codex")), status="draft")
    window.store.save(run)
    window.activate_session(run)
    window.composer.set_text("保留未发内容")
    window.active.draft().queue.append(
        Turn(kind="consult", selection=window.models.selection(), text="排队")
    )
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Yes)
    window.history.delete_session(run.id)
    window.history.set_history_filter("trash")
    window.sessions.setCurrentRow(1)
    assert not window.active.run_id
    window.history._restore_trash(run.id)
    window.history.load_run(run.id)
    assert window.composer.input.toPlainText() == "保留未发内容"
    assert (
        window.active.draft().queue[0].text == "排队" and run.id in window.active.outbox.paused
    )
    assert not window.bridge.turns
