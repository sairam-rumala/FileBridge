"""Single-flight browser-link creation with feedback inside the existing button."""

import threading

from PySide6.QtCore import QEvent, QObject, QRectF, QSize, Qt, QTimer, Signal, Slot
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QMessageBox


class ShareCreationFeedback(QObject):
    finished = Signal(object)

    def __init__(self, panel, button):
        super().__init__(panel)
        self.panel = panel
        self.button = button
        self.busy = False
        self._angle = 0
        self._original_text = button.text()
        self._original_icon = QIcon(button.icon())
        self._original_tooltip = button.toolTip()
        self._original_icon_size = button.iconSize()
        self._spinner = QTimer(self)
        self._spinner.setInterval(40)
        self._spinner.timeout.connect(self._draw_spinner)
        self._reset = QTimer(self)
        self._reset.setSingleShot(True)
        self._reset.timeout.connect(self._restore_button)
        self.finished.connect(self._finished)
        button.installEventFilter(self)

    def start(self, paths):
        if self.busy:
            return False
        self.busy = True
        self._reset.stop()
        self._angle = 0
        self.panel.stop_button.setEnabled(False)
        self.button.setEnabled(False)
        self.button.setText("Creating link…")
        self.button.setToolTip("Preparing your files. Please wait.")
        self._draw_spinner()
        if self.button.isVisible():
            self._spinner.start()
        browser = self.panel.app.browser
        paths = list(paths)

        def work():
            token = None
            try:
                token = browser.create(paths)
                result = {"token": token}
            except Exception as error:
                result = {"error": str(error)}
            try:
                self.finished.emit(result)
            except RuntimeError:
                # The panel may have been destroyed before the job completed.
                if token is not None:
                    browser.stop(token)

        try:
            threading.Thread(target=work, daemon=True).start()
        except Exception as error:
            self._finished({"error": str(error)})
        return True

    def _draw_spinner(self):
        canvas = QPixmap(40, 40)
        canvas.fill(Qt.transparent)
        painter = QPainter(canvas)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor("#185753"), 4, Qt.SolidLine, Qt.RoundCap))
        painter.drawArc(QRectF(6, 6, 28, 28), self._angle * 16, 250 * 16)
        painter.end()
        canvas.setDevicePixelRatio(2)
        self.button.setIcon(QIcon(canvas))
        self.button.setIconSize(QSize(20, 20))
        self._angle = (self._angle - 16) % 360

    def _draw_check(self):
        canvas = QPixmap(40, 40)
        canvas.fill(Qt.transparent)
        painter = QPainter(canvas)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor("#185753"), 4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.drawLine(8, 21, 16, 29)
        painter.drawLine(16, 29, 32, 11)
        painter.end()
        canvas.setDevicePixelRatio(2)
        self.button.setIcon(QIcon(canvas))

    @Slot(object)
    def _finished(self, result):
        self._spinner.stop()
        self.busy = False
        self.button.setEnabled(True)
        self.panel.stop_button.setEnabled(bool(self.panel.token))
        if "error" in result:
            self._show_error(result["error"])
            return
        try:
            # Runs on the GUI thread and uses the existing URL/QR update method.
            self.panel.show_share(result["token"])
        except Exception as error:
            self._show_error(f"The link was created, but could not be displayed: {error}")
            return
        self._draw_check()
        self.button.setText("New link created")
        self.button.setToolTip("The new link and QR code are ready to use.")
        self._reset.start(2500)

    def _show_error(self, message):
        self._restore_button()
        QMessageBox.warning(self.panel, "Could not create share link", message)

    def _restore_button(self):
        if self.busy:
            return
        self.button.setText(self._original_text)
        self.button.setIcon(self._original_icon)
        self.button.setIconSize(self._original_icon_size)
        self.button.setToolTip(self._original_tooltip)

    def eventFilter(self, watched, event):
        if watched is self.button:
            if event.type() == QEvent.Hide:
                self._spinner.stop()
            elif event.type() == QEvent.Show and self.busy:
                self._spinner.start()
        return super().eventFilter(watched, event)
