"""Qt signals are the only worker-to-widget bridge."""

from PySide6.QtCore import QObject, Signal


class Events(QObject):
    transfer = Signal(object)
    request = Signal(object)
    result = Signal(object)
