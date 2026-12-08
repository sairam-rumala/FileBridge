"""Incoming request cards with a shared, non-blocking approval popup."""

from pathlib import PurePosixPath

from PySide6.QtCore import QTimer, Qt, Signal
from PySide6.QtWidgets import QApplication, QHBoxLayout, QMessageBox, QVBoxLayout, QWidget

from ui.components import button, card, label, size_text, folder_inventory_lines


class IncomingRequestCard(QWidget):
    resolved = Signal(object)

    def __init__(self, request, parent=None):
        super().__init__(parent)
        self.request = request
        self.finished = False
        self.popup = None
        request["answer"] = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        panel, body = card()
        outer.addWidget(panel)

        if request["kind"] == "pair":
            title = f"Connect to {request['name']}?"
            summary = (
                "First connection to this device. Compare the security "
                "fingerprint below with Settings on the other computer "
                "before trusting it."
            )
            details = (
                f"Device ID: {request['ident']}\n\n"
                "Security fingerprint (SHA-256):\n"
                f"{request['fingerprint']}"
            )
            accept_text = "Trust device"
            decline_text = "Cancel"
        else:
            items = request["items"]
            title = f"Receive files from {request['peer']['name']}?"
            names = [PurePosixPath(item["path"]).name for item in items[:3]]
            if len(items) > 3:
                names.append(f"and {len(items) - 3} more")
            total = sum(item["size"] for item in items)
            summary = f"{len(items)} file(s) · {size_text(total)}\n\n" + "\n".join(names)
            folders = folder_inventory_lines(item["path"] for item in items)
            if folders:
                preview = folders[:3] + ([f"and {len(folders) - 3} more folders (see details)"] if len(folders) > 3 else [])
                summary = f"{len(items)} file(s) · {size_text(total)}\n\n" + "\n".join(preview)
            details = "\n".join(
                f"{item['path']} — {size_text(item['size'])}"
                for item in items
            )
            if folders:
                details = "\n".join(folders) + "\n\n" + details
            destination_name = request.get("folder_name")
            if destination_name:
                summary = f"Receive into: {destination_name}\n\n" + summary
                details = f"Received folder: {destination_name}\nAn existing name gets a numbered suffix.\n\n" + details
            accept_text = "Accept"
            decline_text = "Decline"

        for text, role in ((title, "section"), (summary, "muted")):
            text_label = label(text, role)
            text_label.setTextFormat(Qt.PlainText)
            body.addWidget(text_label)

        if request["kind"] == "pair":
            security = label(details, "muted")
            security.setTextFormat(Qt.PlainText)
            security.setTextInteractionFlags(Qt.TextSelectableByMouse)
            body.addWidget(security)

        actions = QHBoxLayout()
        self.accept_button = button(accept_text, lambda: self.finish(True), "primary")
        self.decline_button = button(decline_text, lambda: self.finish(False))
        actions.addWidget(self.accept_button)
        actions.addWidget(self.decline_button)
        body.addLayout(actions)

        box = QMessageBox(self.window())
        box.setWindowTitle("Connect to device" if request["kind"] == "pair" else "Incoming files")
        box.setIcon(QMessageBox.Question)
        box.setTextFormat(Qt.PlainText)
        box.setText(title)
        box.setInformativeText(summary)
        box.setDetailedText(details)
        accept = box.addButton(accept_text, QMessageBox.AcceptRole)
        decline = box.addButton(decline_text, QMessageBox.RejectRole)
        box.setDefaultButton(decline)
        box.setEscapeButton(decline)
        box.setWindowModality(Qt.NonModal)
        box.buttonClicked.connect(lambda clicked: self.finish(clicked is accept))
        self.popup = box

        self.timer = QTimer(self)
        self.timer.setInterval(250)
        self.timer.timeout.connect(self.check_expired)
        if request.get("expired") or request["done"].is_set():
            self.finish(False)
        else:
            self.timer.start()

    def show_notification(self):
        if self.finished:
            return
        self.popup.show()
        self.popup.raise_()
        QApplication.alert(self.window(), 5000)

    def check_expired(self):
        if self.request.get("expired") or self.request["done"].is_set():
            self.finish(False)

    def finish(self, accepted):
        if self.finished:
            return
        self.finished = True
        already_done = self.request["done"].is_set()
        if not already_done:
            self.request["answer"] = bool(accepted and not self.request.get("expired"))
            self.request["done"].set()
        self.timer.stop()
        self.accept_button.setEnabled(False)
        self.decline_button.setEnabled(False)
        if self.popup is not None:
            self.popup.close()
            self.popup.deleteLater()
            self.popup = None
        self.resolved.emit(self)
