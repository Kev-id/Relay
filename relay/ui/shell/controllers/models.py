"""模型与服务动作：可用服务、默认总控、模型选择、设置与服务对话框。"""

from dataclasses import dataclass

from PySide6.QtCore import QT_TRANSLATE_NOOP, QCoreApplication, QObject, Signal
from PySide6.QtWidgets import QApplication, QMainWindow, QMessageBox
from shiboken6 import isValid

from .... import config, i18n
from ....application import selection as policy
from ....application.requests import Requests
from ....model_catalog import REFRESHABLE
from ....providers import Backend, Target, load_backends
from ... import theme
from ...labels import unavailable
from ...settings import ModelPicker, ModelsDialog, SettingsDialog
from ...settings.quick_picker import DEPTH_LABELS, DepthMenu, ModelMenu, supports_depth
from ..active import ActiveSession
from ..session_view import SessionView

REASONING_LABELS = {
    "": QT_TRANSLATE_NOOP("labels", "Default"),
    "low": QT_TRANSLATE_NOOP("labels", "Low"),
    "medium": QT_TRANSLATE_NOOP("labels", "Medium"),
    "high": QT_TRANSLATE_NOOP("labels", "High"),
}


@dataclass(frozen=True)
class MenuFetch:
    request_id: int
    menu: ModelMenu
    provider: str


class ModelController(QObject):
    save_requested = Signal()
    retry_started = Signal(int, str)

    def __init__(
        self,
        window: QMainWindow,
        active: ActiveSession,
        requests: Requests,
        view: SessionView,
        backends: dict[str, Backend],
    ):
        super().__init__(window)
        self.window = window
        self.active = active
        self.requests = requests
        self.view = view
        self.backends = backends
        self.quick_menu = None
        self._menu_fetch: MenuFetch | None = None
        self.model_request = 0
        self.models_dialog: ModelsDialog | None = None
        self.picker_dialog: ModelPicker | None = None

    def usable_backends(self) -> dict[str, Backend]:
        return policy.usable_backends(self.backends, is_unavailable=unavailable)

    def update_services(self):
        choice = self.selection()
        target = choice.target
        label = self.target_label(target)
        backend = self.backends.get(target.provider) if target else None
        depth = target.reasoning if target else ""
        name = (
            self.target_label(target.model_copy(update={"reasoning": ""})) if target else label
        )
        self.view.composer.set_model(name, target.model if target else "")
        self.view.composer.model.setToolTip(
            label
            if not self.active.run or self.active.run.draft
            else QCoreApplication.translate(
                "ModelActions", "The model of this run is fixed · {}"
            ).format(label)
        )
        self.view.composer.set_depth(
            QCoreApplication.translate("labels", DEPTH_LABELS.get(depth, DEPTH_LABELS[""])),
            supports_depth(backend),
        )
        self.view.composer.set_files(choice.files)
        if self.view.thread.plan_card:
            self.view.thread.plan_card.preview.configure(choice, self.backends)

    def controller_key(self) -> str:
        return policy.controller_key(
            self.active.settings, self.backends, is_unavailable=unavailable
        )

    def default_target(self) -> Target | None:
        return policy.default_target(
            self.active.settings, self.backends, is_unavailable=unavailable
        )

    def target_label(self, target: Target | None) -> str:
        if target is None:
            return QCoreApplication.translate("ModelActions", "Choose a model")
        backend = self.backends.get(target.provider)
        parts = [backend.label if backend else target.provider]
        if target.model:
            parts.append(target.model)
        if target.reasoning:
            parts.append(
                QCoreApplication.translate("labels", REASONING_LABELS.get(target.reasoning, ""))
            )
        return " · ".join(part for part in parts if part)

    @property
    def menu_request(self) -> int:
        return self._menu_fetch.request_id if self._menu_fetch else 0

    def close_menu(self):
        menu = self.quick_menu
        if menu is not None:
            self._close_menu(menu)
            if isValid(menu):
                menu.hide()

    def show_menu(self, menu):
        self.close_menu()
        self.quick_menu = menu
        self.view.scenarios.menu_open = True
        menu.dismissed.connect(lambda m=menu: self._close_menu(m))
        menu.destroyed.connect(lambda _=None, m=menu: self._close_menu(m))
        menu.open()
        if self.quick_menu is menu and not menu.isVisible():
            self._close_menu(menu)
            if isValid(menu):
                menu.deleteLater()

    def _close_menu(self, menu=None):
        if menu is not None and menu is not self.quick_menu:
            return
        self._cancel_menu_fetch()
        self.quick_menu = None
        self.view.scenarios.menu_open = False

    def _cancel_menu_fetch(self, menu=None):
        pending = self._menu_fetch
        if pending is None:
            return
        if menu is not None and pending.menu is not menu:
            return
        self._menu_fetch = None
        self.requests.cancel(pending.request_id)
        if isValid(pending.menu):
            pending.menu.set_fetching("")

    def _menu_fetch_current(self, menu: object, provider: str) -> bool:
        return bool(
            isinstance(menu, ModelMenu)
            and isValid(menu)
            and menu is self.quick_menu
            and menu.isVisible()
            and menu.provider == provider
        )

    def _fetch_menu(self, provider: str, backend: Backend, menu: ModelMenu | None = None):
        target_menu = menu or self.quick_menu
        if not self._menu_fetch_current(target_menu, provider):
            return
        self._cancel_menu_fetch()
        request = self.requests.bridge.models(backend)
        pending = MenuFetch(request, target_menu, provider)
        self._menu_fetch = pending
        target_menu.set_fetching(provider)

        def receive(ok, result):
            if self._menu_fetch != pending:
                return
            self._menu_fetch = None
            if not isValid(target_menu):
                return
            target_menu.set_fetching("")
            if self._menu_fetch_current(target_menu, provider):
                target_menu.fetched(provider, ok, result)

        self.requests.watch(request, receive)

    def open_model_picker(self):
        if self.active.run and not self.active.run.draft:
            return
        backends = {key: item for key, item in self.backends.items() if key != "offline"}
        menu = ModelMenu(
            self.view.composer.model,
            backends,
            self.selection().target,
            self.active.settings.get("recent_models", {}),
        )
        menu.selected.connect(self.choose_target)
        menu.manage_requested.connect(self.open_models)
        menu.fetch_requested.connect(
            lambda provider, backend, m=menu: self._fetch_menu(provider, backend, m)
        )
        menu.fetch_cancelled.connect(lambda m=menu: self._cancel_menu_fetch(m))
        self.show_menu(menu)

    def open_depth_picker(self):
        target = self.selection().target
        if not target or not supports_depth(self.backends.get(target.provider)):
            return
        menu = DepthMenu(self.view.composer.depth, target.reasoning)
        menu.selected.connect(
            lambda value: self.choose_target(target.model_copy(update={"reasoning": value}))
        )
        self.show_menu(menu)

    def choose_target(self, picked: Target):
        if self.active.run and not self.active.run.draft:
            return
        if picked.model:
            recent = policy.record_recent_model(
                self.active.settings, picked.provider, picked.model
            )
            self.active.remember("recent_models", recent)
        if self.active.run:
            self.stage_choice(target=picked)
        else:
            self.active.settings["controller"] = picked.provider
            self.active.settings["controller_model"] = picked.model
            self.active.remember("controller_reasoning", picked.reasoning)
            self.update_services()
        self.view.composer.focus()

    def retry_with_model(self, node_id: str):
        run = self.active.run
        if not run or not run.job.flow or self.active.current:
            return
        node = next((n for n in run.job.flow.nodes if n.id == node_id), None)
        if not node:
            return
        choices = {key: b for key, b in self.backends.items() if key != "offline"}
        if not choices:
            self.open_models()
            return
        target = self.pick_target(choices, node.target, retry=True)
        if target and self.active.run_id == run.id:
            self.retry_started.emit(
                self.requests.bridge.retry_with(run.id, node_id, target),
                QCoreApplication.translate("ModelActions", "Retrying"),
            )

    def pick_target(self, backends, target, *, retry=False):
        dialog = ModelPicker(backends, target, self.window)
        if retry:
            dialog.setWindowTitle(
                QCoreApplication.translate(
                    "ModelActions",
                    "Retry with another model · The new model receives the node's task and material",
                )
            )
            dialog.apply_button.setText(
                QCoreApplication.translate("ModelActions", "Retry with this model")
            )
        dialog.models_requested.connect(self._picker_models)
        dialog.cancel_requested.connect(self.cancel_model_request)
        self.picker_dialog = dialog
        accepted = dialog.exec() == ModelPicker.DialogCode.Accepted
        self.cancel_model_request()
        self.picker_dialog = None
        dialog.deleteLater()
        if dialog.managing:
            self.open_models()
            return
        if not accepted:
            return
        return dialog.target()

    def _picker_models(self, backend: Backend):
        if self.model_request:
            return
        request = self.requests.bridge.models(backend)
        self.model_request = request
        self.requests.watch(request, self._picker_models_ready)

    def _picker_models_ready(self, ok: bool, payload):
        if self.picker_dialog is not None:
            try:
                if ok:
                    self.picker_dialog.show_models(list(payload))
                else:
                    self.picker_dialog.show_models_error(str(payload))
            except RuntimeError:
                pass
        self.model_request = 0

    def open_models(self):
        dialog = ModelsDialog(self.backends, self.window)
        dialog.probe_requested.connect(self.probe_model)
        dialog.models_requested.connect(self.fetch_models)
        dialog.cancel_requested.connect(self.cancel_model_request)
        self.models_dialog = dialog
        accepted = dialog.exec() == ModelsDialog.DialogCode.Accepted
        self.cancel_model_request()
        self.models_dialog = None
        dialog.deleteLater()
        if not accepted:
            return
        try:
            self.backends = load_backends()
        except (OSError, ValueError) as exc:
            QMessageBox.warning(
                self.window,
                QCoreApplication.translate(
                    "ModelActions", "Could not read the model configuration"
                ),
                str(exc),
            )
            return
        self.requests.watch(self.requests.bridge.reload(self.backends))
        self.update_services()

    def open_settings(self):
        dialog = SettingsDialog(self.active.settings, self.backends, self.window)
        if dialog.exec() != SettingsDialog.DialogCode.Accepted:
            return
        if self.active.settings.get("controller") != dialog.values()["controller"]:
            self.active.settings.pop("controller_model", None)
            self.active.settings.pop("controller_reasoning", None)
        self.active.settings.update(dialog.values())
        QApplication.instance().setProperty(
            "reduceMotion", self.active.settings["reduce_motion"]
        )
        self.view.scenarios.sync_timer()
        try:
            config.save_state(self.active.settings)
        except OSError as exc:
            QMessageBox.warning(
                self.window,
                QCoreApplication.translate("ModelActions", "Could not save settings"),
                str(exc),
            )
            return
        prefs = dialog.prefs()
        try:
            config.save_prefs(prefs)
        except OSError as exc:
            QMessageBox.warning(
                self.window,
                QCoreApplication.translate(
                    "ModelActions", "Could not save appearance settings"
                ),
                str(exc),
            )
            return
        theme.set_scale(prefs["font_scale"], prefs["line_height"])
        i18n.activate(QApplication.instance(), prefs.get("language"))
        self.update_services()

    def fetch_models(self, backend: Backend):
        request = self.requests.bridge.models(backend)
        self.model_request = request
        self.requests.watch(request, self._models_ready)

    def _models_ready(self, ok: bool, payload):
        if self.models_dialog is not None:
            try:
                if ok:
                    self.models_dialog.show_models(list(payload))
                else:
                    self.models_dialog.show_models_error(str(payload))
            except RuntimeError:
                pass
        self.model_request = 0

    def probe_model(self, backend: Backend):
        request = self.requests.bridge.probe(backend)
        self.model_request = request
        self.requests.watch(request, self._probed)

    def _probed(self, ok: bool, payload):
        if self.models_dialog is not None:
            try:
                self.models_dialog.show_probe(
                    QCoreApplication.translate("ModelActions", "Connected: {}").format(
                        str(payload)[:40]
                    )
                    if ok
                    else str(payload)
                )
            except RuntimeError:
                pass
        self.model_request = 0

    def cancel_model_request(self):
        request = self.model_request
        if not request:
            return
        self.requests.cancel(request)
        self.model_request = 0
        for dialog in (self.picker_dialog, self.models_dialog):
            if dialog is not None:
                try:
                    dialog.progress.stop()
                    dialog.status.setText(
                        QCoreApplication.translate("ModelActions", "Cancelled")
                    )
                except (RuntimeError, AttributeError):
                    pass
        if self.models_dialog is not None:
            try:
                self.models_dialog.state.setText(
                    QCoreApplication.translate("ModelActions", "Cancelled")
                )
                self.models_dialog.probe.setEnabled(True)
                self.models_dialog.fetch.setEnabled(
                    self.models_dialog.kind.currentData() in REFRESHABLE
                )
            except RuntimeError:
                pass

    def selection(self):
        return policy.effective_selection(
            self.active.run,
            self.active.draft(),
            str(self.active.project or ""),
            self.default_target(),
        )

    def stage_choice(self, **changes):
        self.active.draft().choice = self.selection().model_copy(update=changes, deep=True)
        self.update_services()
        self.save_requested.emit()

    def choose_files(self, picked):
        self.stage_choice(files=tuple(picked))

    def remove_attachment(self, name):
        self.choose_files([item for item in self.selection().files if item != name])

    def ready_to_send(self):
        if not self.selection().target:
            self.open_model_picker()
            self.window.statusBar().showMessage(
                QCoreApplication.translate(
                    "SessionActions", "Choose a model and send again. Your text is kept"
                ),
                5000,
            )
            return False
        return True
