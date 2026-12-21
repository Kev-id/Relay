"""任务栏闪烁提醒。"""

import pytest

from relay.ui.shell.notifier import ALERT_STATUSES, alert


class FakeWindow:
    def __init__(self, active):
        self.active = active

    def isActiveWindow(self):
        return self.active


def test_alert_fires_when_inactive(app, monkeypatch):
    calls = []
    monkeypatch.setattr(
        "relay.ui.shell.notifier.QApplication.alert",
        lambda window, msec: calls.append((window, msec)),
    )
    window = FakeWindow(False)
    assert alert(window, "completed") is True
    assert calls == [(window, 0)]


def test_no_alert_when_window_active(app, monkeypatch):
    calls = []
    monkeypatch.setattr(
        "relay.ui.shell.notifier.QApplication.alert",
        lambda window, msec: calls.append((window, msec)),
    )
    assert alert(FakeWindow(True), "failed") is False
    assert calls == []


def test_no_alert_for_transient_statuses(app, monkeypatch):
    calls = []
    monkeypatch.setattr(
        "relay.ui.shell.notifier.QApplication.alert",
        lambda window, msec: calls.append((window, msec)),
    )
    assert alert(FakeWindow(False), "running") is False
    assert alert(FakeWindow(False), "draft") is False
    assert calls == []


def test_no_alert_without_window(app, monkeypatch):
    calls = []
    monkeypatch.setattr(
        "relay.ui.shell.notifier.QApplication.alert",
        lambda window, msec: calls.append((window, msec)),
    )
    assert alert(None, "waiting") is False
    assert calls == []


@pytest.mark.parametrize("status", ["waiting", "completed", "failed"])
def test_alert_statuses_cover_terminal_states(status):
    assert status in ALERT_STATUSES
