"""会话动作：新建会话、对话、出方案、开始运行、模板与附件。"""

from pathlib import Path

from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QMenu, QMessageBox

from ... import config, prompts
from ...core.blueprint import Blueprint, presets
from ...core.review import review_flow
from ...core.state import Job, Run
from ...core.turn import Turn
from ...providers import Target
from ..files import FilePicker
from ..node import BlueprintDialog
from ..session.commands import CommandMenu
from ..session.library import TemplateLibrary, blocked_reason
from ..session.review import ReviewDialog
from .outbox import Outbox


class SessionActions(Outbox):
    """创建会话，提交用户意图。排队与回调由 Outbox 按会话隔离。"""

    def open_commands(self):
        actions = []
        if not self.run or self.run.draft:
            actions.extend(
                [
                    ("plan", "生成工作流方案", "workflow", self.request_plan),
                    ("review", "联合评审", "list-checks", self.open_review),
                    ("model", "切换模型", "cpu", self.open_model_picker),
                    ("file", "添加项目文件", "paperclip", self.pick_files),
                    ("project", "选择工作区", "folder", self.choose_workspace),
                    ("template", "搜索和管理模板", "layout-template", self.open_library),
                ]
            )
        if self.free_mode:
            actions = [a for a in actions if a[0] not in {"plan", "review", "template"}]
            actions.insert(0, ("assign", "任务指派", "message-square", self.delegate))
            if self.run:
                actions.append(
                    ("status", "CLI 状态板", "layout-dashboard", lambda: self.show_board(True))
                )
        if self.run:
            actions.append(("search", "查找当前对话", "search", self.find_messages))
            if self.run.job.flow:
                actions.append(
                    ("board", "查看工作流", "workflow", lambda: self.show_board(True))
                )
            if self.run.steps:
                actions.append(("results", "查看结果对照", "list-checks", self.compare_results))
        actions.extend(
            [
                ("new", "新建会话", "plus", self.new_session),
                ("history", "搜索历史会话", "message-square", self.focus_search),
                ("settings", "打开偏好设置", "settings", self.open_settings),
            ]
        )
        self._show_menu(CommandMenu(self.composer.input, actions))

    def new_session(self, goal: str = ""):
        if isinstance(goal, str) and goal.strip():
            self.create_session(goal)
            return
        # 未发送内容之前不生成空的数据库记录。
        if not self.run:
            self.composer.focus()
            return
        self._activate(None)

    def fork_session(self):
        if self.run and not self.current:
            request = self.bridge.fork(self.run_id)
            owner = self.run_id

            def done(ok, result):
                if self.run_id == owner:
                    self._started(ok, result)
                self.refresh_sessions()

            self.requests[request] = done

    def new_session_in(self, path: Path, goal: str = ""):
        self.create_session(goal, str(path))

    def create_session(self, goal: str = "", project: str | None = None, *, then=None):
        if self.creating:
            return
        root = project if project is not None else str(self.project or "")
        target = self.default_target()
        request = (
            self.bridge.session(root, target, free=True)
            if self.free_mode
            else self.bridge.session(root, target)
        )
        self.creating = request
        key = self.creating_key = self.draft_key
        from_home = not self.run and project is None
        self._sync_busy()

        def created(ok, payload):
            self.creating = 0
            self.creating_key = ""
            if from_home and ok:
                # 创建数据库记录也有延迟。这段时间继续收到的输入全部随原会话迁移。
                draft = self.drafts.pop(key)
                if draft.choice:
                    draft.choice = draft.choice.model_copy(
                        update={"target": self.default_target()}
                    )
                self.drafts[payload.id] = draft
                if key in self.paused:
                    self.paused.discard(key)
                    self.paused.add(payload.id)
                if self.draft_key == key:
                    self.set_history_filter("全部会话")
                    self.sidebar.search.clear()
                    self._activate(payload)
                    if goal:
                        self.send_text(goal)
                    if then:
                        then()
                self.advance(payload.id)
                self.save_timer.start()
            elif key == self.draft_key:
                draft = self._draft()
                if not ok and draft.queue:
                    if len(draft.queue) == 1 and not draft.text and draft.queue[0].text:
                        self.composer.set_text(draft.queue.pop().text)
                    else:
                        self.paused.add(key)
                self._sync_busy()
                self._session_ready(ok, payload, goal)
                if ok and then:
                    then()
            self.refresh_sessions()

        self.requests[request] = created

    def _session_ready(self, ok: bool, payload, goal: str):
        if not ok:
            QMessageBox.warning(self, "会话未能创建", str(payload))
            return
        initial = self.composer.input.toPlainText() if not self.run else ""
        self.set_history_filter("全部会话")
        self.sidebar.search.clear()
        key = self.draft_key
        self._activate(payload)
        if initial:
            self.drafts.pop(key, None)
        self.composer.set_text(goal or initial)
        if goal:
            self.send_text(goal)

    def _activate(self, run: Run | None):
        self._keep_edits()
        if self.quick_menu:
            self.quick_menu.hide()
        if run:
            self.select_mode(run.team is not None)
        self.run_id = run.id if run else ""
        self.run = run
        self.serial = run.saved_serial if run else -1
        self.selected = ""
        self.board.selected = ""
        self.board.clear()
        self.panel.clear()
        self.panel.hide()
        self.detail.clear()
        self.session_view.finder.dismiss()
        self.thread.set_run(None)
        self._remember("run", self.run_id)
        if run:
            self.clear_project()
        self.stack.setCurrentWidget(self.session_view)
        self.show_board(False)
        self.composer.set_text(self._draft().text)
        self.notices.pop(self.run_id, None)
        if run:
            self.show_run(run)
        else:
            self.update_head()
        self._sync_busy()
        self.sessions_key = None
        self.refresh_sessions()
        self.composer.focus()

    def _ready_to_send(self):
        if not self.selection().target:
            self.open_model_picker()
            self.statusBar().showMessage("请选择模型后重新发送，输入内容已保留", 5000)
            return False
        return True

    def send_text(self, text: str):
        if not text.strip() or not self._ready_to_send():
            return
        if self.run and not self.run.job.flow and not self.run.draft:
            return
        if self.free_mode:
            self.enqueue(
                Turn(
                    kind="team",
                    text=text,
                    selection=self.selection(),
                    refine=self._draft().refine,
                    proposal=self.dispatch_edits.get(self.run_id, {}).get(self._draft().refine),
                )
            )
            return
        try:
            prompts.remember(text)
            self.composer.input.set_history(prompts.history()[::-1])
        except OSError:
            self.statusBar().showMessage("输入历史未能保存，本次仍会发送", 5000)
        pending = self.pending.get(self.run_id)
        launching = pending and pending.turn and pending.turn.kind == "begin"
        kind = "message" if launching or (self.run and not self.run.draft) else "consult"
        self.enqueue(Turn(kind=kind, text=text, selection=self.selection()))

    def request_plan(self):
        if self.free_mode:
            self.delegate()
            return
        if not self._ready_to_send():
            return
        prompt = self.composer.input.toPlainText().strip()
        if not prompt and not (self.run and self.run.job.question) and not self.current:
            self.statusBar().showMessage("请先描述任务，或选择一个模板", 5000)
            self.composer.focus()
            return
        if not self.run or self.run.draft:
            self.enqueue(Turn(kind="plan", text=prompt, selection=self.selection()))

    def begin_run(self):
        if (
            self.current
            or self._draft().queue
            or not self.run
            or not self.run.draft
            or not self.run.job.flow
        ):
            return
        text = self.composer.input.toPlainText().strip()
        if not text and not self.run.job.question:
            self.statusBar().showMessage("请在输入框填写具体任务，再开始运行", 5000)
            self.composer.focus()
            return
        if not self.project and any(n.mode != "read" for n in self.run.job.flow.nodes):
            self.choose_workspace(then=self.begin_run)
            return
        self.show_board(False)
        self.enqueue(Turn(kind="begin", text=text, selection=self.selection()))

    def edit_plan(self, node_id: str = ""):
        if not isinstance(node_id, str):
            node_id = ""
        if not self.run or not self.run.draft or not self.run.job.flow:
            return
        if self.current:
            return
        dialog = BlueprintDialog(self.run.job.flow, self.backends, self)
        if node_id:
            dialog.select_node(node_id)
        accepted = dialog.exec() == BlueprintDialog.DialogCode.Accepted
        flow = dialog.blueprint
        dialog.deleteLater()
        if not accepted or flow is None:
            return
        request = self.bridge.edit_plan(self.run_id, flow)
        self.track(request, "更新方案", then=lambda: self.show_board(False))

    def enter_scene(self, name):
        if self.creating or not self._ready_to_send():
            return
        usable = self.usable_backends()
        chair = self.selection().target
        if chair.provider not in usable:
            self.open_model_picker()
            return
        if name == "联合评审":
            other = next((key for key in usable if key != chair.provider), None)
            member = Target(provider=other) if other else chair
            self.attach_template(review_flow([chair, member], chair))
            self.composer.focus()
            return
        flow = next((f for f in self.make_flows() if f.name == name), None)
        if not flow:
            return
        if any(n.target.provider not in usable for n in flow.nodes):
            self.statusBar().showMessage("有 Agent 不可用，请检查安装或更换模型", 8000)
            self.open_model_picker()
            return
        self.attach_template(flow)
        self.composer.focus()

    def template_menu(self):
        if self.run and not self.run.draft:
            return
        menu = QMenu(self)
        usable = self.usable_backends()
        menu.addAction("联合评审…", self.open_review)
        menu.addAction("浏览与管理模板…", self.open_library)
        menu.setToolTipsVisible(True)
        custom = config.list_presets()
        for label, group in (
            ("我的模板", custom[:5]),
            ("内置工作流", self.builtin_flows()),
        ):
            if not group:
                continue
            menu.addSection(label)
            for flow in group:
                action = menu.addAction(
                    flow.name.replace("&", "&&"),
                    lambda _=False, item=flow: self.attach_template(item),
                )
                reason = blocked_reason(flow, usable)
                action.setToolTip(reason or " → ".join(n.name for n in flow.nodes))
                action.setEnabled(not reason)
        menu.exec(self.composer.template.mapToGlobal(QPoint(0, 0)))
        menu.deleteLater()

    def open_library(self):
        if self.free_mode:
            self.statusBar().showMessage("请在左侧切换到「方案工作流」使用模板", 4000)
            return
        if self.run and not self.run.draft:
            self.statusBar().showMessage("请在新会话或草稿中使用模板", 4000)
            return
        dialog = TemplateLibrary(
            self.builtin_flows(), self.backends, self.usable_backends(), self
        )
        if dialog.exec() == dialog.DialogCode.Accepted and dialog.flow:
            self.attach_template(dialog.flow)
        dialog.deleteLater()

    def open_review(self):
        if self.free_mode:
            self.delegate()
            return
        if self.run and not self.run.draft:
            return
        usable = self.usable_backends()
        target = self.selection().target
        if not target or target.provider not in usable:
            self.open_model_picker()
            self.statusBar().showMessage("请先选择可用的总控模型，再创建联合评审", 5000)
            return
        dialog = ReviewDialog(usable, target, self)
        if dialog.exec() == dialog.DialogCode.Accepted:
            self.attach_template(dialog.flow)
        dialog.deleteLater()

    def attach_template(self, flow: Blueprint):
        if self.free_mode:
            self.statusBar().showMessage("请在普通会话中使用固定工作流", 4000)
            return
        if self.run and not self.run.draft:
            return
        copy = Blueprint.model_validate(flow.model_dump())
        self.enqueue(Turn(kind="template", text="", flow=copy, selection=self.selection()))

    def pick_files(self):
        if self.run and not self.run.draft:
            return
        if not self.project:
            self.choose_workspace(then=self.pick_files)
            return
        chosen = list(self.selection().files)
        dialog = FilePicker(self.project, list(chosen), self)
        accepted = dialog.exec() == FilePicker.DialogCode.Accepted
        dialog.deleteLater()
        if not accepted:
            return
        picked = dialog.selection()
        if chosen == picked:
            return

        self.choose_files(picked)

    def choose_files(self, picked):
        self.stage_choice(files=tuple(picked))

    def remove_attachment(self, name):
        self.choose_files([item for item in self.selection().files if item != name])

    def builtin_flows(self) -> list[Blueprint]:
        flows = presets(*self.pick_providers())
        selected = self.selection().target
        for flow in flows:
            flow.inherit_selection(selected)
        return flows

    def make_flows(self) -> list[Blueprint]:
        return self.builtin_flows() + config.list_presets()

    def pick_providers(self) -> tuple[str, str, str]:
        usable = list(self.usable_backends())
        target = self.selection().target
        if target and target.provider in usable:
            usable.remove(target.provider)
            usable.insert(0, target.provider)
        every = [key for key in self.backends if key != "offline"]
        if not every:
            return "codex", "claude", "codex"
        first = (usable or every)[0]
        second = (usable or every)[1] if len(usable or every) > 1 else first
        return first, second, first

    def start_job(self, job: Job):
        request = self.bridge.start(job)
        self.requests[request] = self._started

    def _started(self, ok: bool, payload):
        if not ok:
            QMessageBox.warning(self, "任务未能启动", str(payload))
            return
        self._activate(payload)
