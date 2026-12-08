"""Opt-in phone connection and bounded background file preparation."""
import threading
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import QApplication, QDialog, QLineEdit, QProgressBar, QVBoxLayout
from ui.animated_qr import AnimatedQR
from ui.components import button, label


class PhoneConnectionDialog(QDialog):
    def __init__(self, parent, browser, adapter):
        super().__init__(parent)
        self.browser = browser
        self.ticket = browser.nearby.invite(adapter["ip"], adapter["network"])
        self.setWindowTitle("Connect phone or tablet")
        self.setMinimumWidth(360)
        layout = QVBoxLayout(self)
        layout.addWidget(label("Connect phone or tablet", "section"))
        layout.addWidget(label("Join the same Wi-Fi or hotspot, then scan this code. Your phone opens the download page automatically.", "muted"))
        url = f"http://{adapter['ip']}:{browser.port}/nearby/{self.ticket}"
        self.qr = AnimatedQR()
        self.qr.setMinimumSize(290, 290)
        self.qr.set_url(url)
        self.qr.reveal()
        layout.addWidget(self.qr)
        field = QLineEdit(url)
        field.setReadOnly(True)
        field.setAccessibleName("Phone connection link")
        layout.addWidget(field)
        layout.addWidget(button("Copy connection link", lambda: QApplication.clipboard().setText(url)))
        self.status = label("Waiting for the device… Code expires in 15 minutes.", "muted")
        layout.addWidget(self.status)
        layout.addWidget(button("Close", self.accept))
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._refresh)
        self.timer.start(1000)
        self.finished.connect(self._finish)

    def _refresh(self):
        with self.browser.nearby.lock:
            invitation = self.browser.nearby.invitations.get(self.ticket)
            if invitation and invitation["client"]:
                self.status.setText("Device connected. Close this window, select it in Available devices and send files.")

    def _finish(self, *_):
        self.timer.stop()
        self.browser.nearby.revoke_invite(self.ticket)


class PhoneSendDialog(QDialog):
    completed = Signal(object)

    def __init__(self, parent, browser, peer, paths, folder_name=None):
        super().__init__(parent)
        self.setWindowTitle("Send to " + peer["name"])
        self.setMinimumWidth(350)
        self.setWindowFlag(Qt.WindowCloseButtonHint, False)
        self._busy = True
        self.browser = browser
        self.token = None
        layout = QVBoxLayout(self)
        layout.addWidget(label("Send to " + peer["name"], "section"))
        self.status = label("Preparing files… Keep the phone's connection page open.", "muted")
        layout.addWidget(self.status)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setAccessibleName("Preparing files for the phone")
        layout.addWidget(self.progress)
        self.close_button = button("Close", self.accept)
        self.close_button.setEnabled(False)
        layout.addWidget(self.close_button)
        self.completed.connect(self._complete)
        def work():
            try:
                result = {"token": browser.nearby.deliver(peer["browser_id"], peer["source_ip"], list(paths), **({"folder_name": folder_name} if folder_name else {}))}
            except Exception as error:
                result = {"error": str(error)}
            self.completed.emit(result)
        threading.Thread(target=work, daemon=True).start()

    def _complete(self, result):
        self._busy = False
        self.progress.hide()
        self.close_button.setEnabled(True)
        self.token = result.get("token")
        self.status.setText(result.get("error") or "Files are ready on the phone. Tap Download files there. This offer expires in 15 minutes.")
        if self.token:
            stop = button("Stop this offer", self._stop)
            self.layout().insertWidget(self.layout().count() - 1, stop)

    def _stop(self):
        self.browser.stop(self.token)
        self.status.setText("File offer stopped.")
        self.sender().setEnabled(False)

    def reject(self):
        if not self._busy:
            super().reject()

    def closeEvent(self, event):
        if self._busy:
            event.ignore()
        else:
            super().closeEvent(event)
