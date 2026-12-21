"""后台运行状态变化时的任务栏闪烁提醒。"""

from PySide6.QtWidgets import QApplication

ALERT_STATUSES = {"waiting", "completed", "failed"}


def alert(window, status: str) -> bool:
    """运行进入等待授权、完成或失败且窗口未激活时闪烁任务栏。"""
    if status not in ALERT_STATUSES:
        return False
    if window is None or window.isActiveWindow():
        return False
    QApplication.alert(window, 0)
    return True
