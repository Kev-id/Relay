"""模型与服务动作：可用服务、默认总控、模型选择、设置与服务对话框。"""

from PySide6.QtWidgets import QApplication, QMessageBox

from ... import config
from ...model_catalog import REFRESHABLE
from ...providers import Backend, Target, load_backends, unavailable
from .. import theme
from ..settings import ModelPicker, ModelsDialog, SettingsDialog
from ..settings.quick_picker import DEPTH_LABELS, DepthMenu, ModelMenu, supports_depth

REASONING_LABELS = {"": "默认", "low": "低", "medium": "中", "high": "高"}


class ModelActions:
    def usable_backends(self) -> dict[str, Backend]:
        return {
            key: item
            for key, item in self.backends.items()
            if key != "offline" and not unavailable(item)
        }

    def update_services(self):
        choice = self.selection()
        target = choice.target
        label = self.target_label(target)
        backend = self.backends.get(target.provider) if target else None
        depth = target.reasoning if target else ""
        name = (
            self.target_label(target.model_copy(update={"reasoning": ""})) if target else label
        )
        self.composer.set_model(name, target.model if target else "")
        self.composer.model.setToolTip(
            label if not self.run or self.run.draft else "运行流程的模型已固定 · " + label
        )
        self.composer.set_depth(DEPTH_LABELS.get(depth, "默认"), supports_depth(backend))
        self.composer.set_files(choice.files)
        if self.thread.plan_card:
            self.thread.plan_card.preview.configure(choice, self.backends)

    def controller_key(self) -> str:
        key = str(self.state.get("controller", ""))
        backend = self.backends.get(key)
        if key:
            # 已保存的服务失效时让用户重选，不能把内容静默改发给其他服务。
            return key if backend and not unavailable(backend) else ""
        for name, item in self.backends.items():
            if name != "offline" and not unavailable(item):
                return name
        return ""

    def default_target(self) -> Target | None:
        key = self.controller_key()
        if not key:
            return None
        if key != self.state.get("controller"):
            return Target(provider=key)
        try:
            return Target(
                provider=key,
                model=str(self.state.get("controller_model", "")),
                reasoning=str(self.state.get("controller_reasoning", "")),
            )
        except ValueError:
            return None

    def target_label(self, target: Target | None) -> str:
        if target is None:
            return "选择模型"
        backend = self.backends.get(target.provider)
        parts = [backend.label if backend else target.provider]
        if target.model:
            parts.append(target.model)
        if target.reasoning:
            parts.append(REASONING_LABELS.get(target.reasoning, ""))
        return " · ".join(part for part in parts if part)

    def _show_menu(self, menu):
        if self.quick_menu:
            self.quick_menu.hide()
        self.quick_menu = menu
        menu.dismissed.connect(self._close_menu)
        menu.open()

    def _close_menu(self):
        self.quick_menu = None
        if self.menu_request:
            self.requests.pop(self.menu_request, None)
            self.cancelled.add(self.menu_request)
            self.bridge.cancel(self.menu_request)
            self.menu_request = 0

    def _fetch_menu(self, backend):
        menu = self.quick_menu

        def receive(ok, result):
            if menu is self.quick_menu:
                self.menu_request = 0
                menu.fetched(ok, result)

        self.menu_request = self.bridge.models(backend)
        self.requests[self.menu_request] = receive

    def open_model_picker(self):
        if self.run and not self.run.draft:
            return
        backends = {key: item for key, item in self.backends.items() if key != "offline"}
        menu = ModelMenu(
            self.composer.model,
            backends,
            self.selection().target,
            self.state.get("recent_models", {}),
        )
        menu.selected.connect(self.choose_target)
        menu.manage_requested.connect(self.open_models)
        menu.fetch_requested.connect(self._fetch_menu)
        self._show_menu(menu)

    def open_depth_picker(self):
        target = self.selection().target
        if not target or not supports_depth(self.backends.get(target.provider)):
            return
        menu = DepthMenu(self.composer.depth, target.reasoning)
        menu.selected.connect(
            lambda value: self.choose_target(target.model_copy(update={"reasoning": value}))
        )
        self._show_menu(menu)

    def choose_target(self, picked: Target):
        if self.run and not self.run.draft:
            return
        if picked.model:
            recent = self.state.setdefault("recent_models", {})
            recent[picked.provider] = list(
                dict.fromkeys([picked.model, *recent.get(picked.provider, [])])
            )[:6]
            self._remember("recent_models", recent)
        if self.run:
            self.stage_choice(target=picked)
        else:
            self.state["controller"] = picked.provider
            self.state["controller_model"] = picked.model
            self._remember("controller_reasoning", picked.reasoning)
            self.update_services()
        self.composer.focus()

    def retry_with_model(self, node_id: str):
        run = self.run
        if not run or not run.job.flow or self.current:
            return
        node = next((n for n in run.job.flow.nodes if n.id == node_id), None)
        if not node:
            return
        choices = {key: b for key, b in self.backends.items() if key != "offline"}
        if not choices:
            self.open_models()
            return
        target = self._pick_target(choices, node.target, retry=True)
        if target and self.run_id == run.id:
            self.track(self.bridge.retry_with(run.id, node_id, target), "重试中")

    def _pick_target(self, backends, target, *, retry=False):
        dialog = ModelPicker(backends, target, self)
        if retry:
            dialog.setWindowTitle("换模型重试 · 新模型会收到该节点的任务和材料")
            dialog.apply_button.setText("用此模型重试")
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
        request = self.bridge.models(backend)
        self.model_request = request
        self.requests[request] = self._picker_models_ready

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
        dialog = ModelsDialog(self.backends, self)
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
            QMessageBox.warning(self, "读取模型配置失败", str(exc))
            return
        self.bridge.reload(self.backends)
        self.update_services()

    def open_settings(self):
        dialog = SettingsDialog(self.state, self.backends, self)
        if dialog.exec() != SettingsDialog.DialogCode.Accepted:
            return
        if self.state.get("controller") != dialog.values()["controller"]:
            self.state.pop("controller_model", None)
            self.state.pop("controller_reasoning", None)
        self.state.update(dialog.values())
        QApplication.instance().setProperty("reduceMotion", self.state["reduce_motion"])
        self.session_view.scenarios.sync_timer()
        try:
            config.save_state(self.state)
        except OSError as exc:
            QMessageBox.warning(self, "保存设置失败", str(exc))
            return
        prefs = dialog.prefs()
        try:
            config.save_prefs(prefs)
        except OSError as exc:
            QMessageBox.warning(self, "保存外观设置失败", str(exc))
            return
        theme.set_scale(prefs["font_scale"], prefs["line_height"])
        self.update_services()

    def fetch_models(self, backend: Backend):
        request = self.bridge.models(backend)
        self.model_request = request
        self.requests[request] = self._models_ready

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
        request = self.bridge.probe(backend)
        self.model_request = request
        self.requests[request] = self._probed

    def _probed(self, ok: bool, payload):
        if self.models_dialog is not None:
            try:
                self.models_dialog.show_probe(
                    ("连接正常：" + str(payload)[:40]) if ok else str(payload)
                )
            except RuntimeError:
                pass
        self.model_request = 0

    def cancel_model_request(self):
        request = self.model_request
        if not request:
            return
        self.cancelled.add(request)
        self.requests.pop(request, None)
        self.bridge.cancel(request)
        self.model_request = 0
        for dialog in (self.picker_dialog, self.models_dialog):
            if dialog is not None:
                try:
                    dialog.progress.stop()
                    dialog.status.setText("已取消")
                except (RuntimeError, AttributeError):
                    pass
        if self.models_dialog is not None:
            try:
                self.models_dialog.state.setText("已取消")
                self.models_dialog.probe.setEnabled(True)
                self.models_dialog.fetch.setEnabled(
                    self.models_dialog.kind.currentData() in REFRESHABLE
                )
            except RuntimeError:
                pass
