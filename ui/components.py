"""Shared desktop components for the Flip7-inspired LANShare interface."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QLabel, QFrame, QVBoxLayout, QPushButton, QGraphicsDropShadowEffect


def folder_inventory_lines(paths):
    """Summarize the complete prepared manifest, without rescanning sources."""
    counts = {}
    for path in paths:
        root, separator, _ = str(path).replace("\\", "/").partition("/")
        if separator:
            counts[root] = counts.get(root, 0) + 1
    return [f"{name}: {count} {'file' if count == 1 else 'files'}" for name, count in counts.items()]

def label(text, role="body"):
    widget = QLabel(text)
    widget.setProperty("role", role)
    widget.setWordWrap(True)
    return widget

def button(text, action, kind="secondary"):
    widget = QPushButton(text)
    widget.setProperty("kind", kind)
    widget.setMinimumHeight(42)
    widget.setCursor(Qt.PointingHandCursor)
    widget.clicked.connect(action)
    return widget

def card(title=None, subtitle=None):
    widget = QFrame()
    widget.setObjectName("card")
    effect = QGraphicsDropShadowEffect(widget)
    effect.setBlurRadius(20)
    effect.setOffset(0, 4)
    effect.setColor(QColor(43, 168, 162, 26))
    widget.setGraphicsEffect(effect)
    layout = QVBoxLayout(widget)
    layout.setContentsMargins(22, 20, 22, 20)
    layout.setSpacing(12)
    if title:
        layout.addWidget(label(title, "section"))
    if subtitle:
        layout.addWidget(label(subtitle, "muted"))
    return widget, layout

def heading(layout, title, subtitle):
    layout.addWidget(label(title, "title"))
    layout.addWidget(label(subtitle, "muted"))

def size_text(size):
    value = float(size)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1000 or unit == "TB":
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1000


def terminal_status(status):
    value = status.lower()
    return value in {'completed', 'cancelled', 'rejected'} or value.startswith('failed')
