"""对照、匿名与引用行为只读取结果快照，草稿仍由会话保存。"""

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from relay.core.review import review_flow
from relay.core.state import ChatLine, Job, Run, Step
from relay.providers import Target
from relay.ui.session.results import ResultsDialog


def comparison():
    members = [Target(provider="codex"), Target(provider="claude"), Target(provider="other")]
    flow = review_flow(members, members[0])
    job = Job(template="pipeline", controller=members[0], flow=flow, question="对比库存策略")
    run = Run(job=job, status="completed")
    for i, node in enumerate(flow.nodes):
        run.steps[node.id] = Step(
            source=node.target.provider,
            title=node.name,
            text=f"方案{i} 根据需求变化建模。\n\n再次检查需求。",
            state="completed",
            tokens=100 + i,
        )
    run.previous["idea_1"] = [run.steps["idea_1"].model_copy(update={"text": "早期结果"})]
    run.steps["idea_3"].state = "failed"
    return run


def test_completed_result_stays_in_chat_and_does_not_duplicate_last_message(window):
    run = comparison()
    run.steps["idea_3"].state = "skipped"
    window.store.save(run)
    window.activate_session(run)
    answer = window.thread.result.answers
    assert answer.key == "conclusion"
    assert "根据需求变化建模" in answer.reply.toPlainText()
    before = answer.reply
    window.show_run(run)
    assert answer.reply is before and answer.picker.isHidden()
    run.add_line(ChatLine(role="controller", text=run.steps["conclusion"].text))
    window.show_run(run)
    assert answer.reply is None and answer.isHidden()


def test_chat_search_switches_multiple_final_outputs_and_details(window, app):
    run = comparison()
    run.job.flow.nodes = run.job.flow.nodes[:2]
    run.steps = {key: run.steps[key] for key in ("idea_1", "idea_2")}
    run.steps["idea_2"].text = "**独有信息**"
    window.store.save(run)
    window.activate_session(run)
    answer = window.thread.result.answers
    assert answer.key == "idea_1" and not answer.picker.isHidden()
    window.find_messages()
    window.session_view.finder.input.setText("独有信息")
    app.processEvents()
    assert answer.key == "idea_2" and answer.reply.textCursor().selectedText() == "独有信息"
    window.thread.result.button.click()
    assert window.active.selected == "idea_2"


def test_blind_uses_only_completed_peers_and_reveals_in_place(app):
    run = comparison()
    dialog = ResultsDialog(run)
    dialog.show()
    dialog.blind.click()
    assert not dialog.recap_button.isEnabled()
    left, right = dialog.panes
    assert left.picker.count() == 2
    assert {pane.entry().key for pane in dialog.panes} == {"idea_1", "idea_2"}
    assert left.picker.currentText() == "Candidate 1"
    assert not dialog.export_button.isEnabled()
    assert all(p.entry().step.source not in p.meta.text() for p in dialog.panes)
    assert all(not p.entry().previous for p in dialog.panes)
    selected = right.entry()
    assert right.output.find("检查")
    dialog.blind.click()
    assert right.entry() is selected
    assert right.output.textCursor().selectedText() == "检查"
    assert selected.step.source in right.meta.text()
    assert dialog.export_button.isEnabled()
    left.picker.setCurrentIndex(left.picker.count() - 1)
    assert left.output.toPlainText() == "早期结果"
    dialog.close()


def test_recap_of_previous_run_is_local_and_does_not_disturb_comparison(app):
    run = comparison()
    run.steps["conclusion"].report.decisions = ["保留较稳的方案"]
    run.steps["idea_2"].report.risks = ["成本口径需核对"]
    dialog = ResultsDialog(run)
    dialog.show()
    dialog.panes[0].picker.setCurrentIndex(2)
    dialog.recap_button.click()
    assert not dialog.blind.isEnabled() and dialog.split.isHidden()
    assert "保留较稳的方案" in dialog.recap.toPlainText()
    dialog.search.setText("成本口径")
    dialog.find()
    assert dialog.recap.textCursor().selectedText() == "成本口径"
    dialog.recap_button.click()
    assert dialog.blind.isEnabled() and dialog.panes[0].picker.currentIndex() == 2
    dialog.close()


def test_search_moves_both_ways_and_quote_respects_selection(app):
    dialog = ResultsDialog(comparison())
    dialog.show()
    app.processEvents()
    left = dialog.panes[0]
    dialog.search.setText("需求")
    dialog.find()
    first = left.output.textCursor().position()
    dialog.find()
    assert left.output.textCursor().position() > first
    dialog.find(True)
    assert left.output.textCursor().position() == first
    dialog.search.setText("")
    assert "records" in dialog.status.text()
    left.quote.click()
    assert "> 需求" in dialog.reference and "变化" not in dialog.reference
    assert "独立方案" in dialog.reference


def test_large_quote_requires_smaller_selection(app):
    dialog = ResultsDialog(comparison(), draft_size=7999)
    dialog.panes[0].quote.click()
    assert "limit" in dialog.status.text()
    assert not dialog.reference
    dialog.close()


def test_quote_returns_to_chat_keeps_draft_and_is_undoable(window, monkeypatch):
    run = comparison()
    window.store.save(run)
    window.activate_session(run)
    window.show_board(True)
    window.composer.set_text("先保留这段文字")
    before = list(window.bridge.turns)

    def choose(dialog):
        assert dialog.panes[0].output.find("根据需求变化建模")
        dialog.panes[0].quote.click()
        return dialog.result()

    monkeypatch.setattr(ResultsDialog, "exec", choose)
    window.runs.compare_results()
    editor = window.composer.input
    assert window.thread.isVisible()
    assert editor.toPlainText().startswith('先保留这段文字\n\nQuoted "独立方案 A"')
    assert "> 根据需求变化建模" in editor.toPlainText()
    assert window.active.draft().text == editor.toPlainText()
    assert window.bridge.turns == before
    QTest.keyClick(editor, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert editor.toPlainText() == "先保留这段文字"
