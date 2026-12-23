import os
import sys
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QFileDialog, QLabel, QMessageBox, QTextBrowser

from relay.application.bridge import Bridge
from relay.core.blueprint import Blueprint, Node, presets
from relay.core.state import ChatLine, Job, Run, Store
from relay.providers import Backend, Target
from relay.ui import theme
from relay.ui.files import FileEditor
from relay.ui.node import BlueprintDialog
from relay.ui.settings import ModelPicker, ModelsDialog, SettingsDialog, describe_error
from relay.ui.window import MainWindow

from .support import Stub, build_run


def test_window_shows_run_and_approves(app, data_dir, tmp_path):
    root = tmp_path / "项目 空格"
    root.mkdir()
    (root / "a.py").write_text("x=1\n", encoding="utf-8")
    store = Store(tmp_path / "runs.sqlite3")
    run = build_run(root)
    store.save(run)
    bridge = Stub()
    window = MainWindow(
        store, bridge, {"codex": Backend(label="Codex", kind="codex")}, str(root)
    )
    window.active.run_id = run.id
    window.active.serial = -1
    window.poll()
    app.processEvents()

    assert set(window.board.cards) == {"design", "build", "quality", "tests", "fix"}
    assert "检查项目" in window.session_view.title.full
    assert window.sidebar.project_name.text() == root.name
    assert "2 change(s)" in window.session_view.undo_button.text()
    assert window.thread.result is not None
    assert window.stack.currentIndex() == 1

    window.select_node("design")
    assert window.panel.title.text() == "需求与设计"
    assert not window.panel.isHidden()
    window.open_detail("design")
    assert "先看现有代码" in window.detail.output.toPlainText()
    window.close_detail()

    window.panel.skip.click()
    assert ("change", run.id, "skip", "", "design") in bridge.calls
    bridge.finished.emit(bridge.count, "change", run)

    window.panel.primary.click()
    assert ("change", run.id, "approve", "", "design") in bridge.calls
    bridge.finished.emit(bridge.count, "change", run)

    window.select_node("quality")
    window.open_detail("quality")
    assert "允许修改函数签名" in window.detail.output.toPlainText()
    window.close_detail()
    assert "允许修改函数签名" in window.panel.banner_text.text()
    window.panel.feedback.setPlainText("可以，保持兼容")
    window.panel.primary.click()
    assert ("change", run.id, "revise", "可以，保持兼容", "quality") in bridge.calls

    running = build_run(root)
    running.status = "running"
    store.save(running)
    window.active.run_id = running.id
    window.active.serial = -1
    window.poll()
    window.runs.stop_run()
    assert ("change", running.id, "cancel", "", "") in bridge.calls
    window.active.run.status = "cancelled"
    window.close()
    assert ("close",) in bridge.calls


def test_new_session_opens_recent_run_from_sidebar(app, data_dir, tmp_path):
    root = tmp_path / "项目"
    root.mkdir()
    store = Store(tmp_path / "runs.sqlite3")
    run = build_run(root)
    run.status = "completed"
    store.save(run)
    window = MainWindow(
        store, Stub(), {"codex": Backend(label="Codex", kind="codex")}, str(root)
    )
    app.processEvents()
    assert not window.session_view.welcome.isHidden()
    assert window.composer.mode == "draft"
    assert window.sessions.count() == 2
    window.sessions.setCurrentRow(1)
    app.processEvents()
    assert window.active.run_id == run.id
    window.active.run.status = "completed"
    window.close()


def test_window_chat_sends_message(app, data_dir, tmp_path):
    root = tmp_path / "项目"
    root.mkdir()
    store = Store(tmp_path / "runs.sqlite3")
    run = build_run(root)
    run.job.controller = Target(provider="codex")
    run.chat.append(ChatLine(role="controller", text="已经按计划开始。"))
    store.save(run)
    bridge = Stub()
    window = MainWindow(
        store, bridge, {"codex": Backend(label="Codex", kind="codex")}, str(root)
    )
    window.active.run_id = run.id
    window.active.serial = -1
    window.poll()
    app.processEvents()
    labels = [label.text() for label in window.thread.body.findChildren(QLabel)]
    texts = [view.toPlainText() for view in window.thread.body.findChildren(QTextBrowser)]
    assert any("已经按计划开始" in text for text in labels + texts)
    window.composer.set_text("再检查一下边界情况")
    window.composer.submit()
    assert ("message", run.id, "再检查一下边界情况") in bridge.calls
    window.close()


def test_window_reverts_single_file(app, data_dir, tmp_path, monkeypatch):
    root = tmp_path / "项目"
    root.mkdir()
    store = Store(tmp_path / "runs.sqlite3")
    run = build_run(root)
    run.status = "completed"
    store.save(run)
    bridge = Stub()
    window = MainWindow(
        store, bridge, {"codex": Backend(label="Codex", kind="codex")}, str(root)
    )
    window.active.run_id = run.id
    window.active.serial = -1
    window.poll()
    monkeypatch.setattr(
        QMessageBox,
        "question",
        staticmethod(lambda *args, **kwargs: QMessageBox.StandardButton.Yes),
    )
    window.workspace.revert_one("a.py")
    assert ("undo", run.id, ["a.py"]) in bridge.calls
    window.close()


def test_new_session_creates_draft_and_sends_goal(app, data_dir, tmp_path, monkeypatch):
    root = tmp_path / "库存项目"
    root.mkdir()
    store = Store(tmp_path / "runs.sqlite3")
    bridge = Stub()
    window = MainWindow(
        store, bridge, {"codex": Backend(label="Codex", kind="codex")}, str(root)
    )
    monkeypatch.setattr(
        QFileDialog,
        "getExistingDirectory",
        staticmethod(lambda *args, **kwargs: str(root)),
    )
    window.session.new_session("给库存页加导出 CSV")
    assert any(call[0] == "session" and call[1] == str(root) for call in bridge.calls)
    draft = Run(
        job=Job(
            template="draft",
            project=str(root),
            controller=Target(provider="codex"),
        ),
        status="draft",
    )
    store.save(draft)
    bridge.finished.emit(bridge.count, "session", draft)
    app.processEvents()
    app.processEvents()
    assert ("consult", draft.id, "给库存页加导出 CSV") in bridge.calls
    assert window.stack.currentIndex() == 1
    assert window.active.run_id == draft.id
    assert not window.composer.plan.isHidden()
    assert window.thread.plan_card is None
    window.close()


def test_draft_plan_card_and_start(app, data_dir, tmp_path):
    root = tmp_path / "项目"
    root.mkdir()
    store = Store(tmp_path / "runs.sqlite3")
    draft = Run(
        job=Job(
            template="draft",
            project=str(root),
            controller=Target(provider="codex"),
        ),
        status="draft",
    )
    store.save(draft)
    bridge = Stub()
    window = MainWindow(
        store, bridge, {"codex": Backend(label="Codex", kind="codex")}, str(root)
    )
    window.active.run_id = draft.id
    window.active.serial = -1
    window.poll()
    app.processEvents()
    assert window.thread.plan_card is None
    assert window.thread.activity is None

    draft.job.question = "修复库存导出"
    draft.job.flow = presets("codex", "claude", "codex")[0]
    draft.plan_version = 1
    store.save(draft)
    window.active.serial = -1
    window.poll()
    app.processEvents()
    assert window.thread.plan_card is not None
    assert not window.thread.plan_card.start.isHidden()
    assert not window.thread.plan_card.edit.isHidden()

    window.thread.plan_card.start.click()
    assert ("begin", draft.id, "") in bridge.calls
    window.close()


def test_draft_consult_keeps_composer(app, data_dir, tmp_path):
    root = tmp_path / "项目"
    root.mkdir()
    store = Store(tmp_path / "runs.sqlite3")
    draft = Run(
        job=Job(
            template="draft",
            project=str(root),
            controller=Target(provider="codex"),
        ),
        status="draft",
    )
    store.save(draft)
    bridge = Stub()
    window = MainWindow(
        store, bridge, {"codex": Backend(label="Codex", kind="codex")}, str(root)
    )
    window.active.run_id = draft.id
    window.active.serial = -1
    window.poll()
    window.composer.set_text("先看看项目结构，再给建议")
    window.composer.submit()
    assert ("consult", draft.id, "先看看项目结构，再给建议") in bridge.calls
    assert window.composer.input.isEnabled()
    assert window.composer.busy()
    request = window.active.current
    window.runs.cancel_current()
    assert ("cancel", request) in bridge.calls
    assert window.composer.input.isEnabled()
    window.close()


def test_new_session_can_bind_workspace_later(app, data_dir, tmp_path, monkeypatch):
    root = tmp_path / "项目"
    root.mkdir()
    store = Store(tmp_path / "runs.sqlite3")
    bridge = Stub()
    window = MainWindow(
        store, bridge, {"codex": Backend(label="Codex", kind="codex")}, str(root)
    )
    draft = Run(
        job=Job(
            template="draft",
            project="",
            controller=Target(provider="codex", model="gpt-5.3-codex", reasoning="high"),
        ),
        status="draft",
    )
    store.save(draft)
    window.session._session_ready(True, draft, "")
    app.processEvents()
    assert window.session_view.workspace_button.text() == "Bind workspace"
    monkeypatch.setattr(
        QFileDialog,
        "getExistingDirectory",
        staticmethod(lambda *args, **kwargs: str(root)),
    )
    window.workspace.choose_workspace()
    assert ("bind", draft.id, str(root)) in bridge.calls
    window.close()


def test_draft_shows_controller_model_and_reasoning(app, data_dir, tmp_path):
    root = tmp_path / "项目"
    root.mkdir()
    store = Store(tmp_path / "runs.sqlite3")
    draft = Run(
        job=Job(
            template="draft",
            project=str(root),
            controller=Target(provider="codex", model="gpt-5.3-codex", reasoning="high"),
        ),
        status="draft",
    )
    store.save(draft)
    window = MainWindow(
        store, Stub(), {"codex": Backend(label="Codex", kind="codex")}, str(root)
    )
    window.active.run_id = draft.id
    window.active.serial = -1
    window.poll()
    app.processEvents()
    label = window.composer.model.toolTip()
    assert "Codex" in window.composer.model.text()
    assert "gpt-5.3-codex" in label
    assert "High" in label
    window.close()


def test_board_mode_hides_composer(app, data_dir, tmp_path):
    root = tmp_path / "项目"
    root.mkdir()
    store = Store(tmp_path / "runs.sqlite3")
    run = build_run(root)
    run.status = "running"
    store.save(run)
    window = MainWindow(
        store, Stub(), {"codex": Backend(label="Codex", kind="codex")}, str(root)
    )
    window.active.run_id = run.id
    window.active.serial = -1
    window.poll()
    window.show_board(True)
    assert window.session_view.view_stack.currentIndex() == 1
    assert window.session_view.composer_holder.isHidden()
    window.show_board(False)
    assert window.session_view.view_stack.currentIndex() == 0
    assert not window.session_view.composer_holder.isHidden()
    window.active.run.status = "cancelled"
    window.close()


def test_model_picker_returns_model_and_reasoning(app, data_dir):
    picker = ModelPicker(
        {"codex": Backend(label="Codex", kind="codex")},
        Target(provider="codex", model="gpt-5.2-codex", reasoning="medium"),
    )
    assert picker.model.currentText() == "gpt-5.2-codex"
    assert picker.reasoning.currentData() == "medium"
    picker.model.setCurrentText("gpt-5.3-codex")
    picker.reasoning.setCurrentIndex(picker.reasoning.findData("high"))
    target = picker.target()
    assert target is not None
    assert target.model == "gpt-5.3-codex"
    assert target.reasoning == "high"
    picker.close()


def test_model_picker_does_not_fabricate_models(app, data_dir, monkeypatch):
    monkeypatch.setenv("CODEX_HOME", str(data_dir))
    picker = ModelPicker({"codex": Backend(label="Codex", kind="codex")})
    items = [picker.model.itemText(i) for i in range(picker.model.count())]
    assert items == ["Default"], items
    picker.close()


def test_model_picker_lists_unavailable_service(app, data_dir, monkeypatch):
    monkeypatch.setattr("relay.ui.settings.picker.unavailable", lambda _: "未安装 CLI")
    picker = ModelPicker({"agy": Backend(label="Antigravity", kind="agy")})
    assert picker.service.count() == 1
    assert "Not configured" in picker.service.itemText(0)
    assert "unavailable" in picker.status.text()
    assert "Default" in [picker.model.itemText(i) for i in range(picker.model.count())]
    picker.close()


def test_sidebar_session_row_elides_dynamically(window, tmp_path, app):
    run = build_run(tmp_path)
    run.job.question = "这是一个很长的会话标题用来验证显示" * 4
    window.store.save(run)
    window.history.refresh_sessions()
    app.processEvents()
    item = window.sessions.item(1)
    assert window.sessions.itemWidget(item) is None
    assert run.job.question in item.toolTip()
    assert not window.sessions.grab().isNull()


def test_tooltip_is_light(app):
    from PySide6.QtGui import QPalette

    palette = QApplication.instance().palette()
    assert palette.color(QPalette.ColorRole.ToolTipBase).name().lower() == theme.SURFACE1
    assert palette.color(QPalette.ColorRole.ToolTipText).name().lower() == theme.TEXT


def test_file_editor_explains_unpreviewable_files(app, tmp_path):
    root = tmp_path / "p"
    root.mkdir()
    (root / "报告.docx").write_bytes(b"PK\x03\x04\x00\x00docx")
    editor = FileEditor(root, "报告.docx")
    text = editor.edit.toPlainText()
    assert "cannot preview this file here" in text
    assert "docx" in text
    assert not editor.editable
    assert not editor.open_external.isHidden()
    editor.close()


def test_models_dialog_shows_progress_and_cancel(app, data_dir):
    dialog = ModelsDialog({"codex": Backend(label="Codex", kind="codex")})
    dialog.list.setCurrentRow(0)
    dialog._probe()
    assert dialog.progress.timer.isActive()
    assert not dialog.progress.isHidden()
    cancelled = []
    dialog.cancel_requested.connect(lambda: cancelled.append(True))
    dialog.progress.cancel.emit()
    assert cancelled
    dialog.close()


def test_history_includes_workspace(app, data_dir, tmp_path):
    store = Store(tmp_path / "runs.sqlite3")
    run = build_run(tmp_path)
    store.save(run)
    rows = store.history()
    assert rows[0]["project"] == str(tmp_path)


def test_blueprint_dialog_edits_node(app, data_dir):
    flow = presets("codex", "claude", "codex")[0]
    backends = {"codex": Backend(label="Codex", kind="codex")}
    dialog = BlueprintDialog(flow, backends)
    dialog.f_name.setText("项目助手 B")
    dialog.f_instruction.setPlainText("先读代码，再修改。")
    dialog._accept()
    assert dialog.blueprint is not None
    assert dialog.blueprint.nodes[0].name == "项目助手 B"
    assert "先读代码" in dialog.blueprint.nodes[0].instruction
    dialog.close()


def test_blueprint_dialog_keeps_dependencies(app, data_dir):
    flow = presets("codex", "claude", "codex")[2]
    backends = {"codex": Backend(label="Codex", kind="codex")}
    dialog = BlueprintDialog(flow, backends)
    dialog.list.setCurrentRow(1)
    for index in range(dialog.f_needs.count()):
        item = dialog.f_needs.item(index)
        keep = item.data(Qt.ItemDataRole.UserRole) == "design"
        item.setCheckState(Qt.CheckState.Checked if keep else Qt.CheckState.Unchecked)
    dialog._accept()
    assert dialog.blueprint is not None
    build = next(node for node in dialog.blueprint.nodes if node.id == "build")
    assert build.needs == ["design"]
    dialog.close()


def test_file_editor_preserves_newlines(app, tmp_path):
    root = tmp_path / "p"
    root.mkdir()
    (root / "a.txt").write_bytes(b"old\r\nline\r\n")
    editor = FileEditor(root, "a.txt")
    editor.edit.setPlainText("new\nline\n")
    editor.save()
    assert (root / "a.txt").read_bytes() == b"new\r\nline\r\n"
    editor.close()


def test_file_editor_refuses_pdf_and_binary(app, tmp_path):
    root = tmp_path / "p"
    root.mkdir()
    (root / "x.pdf").write_bytes(b"%PDF-1.4 dummy")
    (root / "a.bin").write_bytes(b"a\x00b")
    pdf = FileEditor(root, "x.pdf")
    pdf.edit.setPlainText("changed")
    pdf.save()
    assert (root / "x.pdf").read_bytes() == b"%PDF-1.4 dummy"
    assert not pdf.editable
    pdf.close()
    binary = FileEditor(root, "a.bin")
    binary.edit.setPlainText("changed")
    binary.save()
    assert (root / "a.bin").read_bytes() == b"a\x00b"
    assert not binary.editable
    binary.close()


def test_settings_dialog_saves_controller(app, data_dir, monkeypatch):
    monkeypatch.setattr("relay.ui.settings.dialog.unavailable", lambda backend: "")
    backends = {
        "codex": Backend(label="Codex", kind="codex"),
        "claude": Backend(label="Claude", kind="claude"),
    }
    dialog = SettingsDialog({"controller": "claude", "checkpoint": True}, backends)
    assert dialog.values() == {
        "reduce_motion": False,
        "checkpoint": True,
        "controller": "claude",
        "supervision": "milestone",
        "wake_limit": 24,
    }
    dialog.limit.setValue(5)
    dialog.supervision.setCurrentIndex(dialog.supervision.findData("manual"))
    assert dialog.values()["supervision"] == "manual"
    assert dialog.values()["wake_limit"] == 5
    dialog.checkpoint.setChecked(False)
    assert dialog.values()["checkpoint"] is False
    dialog.close()


def test_models_dialog_saves_local_override(app, data_dir, tmp_path, monkeypatch):
    monkeypatch.setattr("relay.ui.settings.models.ROOT", tmp_path)
    dialog = ModelsDialog({"codex": Backend(label="Codex", kind="codex")})
    dialog.model.setCurrentText("gpt-5")
    dialog._save()
    text = (tmp_path / "agents.local.toml").read_text(encoding="utf-8")
    assert "[codex]" in text and 'model = "gpt-5"' in text
    assert dialog.result_backends()["codex"].model == "gpt-5"


def test_models_dialog_adds_opencode_and_preserves_default(app, data_dir):
    dialog = ModelsDialog({"codex": Backend(label="Codex", kind="codex")})
    dialog._add()
    assert dialog.kind.currentData() == "opencode"
    dialog.show_models(["deepseek/a", "glm/b"])
    assert not dialog.model.currentText()
    assert "2 models" in dialog.state.text()
    assert not hasattr(dialog, "secret")
    dialog.close()


def test_settings_errors_are_readable():
    with pytest.raises(ValueError) as info:
        Backend(label="x", kind="codex", model="--invalid")
    text = describe_error(info.value)
    assert "Model ID" in text
    assert "errors.pydantic.dev" not in text


def test_models_dialog_rejects_bad_cli_model(app, data_dir, tmp_path, monkeypatch):
    monkeypatch.setattr("relay.ui.settings.models.ROOT", tmp_path)
    monkeypatch.setattr(
        "relay.ui.settings.models.QMessageBox.warning", lambda *args, **kwargs: None
    )
    dialog = ModelsDialog({"codex": Backend(label="Codex", kind="codex")})
    dialog._add()
    dialog.model.setCurrentText("--bad")
    dialog._save()
    assert not (tmp_path / "agents.local.toml").exists()
    dialog.close()


def test_end_to_end_draft_session(app, data_dir, tmp_path, monkeypatch):
    root = tmp_path / "项目"
    root.mkdir()
    (root / "a.py").write_text("x = 1\n", encoding="utf-8")
    script = tmp_path / "session.py"
    script.write_text(
        """import json, sys
payload = sys.stdin.buffer.read().decode("utf-8", "replace")
def emit(text):
    print(json.dumps({"type": "item.completed",
                      "item": {"type": "agent_message", "text": text}}))
    print(json.dumps({"type": "turn.completed",
                      "usage": {"input_tokens": 4, "output_tokens": 2}}))
if "session lead agent" in payload:
    emit(json.dumps({"message": "先看项目结构，再给方案。", "plan": None},
                    ensure_ascii=False))
elif "workflow planner" in payload:
    emit(json.dumps({"name": "导出流程", "parallel": 1, "nodes": [
        {"id": "a", "name": "实现", "target": {"provider": "fake", "model": ""},
         "instruction": "加导出", "needs": [], "mode": "read",
         "confirm": False, "when": ""}]}, ensure_ascii=False))
elif "run supervisor" in payload:
    emit(json.dumps({"message": "进度正常。", "actions": []}, ensure_ascii=False))
else:
    emit("导出已加好")
""",
        encoding="utf-8",
    )

    def command(kind):
        return [sys.executable, str(script)]

    monkeypatch.setattr("relay.providers.base.cli_command", command)
    monkeypatch.setattr("relay.providers.cli.cli_command", command)
    store = Store(tmp_path / "runs.sqlite3")
    backends = {"fake": Backend(label="Fake", kind="codex")}
    bridge = Bridge(store, backends)
    window = MainWindow(store, bridge, backends, str(root))

    def wait(check, timeout=25):
        deadline = time.time() + timeout
        while time.time() < deadline:
            app.processEvents()
            window.poll()
            if check():
                return True
            time.sleep(0.04)
        return False

    window.show()
    assert not window.active.run_id
    assert window.composer.mode == "draft"

    window.composer.set_text("给库存页加导出")
    window.composer.send_button.click()
    # 等待 Qt 收到完成信号。后台写入数据库时，按钮可能仍处于禁用状态。
    assert wait(
        lambda: (
            window.active.run
            and window.composer.plan.isEnabled()
            and any(line.role == "controller" for line in window.active.run.chat)
        )
    )
    assert window.active.run.job.project == str(root)

    window.composer.plan.click()
    assert wait(lambda: window.thread.plan_card and window.thread.plan_card.start.isEnabled())

    window.thread.plan_card.start.click()
    assert wait(lambda: window.active.run.status == "completed")
    app.processEvents()
    window.poll()
    assert window.thread.result is not None
    assert window.board.cards["a"].property("state") == "completed"
    assert window.composer.mode == "done"
    window.close()


def test_end_to_end_with_fake_cli(app, data_dir, tmp_path, monkeypatch):
    script = tmp_path / "fake.py"
    script.write_text(
        "import json, sys\n"
        "sys.stdin.buffer.read()\n"
        "print(json.dumps({'type': 'item.completed', "
        "'item': {'type': 'agent_message', 'text': '完成'}}))\n"
        "print(json.dumps({'type': 'turn.completed', "
        "'usage': {'input_tokens': 3, 'output_tokens': 4}}))\n",
        encoding="utf-8",
    )

    def command(kind):
        return [sys.executable, str(script)]

    monkeypatch.setattr("relay.providers.base.cli_command", command)
    monkeypatch.setattr("relay.providers.cli.cli_command", command)
    store = Store(tmp_path / "runs.sqlite3")
    backends = {"fake": Backend(label="Fake", kind="codex")}
    bridge = Bridge(store, backends)
    window = MainWindow(store, bridge, backends)
    flow = Blueprint(
        name="单步",
        nodes=[
            Node(
                id="a",
                name="助手",
                target=Target(provider="fake"),
                instruction="直接回答。",
            )
        ],
    )
    job = Job(template="pipeline", question="测试一次真实调度", flow=flow)
    window.session.start_job(job)
    deadline = time.time() + 25
    result = None
    while time.time() < deadline:
        app.processEvents()
        if window.active.run_id:
            result = store.get(window.active.run_id)
            if result and result.status in {"completed", "failed", "cancelled"}:
                break
        time.sleep(0.05)
    assert result is not None, "任务没有启动"
    assert result.status == "completed", result.error
    assert result.steps["a"].text == "完成"
    assert result.steps["a"].tokens == 7
    window.poll()
    app.processEvents()
    assert window.board.cards["a"].property("state") == "completed"
    window.close()


def test_end_to_end_supervisor_chat(app, data_dir, tmp_path, monkeypatch):
    script = tmp_path / "supervisor.py"
    script.write_text(
        """import json,pathlib,sys
payload = sys.stdin.buffer.read().decode("utf-8", "replace")
counter = pathlib.Path(__file__).with_name("supervisor_count")
def emit(text):
    print(json.dumps({"type": "item.completed",
                      "item": {"type": "agent_message", "text": text}}))
    print(json.dumps({"type": "turn.completed",
                      "usage": {"input_tokens": 5, "output_tokens": 2}}))
if "run supervisor" in payload:
    n = int(counter.read_text()) if counter.exists() else 0
    n += 1
    counter.write_text(str(n))
    if n == 2:
        emit(json.dumps({"message": "收到，加一个复核节点。", "actions": [
            {"type": "spawn", "name": "复核", "instruction": "复核结果",
             "provider": "fake", "needs": ["a"], "reason": "用户要求"}
        ]}, ensure_ascii=False))
    else:
        emit(json.dumps({"message": "当前进度正常。", "actions": []},
                        ensure_ascii=False))
else:
    emit("节点完成")
""",
        encoding="utf-8",
    )

    def command(kind):
        return [sys.executable, str(script)]

    monkeypatch.setattr("relay.providers.base.cli_command", command)
    monkeypatch.setattr("relay.providers.cli.cli_command", command)
    store = Store(tmp_path / "runs.sqlite3")
    backends = {"fake": Backend(label="Fake", kind="codex")}
    bridge = Bridge(store, backends)
    window = MainWindow(store, bridge, backends)
    flow = Blueprint(
        name="监督",
        nodes=[
            Node(
                id="a",
                name="助手",
                target=Target(provider="fake"),
                instruction="先完成主任务。",
            )
        ],
    )
    job = Job(
        template="pipeline",
        question="测试总控",
        flow=flow,
        controller=Target(provider="fake"),
    )
    window.session.start_job(job)

    def wait_for(check, timeout=30):
        deadline = time.time() + timeout
        result = None
        while time.time() < deadline:
            app.processEvents()
            if window.active.run_id:
                result = store.get(window.active.run_id)
                if result and check(result):
                    return result
            time.sleep(0.05)
        return result

    result = wait_for(
        lambda run: (
            run.status == "completed"
            and "a" in run.steps
            and run.steps["a"].state == "completed"
        )
    )
    assert result is not None and result.status == "completed", result and result.error
    assert len(result.chat) >= 1 and result.chat[0].role == "controller"
    window.poll()
    app.processEvents()
    assert window.thread.run is not None
    labels = [label.text() for label in window.thread.body.findChildren(QLabel)]
    texts = [view.toPlainText() for view in window.thread.body.findChildren(QTextBrowser)]
    assert any("当前进度正常" in text for text in labels + texts)

    window.composer.set_text("请追加复核")
    window.composer.submit()
    result = wait_for(
        lambda run: (
            run.status == "completed"
            and "s1" in run.steps
            and run.steps["s1"].state == "completed"
        )
    )
    assert result is not None and result.status == "completed", result and result.error
    assert any(line.role == "user" for line in result.chat)
    assert result.wakes == 3
    window.poll()
    app.processEvents()
    window.close()


def test_end_to_end_edit_writes_and_undo(app, data_dir, tmp_path, monkeypatch):
    root = tmp_path / "项目"
    root.mkdir()
    (root / "a.py").write_bytes(b"x = 1\n")
    script = tmp_path / "edit.py"
    script.write_text(
        "import json, sys\n"
        "sys.stdin.buffer.read()\n"
        "from pathlib import Path\n"
        "assert 'workspace-write' in sys.argv\n"
        "assert Path('a.py').read_bytes()==b'x = 1\\n'\n"
        "Path('a.py').write_bytes(b'x = 2\\n')\n"
        "reply = '修好了'\n"
        "print(json.dumps({'type': 'item.completed', "
        "'item': {'type': 'agent_message', 'text': reply}}))\n"
        "print(json.dumps({'type': 'turn.completed', "
        "'usage': {'input_tokens': 2, 'output_tokens': 3}}))\n",
        encoding="utf-8",
    )

    def command(kind):
        return [sys.executable, str(script)]

    monkeypatch.setattr("relay.providers.base.cli_command", command)
    monkeypatch.setattr("relay.providers.cli.cli_command", command)
    store = Store(tmp_path / "runs.sqlite3")
    backends = {"fake": Backend(label="Fake", kind="codex")}
    bridge = Bridge(store, backends)
    window = MainWindow(store, bridge, backends, str(root))
    flow = Blueprint(
        name="改文件",
        nodes=[
            Node(
                id="edit",
                name="修改",
                target=Target(provider="fake"),
                instruction="修正 a.py。",
                mode="edit",
            )
        ],
    )
    job = Job(
        template="pipeline",
        question="把 x 改成 2",
        flow=flow,
        project=str(root),
        files=["a.py"],
    )
    window.session.start_job(job)
    deadline = time.time() + 25
    result = None
    approved = False
    while time.time() < deadline:
        app.processEvents()
        if window.active.run_id:
            result = store.get(window.active.run_id)
            if result and result.status == "waiting" and not approved:
                assert result.steps["edit"].reason == "原生执行确认"
                assert (root / "a.py").read_bytes() == b"x = 1\n"
                approved = True
                bridge.change(result.id, "approve", node="edit")
            if result and result.status in {"completed", "failed", "cancelled"}:
                break
        time.sleep(0.05)
    assert result is not None and result.status == "completed", result and result.error
    assert approved and result.steps["edit"].text == "修好了"
    assert (root / "a.py").read_bytes() == b"x = 2\n"
    assert len(result.applied) == 1
    window.poll()
    app.processEvents()
    assert "1 change(s)" in window.session_view.undo_button.text()
    assert window.thread.result is not None

    request = bridge.undo(window.active.run_id)
    window.requests.watch(request, window.runs.undone)
    for _ in range(100):
        app.processEvents()
        if (root / "a.py").read_bytes() == b"x = 1\n":
            break
        time.sleep(0.05)
    assert (root / "a.py").read_bytes() == b"x = 1\n"
    window.active.run.status = "completed"
    window.close()
