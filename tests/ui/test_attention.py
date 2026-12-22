from relay.ui.session.delivery import DeliveryDialog

from .support import build_run


def test_pending_rows_and_f6_keep_separate_unsent_replies(window, tmp_path, app):
    run = build_run(tmp_path)
    window.store.save(run)
    window.activate_session(run)
    card = window.thread.result
    assert card.key == "design" and "quality" in card.lines
    card.lines["quality"].click()
    assert window.active.selected == "quality"
    window.panel.feedback.setPlainText("回答质量问题")
    window.next_action.trigger()
    assert window.active.selected == "design" and not window.panel.feedback.toPlainText()
    window.panel.feedback.setPlainText("建议调整设计")
    window.runs.next_attention()
    assert window.panel.feedback.toPlainText() == "回答质量问题"
    window.close_panel()
    window.runs.next_attention()
    assert window.panel.feedback.toPlainText() == "建议调整设计"
    card.toggle.click()
    assert set(card.lines) == set(run.steps)
    previous = card.lines["quality"]
    window.show_run(run)
    assert card.lines["quality"] is previous
    card.toggle.click()
    assert list(card.lines) == ["quality"]
    app.processEvents()


def test_confirm_does_not_repeat_on_double_click(window, tmp_path):
    run = build_run(tmp_path)
    window.store.save(run)
    window.activate_session(run)
    window.select_node("design")
    window.panel.primary.click()
    window.panel.primary.click()
    assert len([call for call in window.bridge.calls if call[0] == "change"]) == 1
    window.bridge.failed.emit(window.bridge.count, "失败")
    window.panel.primary.click()
    assert len([call for call in window.bridge.calls if call[0] == "change"]) == 2


def test_completed_output_preview_includes_only_checked_records(window, tmp_path):
    run = build_run(tmp_path)
    run.status = "completed"
    for step in run.steps.values():
        step.state = "completed"
    dialog = DeliveryDialog(run, window)
    assert not dialog.save.isEnabled()
    dialog.select(lambda _: True)
    assert dialog.save.isEnabled()
    assert dialog.chosen() == tuple(dialog.entries)
    dialog.items.setCurrentRow(1)
    assert dialog.entries[1].path in dialog.path.full
    dialog.select(lambda _: False)
    assert not dialog.save.isEnabled() and not dialog.chosen()
    dialog.close()
