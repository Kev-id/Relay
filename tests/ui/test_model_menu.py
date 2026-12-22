"""Model picker flyout fetch races and carousel menu_open lifecycle."""


def _enable_two_clis(window, monkeypatch):
    from relay.providers import Backend

    monkeypatch.setattr("relay.ui.settings.quick_picker.unavailable", lambda _: "")
    window.models.backends["agy"] = Backend(label="AGY", kind="agy")
    window.models.backends["oc"] = Backend(label="OpenCode", kind="opencode")


def test_model_menu_fast_cli_switch_shows_only_current_cli_models(window, monkeypatch):
    _enable_two_clis(window, monkeypatch)
    window.models.open_model_picker()
    menu = window.models.quick_menu

    # Start fetch for AGY, then quickly switch to OpenCode before AGY returns.
    menu.scope.setCurrentIndex(menu.scope.findData("agy"))
    menu.refresh.click()
    req_agy = window.bridge.count
    assert not menu.refresh.isEnabled()

    menu.scope.setCurrentIndex(menu.scope.findData("oc"))
    assert ("cancel", req_agy) in window.bridge.calls
    assert menu.refresh.isEnabled()

    # Start fetch for OpenCode; stale AGY reply arrives first (out of order).
    menu.refresh.click()
    req_oc = window.bridge.count
    assert req_oc != req_agy
    assert not menu.refresh.isEnabled()

    window.bridge.finished.emit(req_agy, "models", ["agy-only-model"])
    assert menu.scope.currentData() == "oc"
    assert not menu.refresh.isEnabled()
    assert "agy" not in menu.remote
    assert "oc" not in menu.remote

    # OpenCode reply arrives and populates only OpenCode models.
    window.bridge.finished.emit(req_oc, "models", ["oc-model-1", "oc-model-2"])
    assert menu.refresh.isEnabled()
    assert menu.scope.currentData() == "oc"
    assert menu.remote == {"oc": ["oc-model-1", "oc-model-2"]}
    visible = [menu.choices.item(i).text() for i in range(menu.choices.count())]
    assert any("oc-model-1" in text for text in visible)
    assert not any("agy-only-model" in text for text in visible)
    menu.hide()


def test_model_menu_consecutive_requests_and_failure_retry(window, monkeypatch):
    _enable_two_clis(window, monkeypatch)
    window.models.open_model_picker()
    menu = window.models.quick_menu
    menu.scope.setCurrentIndex(menu.scope.findData("agy"))

    # Two consecutive requests in the same menu: first is cancelled, stale reply ignored.
    menu.refresh.click()
    req_1 = window.bridge.count
    assert not menu.refresh.isEnabled()
    menu._fetch()
    req_2 = window.bridge.count
    assert req_2 != req_1
    assert ("cancel", req_1) in window.bridge.calls
    assert not menu.refresh.isEnabled()

    window.bridge.finished.emit(req_1, "models", ["stale-first"])
    assert not menu.refresh.isEnabled()
    assert "agy" not in menu.remote

    # Second request fails -> button re-enables and error note shows; retry succeeds.
    window.bridge.failed.emit(req_2, "cli timeout")
    assert menu.refresh.isEnabled()
    assert "cli timeout" in menu.note.toolTip()

    menu.refresh.click()
    req_3 = window.bridge.count
    assert not menu.refresh.isEnabled()
    window.bridge.finished.emit(req_3, "models", ["fresh-third"])
    assert menu.refresh.isEnabled()
    assert menu.remote["agy"] == ["fresh-third"]
    menu.hide()


def test_model_menu_interleaved_old_and_new_menus_do_not_swallow_callback(
    window, app, monkeypatch
):
    _enable_two_clis(window, monkeypatch)
    window.models.open_model_picker()
    menu_1 = window.models.quick_menu
    menu_1.scope.setCurrentIndex(menu_1.scope.findData("agy"))
    menu_1.refresh.click()
    req_1 = window.bridge.count
    assert window.session_view.scenarios.menu_open

    # Open a second menu while menu_1 is still open.
    window.models.open_model_picker()
    menu_2 = window.models.quick_menu
    assert menu_2 is not menu_1
    assert ("cancel", req_1) in window.bridge.calls
    assert window.session_view.scenarios.menu_open

    # Start fetch on menu_2, then simulate late dismissed/destruction of menu_1.
    menu_2.scope.setCurrentIndex(menu_2.scope.findData("oc"))
    menu_2.refresh.click()
    req_2 = window.bridge.count
    menu_1.dismissed.emit()
    app.processEvents()
    assert window.models.quick_menu is menu_2
    assert window.session_view.scenarios.menu_open
    assert not menu_2.refresh.isEnabled()
    assert ("cancel", req_2) not in window.bridge.calls

    # Stale reply for menu_1 is ignored; menu_2's own reply still arrives intact.
    window.bridge.finished.emit(req_1, "models", ["stale-menu-1"])
    assert not menu_2.refresh.isEnabled()
    assert menu_2.remote == {}

    window.bridge.finished.emit(req_2, "models", ["live-menu-2"])
    assert menu_2.refresh.isEnabled()
    assert menu_2.remote == {"oc": ["live-menu-2"]}
    menu_2.hide()
    assert not window.session_view.scenarios.menu_open


def test_model_menu_late_failure_after_window_close_is_safe(window, app, monkeypatch):
    _enable_two_clis(window, monkeypatch)
    errors = []
    window.requests.error.connect(errors.append)
    window.models.open_model_picker()
    menu = window.models.quick_menu
    menu.scope.setCurrentIndex(menu.scope.findData("agy"))
    menu.refresh.click()
    req = window.bridge.count

    window.close()
    app.processEvents()
    assert window.models.quick_menu is None
    assert not window.session_view.scenarios.menu_open
    assert ("cancel", req) in window.bridge.calls

    # Late failure and success after window close and widget deletion must not crash or report.
    window.bridge.failed.emit(req, "late failure after close")
    window.bridge.finished.emit(req, "models", ["ghost"])
    assert errors == []


def test_carousel_menu_open_resets_across_all_close_paths(window, app, tmp_path, monkeypatch):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from relay.ui.settings import ModelsDialog

    from .test_conversation import session

    _enable_two_clis(window, monkeypatch)
    carousel = window.session_view.scenarios
    assert not carousel.menu_open

    # 1. Escape key closes ModelMenu and resets menu_open.
    window.models.open_model_picker()
    assert carousel.menu_open
    QTest.keyClick(window.models.quick_menu.search, Qt.Key.Key_Escape)
    assert window.models.quick_menu is None
    assert not carousel.menu_open

    # 2. Selecting a model closes ModelMenu and resets menu_open.
    window.models.open_model_picker()
    assert carousel.menu_open
    menu = window.models.quick_menu
    menu._apply("agy", "gemini-demo")
    assert window.models.quick_menu is None
    assert not carousel.menu_open

    # 3. Clicking "Manage agents" closes ModelMenu and resets menu_open.
    monkeypatch.setattr(ModelsDialog, "exec", lambda self: ModelsDialog.DialogCode.Rejected)
    window.models.open_model_picker()
    assert carousel.menu_open
    window.models.quick_menu.manage.click()
    assert window.models.quick_menu is None
    assert not carousel.menu_open

    # 4. Opening DepthMenu over ModelMenu keeps menu_open True until DepthMenu closes.
    window.models.open_model_picker()
    assert carousel.menu_open
    window.models.open_depth_picker()
    assert carousel.menu_open
    window.models.quick_menu.options["high"].click()
    assert window.models.quick_menu is None
    assert not carousel.menu_open

    # 5. CommandMenu -> /model hands off to ModelMenu without dropping menu_open on cleanup.
    window.open_commands()
    assert carousel.menu_open
    window.models.quick_menu.search.setText("model")
    QTest.keyClick(window.models.quick_menu.search, Qt.Key.Key_Return)
    app.processEvents()
    assert window.models.quick_menu is not None
    assert carousel.menu_open

    # 6. Switching session closes the open flyout and resets menu_open.
    session(window, tmp_path)
    assert window.models.quick_menu is None
    assert not carousel.menu_open

    # 7. Clicking outside or resizing the window closes the flyout and resets menu_open.
    window.activate_session(None)
    window.models.open_model_picker()
    assert carousel.menu_open
    QTest.mouseClick(window.session_view.welcome, Qt.MouseButton.LeftButton)
    assert window.models.quick_menu is None
    assert not carousel.menu_open

    window.models.open_model_picker()
    assert carousel.menu_open
    window.resize(window.width() + 20, window.height())
    app.processEvents()
    assert window.models.quick_menu is None
    assert not carousel.menu_open

    # 8. Carousel auto-advance is paused while menu_open is True and resumes when False.
    monkeypatch.setattr(window, "isActiveWindow", lambda: True)
    monkeypatch.setattr(carousel, "underMouse", lambda: False)
    start_index = carousel.index
    window.models.open_model_picker()
    assert carousel.menu_open
    carousel._auto()
    assert carousel.index == start_index
    window.models.close_menu()
    assert not carousel.menu_open
    carousel._auto()
    assert carousel.index != start_index
