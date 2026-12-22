"""模板、场景与联合评审入口：管理内置流程、预设菜单、模板库与流程附着。"""

from PySide6.QtCore import QCoreApplication, QObject, QPoint
from PySide6.QtWidgets import QMainWindow, QMenu

from .... import config
from ....application import selection as policy
from ....core.blueprint import Blueprint
from ....core.turn import Turn
from ...session.library import TemplateLibrary, blocked_reason
from ...session.review import ReviewDialog
from ...session.scenarios import FLOW_NAMES
from ..active import ActiveSession
from ..session_view import SessionView
from .chat import ChatController
from .models import ModelController
from .team import TeamController


class TemplateController(QObject):
    def __init__(
        self,
        window: QMainWindow,
        active: ActiveSession,
        view: SessionView,
        models: ModelController,
        chat: ChatController,
        team: TeamController,
    ):
        super().__init__(window)
        self.window = window
        self.active = active
        self.view = view
        self.models = models
        self.chat = chat
        self.team = team

    def enter_scene(self, name):
        if self.active.creating or not self.models.ready_to_send():
            return
        usable = self.models.usable_backends()
        chair = self.models.selection().target
        if chair.provider not in usable:
            self.models.open_model_picker()
            return
        flows = () if name == "collaborative-review" else self.make_flows()
        flow = policy.select_scenario_flow(name, FLOW_NAMES, flows, chair, list(usable))
        if not flow:
            return
        if policy.missing_providers(flow, usable):
            self.window.statusBar().showMessage(
                QCoreApplication.translate(
                    "SessionActions",
                    "Some agents are unavailable. Check the installation or switch models",
                ),
                8000,
            )
            self.models.open_model_picker()
            return
        self.attach_template(flow)
        self.view.composer.focus()

    def template_menu(self):
        if self.active.run and not self.active.run.draft:
            return
        menu = QMenu(self.window)
        usable = self.models.usable_backends()
        menu.addAction(
            QCoreApplication.translate("SessionActions", "Collaborative review…"),
            self.open_review,
        )
        menu.addAction(
            QCoreApplication.translate("SessionActions", "Browse and manage templates…"),
            self.open_library,
        )
        menu.setToolTipsVisible(True)
        custom = config.list_presets()
        for label, group in (
            (
                QCoreApplication.translate("SessionActions", "My templates"),
                custom[:5],
            ),
            (
                QCoreApplication.translate("SessionActions", "Built-in workflows"),
                self.builtin_flows(),
            ),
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
        menu.exec(self.view.composer.template.mapToGlobal(QPoint(0, 0)))
        menu.deleteLater()

    def open_library(self):
        if self.active.free_mode:
            self.window.statusBar().showMessage(
                QCoreApplication.translate(
                    "SessionActions", "Switch to Workflows on the left to use templates"
                ),
                4000,
            )
            return
        if self.active.run and not self.active.run.draft:
            self.window.statusBar().showMessage(
                QCoreApplication.translate(
                    "SessionActions", "Use templates in a new chat or draft"
                ),
                4000,
            )
            return
        dialog = TemplateLibrary(
            self.builtin_flows(),
            self.models.backends,
            self.models.usable_backends(),
            self.window,
        )
        if dialog.exec() == dialog.DialogCode.Accepted and dialog.flow:
            self.attach_template(dialog.flow)
        dialog.deleteLater()

    def open_review(self):
        if self.active.free_mode:
            self.team.delegate()
            return
        if self.active.run and not self.active.run.draft:
            return
        usable = self.models.usable_backends()
        target = self.models.selection().target
        if not target or target.provider not in usable:
            self.models.open_model_picker()
            self.window.statusBar().showMessage(
                QCoreApplication.translate(
                    "SessionActions",
                    "Choose an available lead agent model before creating a collaborative review",
                ),
                5000,
            )
            return
        dialog = ReviewDialog(usable, target, self.window)
        if dialog.exec() == dialog.DialogCode.Accepted:
            self.attach_template(dialog.flow)
        dialog.deleteLater()

    def attach_template(self, flow: Blueprint):
        if self.active.free_mode:
            self.window.statusBar().showMessage(
                QCoreApplication.translate(
                    "SessionActions", "Use fixed workflows in a regular chat"
                ),
                4000,
            )
            return
        if self.active.run and not self.active.run.draft:
            return
        copy = Blueprint.model_validate(flow.model_dump())
        self.chat.enqueue(
            Turn(kind="template", text="", flow=copy, selection=self.models.selection())
        )

    def builtin_flows(self) -> list[Blueprint]:
        return policy.builtin_workflows(
            self.models.backends,
            list(self.models.usable_backends()),
            self.models.selection().target,
        )

    def make_flows(self) -> list[Blueprint]:
        return self.builtin_flows() + config.list_presets()

    def pick_providers(self) -> tuple[str, str, str]:
        return policy.pick_role_providers(
            self.models.backends,
            list(self.models.usable_backends()),
            self.models.selection().target,
        )
