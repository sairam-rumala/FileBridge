"""Compact history with separate local date/time, smooth scrolling and clearing."""

from datetime import datetime
import threading
import time

from PySide6.QtCore import Qt, QEvent, QEasingCurve, QVariantAnimation, QAbstractAnimation, QTimer, Signal, Slot
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QTableWidget, QTableWidgetItem,
    QHeaderView, QAbstractItemView, QMessageBox,
)

from ui.components import button, label, size_text


def display_datetime(value):
    """Display recorded UTC timestamps in the viewer's local timezone."""
    raw = str(value or "").strip()
    if not raw:
        return "—", "—"
    try:
        stamp = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if stamp.tzinfo is not None:
            stamp = stamp.astimezone()
        return stamp.strftime("%d %b %Y"), stamp.strftime("%H:%M:%S")
    except ValueError:
        # Preserve legacy values without crashing the history screen.
        parts = raw.replace("T", " ").split(maxsplit=1)
        return parts[0], parts[1] if len(parts) > 1 else "—"


class SmoothHistoryTable(QTableWidget):
    def __init__(self, parent=None):
        super().__init__(0, 7, parent)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self._animations = {}
        for bar in (self.horizontalScrollBar(), self.verticalScrollBar()):
            animation = QVariantAnimation(self)
            animation.setDuration(160)
            animation.setEasingCurve(QEasingCurve.OutCubic)
            animation.valueChanged.connect(lambda value, target=bar: target.setValue(round(value)))
            bar.sliderPressed.connect(animation.stop)
            bar.actionTriggered.connect(lambda action, motion=animation: motion.stop())
            bar.installEventFilter(self)
            self._animations[bar] = animation

    def stop_scrolling(self):
        for animation in self._animations.values():
            animation.stop()

    def _wheel(self, event, force_horizontal=False):
        pixels = event.pixelDelta()
        angles = event.angleDelta()
        horizontal = (
            force_horizontal
            or bool(event.modifiers() & Qt.ShiftModifier)
            or abs(pixels.x()) > abs(pixels.y())
            or abs(angles.x()) > abs(angles.y())
        )
        bar = self.horizontalScrollBar() if horizontal else self.verticalScrollBar()
        animation = self._animations[bar]
        if not pixels.isNull():
            # Trackpads already supply smooth pixel steps; do not add a second animation.
            delta = (pixels.x() or pixels.y()) if horizontal else pixels.y()
            animation.stop()
            bar.setValue(bar.value() - delta)
        else:
            delta = (angles.x() or angles.y()) if horizontal else angles.y()
            if not delta:
                event.ignore()
                return
            start = bar.value()
            previous_target = (
                animation.endValue()
                if animation.state() == QAbstractAnimation.Running
                else start
            )
            target = max(bar.minimum(), min(bar.maximum(), previous_target - delta * 0.8))
            animation.stop()
            animation.setStartValue(float(start))
            animation.setEndValue(float(target))
            animation.start()
        event.accept()

    def wheelEvent(self, event):
        self._wheel(event)

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Wheel and watched in self._animations:
            self._wheel(event, watched is self.horizontalScrollBar())
            return True
        return super().eventFilter(watched, event)


class HistoryView(QWidget):
    loaded = Signal(object, object, object, int)
    cleared = Signal(object, object, int)

    def __init__(self):
        super().__init__()
        self._previous = None
        self._history = None
        self.record_count = 0
        self._loading = False
        self._clearing = False
        self._generation = 0
        self._render_requested = False
        self._cached_rows = None
        self._render_rows = None
        self._render_index = 0
        self._render_timer = QTimer(self)
        self._render_timer.setInterval(0)
        self._render_timer.timeout.connect(self._render_batch)
        self.loaded.connect(self._loaded)
        self.cleared.connect(self._cleared)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        toolbar = QHBoxLayout()
        self.summary = label("No transfer history yet.", "muted")
        toolbar.addWidget(self.summary, 1)
        self.clear_button = button("Clear history", self.clear_history)
        self.clear_button.setEnabled(False)
        toolbar.addWidget(self.clear_button)
        layout.addLayout(toolbar)

        self.table = SmoothHistoryTable(self)
        self.table.setHorizontalHeaderLabels(
            ["Files", "Device", "Direction", "Size", "Status", "Date", "Time"]
        )
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.Interactive)
        header.setMinimumSectionSize(70)
        header.setStretchLastSection(False)
        for index, width in enumerate((290, 160, 105, 100, 130, 120, 100)):
            self.table.setColumnWidth(index, width)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(48)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.setWordWrap(False)
        self.table.setTextElideMode(Qt.ElideRight)
        self.table.setShowGrid(False)
        self.table.setStyleSheet("""
            QTableWidget {
                background: #FFFFFF;
                alternate-background-color: #F2FAF8;
                color: #185753;
                border: 2px solid #438F89;
                border-radius: 12px;
                padding: 4px;
                selection-background-color: #DDF1ED;
                selection-color: #124C48;
            }
            QTableWidget:focus { border: 2px solid #1E8C86; }
            QTableWidget::item { padding: 8px; border-bottom: 1px solid #D8EAE6; }
            QHeaderView::section {
                background: #E8F6F5;
                color: #185753;
                font-weight: 700;
                padding: 10px;
                border: none;
                border-bottom: 1px solid #438F89;
            }
            QScrollBar:horizontal {
                height: 12px;
                background: #E8F6F5;
                border-radius: 6px;
            }
            QScrollBar::handle:horizontal {
                background: #79B9B1;
                border-radius: 6px;
                min-width: 36px;
            }
            QScrollBar::handle:horizontal:hover { background: #438F89; }
            QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0px; }
            QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal { background: transparent; }
        """)
        layout.addWidget(self.table, 1)

    def refresh(self, history, render=True):
        """Read off-thread; coalesce requests while a read is in progress."""
        self._history = history
        self._render_requested = render
        if self._clearing:
            return
        if render and self._cached_rows is not None:
            self._start_render(self._cached_rows)
        if self._loading:
            return
        self._loading = True
        generation = self._generation
        cached = self._cached_rows
        if render and self._cached_rows is None:
            self.summary.setText('Loading transfer history…')

        def read():
            try:
                rows, error = history.read(), None
                if rows == cached:
                    rows = cached  # Compare potentially large inventories off-thread.
            except Exception as failure:
                rows, error = None, str(failure)
            try:
                self.loaded.emit(history, rows, error, generation)
            except RuntimeError:
                pass  # Window was destroyed while the disk read finished.
        threading.Thread(target=read, daemon=True).start()

    @Slot(object, object, object, int)
    def _loaded(self, history, rows, error, generation):
        self._loading = False
        if self._clearing:
            return
        if generation != self._generation or history is not self._history:
            self.refresh(self._history, self._render_requested)
            return
        if error is not None:
            self.summary.setText('Could not load history. Retrying…')
            self.summary.setToolTip(error)
            return
        self.summary.setToolTip('')
        self._cached_rows = rows
        self.record_count = len(rows)
        if self._render_requested:
            self._start_render(rows)

    def _start_render(self, rows):
        if rows is self._render_rows:
            return
        if self._render_rows is None and rows is self._previous:
            self.summary.setText(f"{len(rows)} transfer record(s) · newest first" if rows else "No transfer history yet.")
            return
        self._render_timer.stop()
        table = self.table
        self._scroll_position = (table.horizontalScrollBar().value(), table.verticalScrollBar().value())
        selected = table.currentItem()
        self._selected_id = table.item(selected.row(), 0).data(Qt.UserRole) if selected else None
        table.stop_scrolling()
        self._render_rows, self._render_index = rows, 0
        table.clearContents()
        table.setRowCount(len(rows))
        self.clear_button.setEnabled(False)
        self.summary.setText('Loading transfer history…')
        self._render_timer.start()

    def _render_batch(self):
        table, rows = self.table, self._render_rows
        deadline = time.perf_counter() + .006
        limit = min(self._render_index + 40, len(rows))
        table.setUpdatesEnabled(False)
        try:
            while self._render_index < limit:
                index = self._render_index
                row = rows[len(rows) - 1 - index]
                date, clock = display_datetime(row.get("date"))
                values = [
                    ", ".join(str(name) for name in row.get("files", [])),
                    row.get("peer", ""), row.get("direction", "").title(),
                    size_text(row.get("content_total", row.get("total", 0))), row.get("status", ""), date, clock,
                ]
                for column, value in enumerate(values):
                    item = QTableWidgetItem(str(value))
                    item.setToolTip(str(row.get("date", "")) if column in (5, 6) else str(value))
                    item.setData(Qt.UserRole, row.get("id"))
                    table.setItem(index, column, item)
                if self._selected_id is not None and row.get("id") == self._selected_id:
                    table.setCurrentCell(index, 0)
                self._render_index += 1
                if time.perf_counter() >= deadline:
                    break
        finally:
            table.setUpdatesEnabled(True)
        if self._render_index < len(rows):
            return
        self._render_timer.stop()
        table.horizontalScrollBar().setValue(self._scroll_position[0])
        table.verticalScrollBar().setValue(self._scroll_position[1])
        self._previous = rows
        self._render_rows = None
        self.summary.setText(f"{len(rows)} transfer record(s) · newest first" if rows else "No transfer history yet.")
        self.clear_button.setEnabled(bool(rows))

    def hideEvent(self, event):
        self._render_requested = False
        self._render_timer.stop()
        super().hideEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        self._render_requested = True
        if self._cached_rows is not None:
            self._start_render(self._cached_rows)
        if self._render_rows is not None:
            self._render_timer.start()

    def clear_history(self):
        if self._history is None or self._clearing:
            return
        answer = QMessageBox.question(
            self, "Clear history",
            "Clear all transfer history records?\n\nYour sent and downloaded files will stay on your computer.",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return
        self._clearing = True
        self._generation += 1
        generation, history = self._generation, self._history
        self._render_timer.stop()
        self.clear_button.setEnabled(False)
        self.clear_button.setText('Clearing…')
        self.summary.setText('Clearing transfer history…')
        def work():
            try:
                history.update(lambda rows: [])
                error = None
            except Exception as failure:
                error = str(failure)
            try:
                self.cleared.emit(history, error, generation)
            except RuntimeError:
                pass
        threading.Thread(target=work, daemon=True).start()

    @Slot(object, object, int)
    def _cleared(self, history, error, generation):
        if generation != self._generation:
            return
        self._clearing = False
        self.clear_button.setText('Clear history')
        if error is not None:
            self.summary.setText('Could not clear history. Try again.')
            self.clear_button.setEnabled(bool(self._cached_rows))
            QMessageBox.warning(self, 'Could not clear history', error)
            return
        self._cached_rows = None
        self.refresh(history, self.isVisible() or self._render_requested)
