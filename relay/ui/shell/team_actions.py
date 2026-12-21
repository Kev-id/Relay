"""自由协作的入口、任务确认与状态板。生成提案和启动成员分别走不同的请求。"""

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QMessageBox
from shiboken6 import isValid

from ...core.turn import Turn
from ..session.dispatch import BriefDialog, DispatchCard


class TeamActions:
    def select_mode(self, free):
        self.sidebar.modes.button(0 if free else 1).setChecked(True)
        if free != self.free_mode:
            self.free_mode = free
            self._remember("mode", "free" if free else "workflow")
            self.sessions_key = None

    def switch_mode(self, free):
        if self.free_mode == free:
            return
        self._keep_edits()
        self.select_mode(free)
        self.set_history_filter("全部会话")
        self.sidebar.search.clear()
        self._activate(None)

    def try_example(self, text):
        edit = self.composer.input
        if not edit.toPlainText().strip():
            self.composer.set_text(text)
        else:
            edit.insertPlainText(text)
        self.composer.focus()

    def delegate(self):
        if not self.free_mode or not self._ready_to_send():
            return
        choices = self.usable_backends()
        if not choices:
            self.open_models()
            return
        self.show_board(False)
        owner = self.draft_key
        initial = self.composer.input.toPlainText()
        dialog = BriefDialog(choices, initial, self)
        if dialog.exec() == dialog.DialogCode.Accepted and owner == self.draft_key:
            brief = dialog.brief()
            label = brief.provider
            if self.composer.input.toPlainText() == initial:
                self.composer.input.clear()
            self._draft().refine = None
            self.enqueue(
                Turn(
                    kind="team",
                    text=f"请交给 {label} 完成\n\n{brief.text}",
                    selection=self.selection(),
                    brief=brief,
                )
            )
        dialog.deleteLater()

    def discuss(self, number):
        self._keep_edits()
        self._draft().refine = number
        self.save_timer.start()
        self._sync_busy()
        self.composer.focus()

    def dismiss_brief(self):
        self._draft().refine = None
        self.save_timer.start()
        if self.run and self.run.team and self.run.team.brief:
            self.control_team(self.run.team.revision, "dismiss", [], None)
        self.update_head()

    def sync_team(self):
        team = self.run.team if self.run else None
        free = self.free_mode
        self.sidebar.modes.button(0 if free else 1).setChecked(True)
        self.composer.set_team(free, team)
        view = self.session_view
        empty = not view.welcome.isHidden()
        view.welcome.set_free(free)
        view.scene_host.setVisible(empty and not free)
        view.hint.setVisible(empty and not free)
        view.guide.setVisible(empty and free)
        if not free:
            return
        if empty and getattr(self, "guide_keys", None) != tuple(self.backends):
            self.guide_keys = tuple(self.backends)
            view.guide.examples([self.backends[k].label for k in self.usable_backends()])
        if team:
            view.pill.setText("自由协作")
            if view.board_mode.isChecked():
                self.team_board.refresh()
            self.sync_card(team)

    def _keep_edits(self):
        card = self.thread.dispatch_card
        if card and isValid(card):
            for index, n in enumerate(card.numbers):
                try:
                    self.dispatch_edits.setdefault(card.owner, {})[n] = card.editors.widget(
                        index
                    ).value()
                except ValueError:
                    continue

    def sync_card(self, team):
        proposed = [w for w in team.work if w.phase == "proposed"]
        numbers = [w.number for w in proposed]
        ref = self._draft().refine
        if ref and ref not in numbers:
            self._draft().refine = None
            ref = None
        if ref:
            self.composer.team_progress.setText(f"正在和总控讨论 #{ref} · 写下需要调整的部分")
            self.composer.team_progress.show()
            self.composer.dismiss_brief.show()
            self.composer.input.setPlaceholderText("想让总控怎样修改这项指派？")
        card = self.thread.dispatch_card
        if card and (card.numbers != numbers or card.owner != self.run_id):
            self._keep_edits()
            self.thread.box.removeWidget(card)
            card.hide()
            card.deleteLater()
            self.thread.dispatch_card = card = None
        if not proposed:
            self.dispatch_edits.pop(self.run_id, None)
            return
        if card is None:
            choices = {k: b for k, b in self.backends.items() if k != "offline"}
            if not choices:
                view = self.session_view
                view.set_error("请先在本机 Agent 中添加 CLI")
                return
            saved = self.dispatch_edits.get(self.run_id, {})
            card = DispatchCard(proposed, choices, saved)
            card.owner = self.run_id
            card.approve.connect(self.approve_assignments)
            card.cancel.connect(self.drop_assignment)
            card.refine.connect(self.discuss)
            self.thread.dispatch_card = card
            self.thread.box.addWidget(card)
            QTimer.singleShot(0, self.thread, self.thread.jump_latest)
        card.setVisible(not ref)
        card.setEnabled(not self.current and self.run_id not in self.confirming)

    def approve_assignments(self, edits):
        owner = self.run_id
        if not self.run or not self.run.team or owner in self.confirming or self.current:
            return
        card = self.thread.dispatch_card
        card.setEnabled(False)
        self.confirming.add(owner)
        request = self.bridge.approve_team(owner, self.run.team.revision, edits)

        def done(ok, result):
            self.confirming.discard(owner)
            if self.run_id == owner:
                self.poll()
                self._sync_busy()
                if not ok:
                    if card is self.thread.dispatch_card:
                        card.fail(str(result))
                    else:
                        self.session_view.set_error(str(result))
            elif not ok:
                self.notify_session(owner, "指派未启动")
            self.refresh_sessions()

        self.requests[request] = done

    def drop_assignment(self, number):
        self.control_team(self.run.team.revision, "shelve", [number], None)

    def control_team(self, revision, action, numbers, dialog, target=None):
        owner = dialog.key if dialog else self.run_id
        if owner != self.run_id:
            return
        request = self.bridge.team_action(owner, revision, action, numbers, target)

        def result(ok, payload):
            if owner == self.run_id:
                self.poll()
                if dialog and isValid(dialog) and dialog.isVisible():
                    dialog.refresh()
                    if not ok:
                        QMessageBox.warning(dialog, "操作未完成", str(payload))
                elif not ok:
                    self.statusBar().showMessage(str(payload), 6000)
            self.refresh_sessions()

        self.requests[request] = result
