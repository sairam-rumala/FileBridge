"""Optional system tray notifications with a functional dialog fallback."""

from PySide6.QtWidgets import QSystemTrayIcon


def notify(tray, title, message):
    if tray and QSystemTrayIcon.supportsMessages():
        tray.showMessage(title, message)
