"""Preferences and verification identity in separate visual groups."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget, QVBoxLayout, QFormLayout, QLineEdit, QFileDialog, QMessageBox
from platform_windows.firewall import GUIDANCE
from ui.components import label, card, button

class SettingsPanel(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        values = app.settings.read()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        panel, body = card("Your device", "Choose how this computer appears to others.")
        form = QFormLayout()
        self.name = QLineEdit(values['name'])
        self.download = QLineEdit(values['download'])
        form.addRow("Device name", self.name)
        form.addRow("Save received files to", self.download)
        body.addLayout(form)
        body.addWidget(button("Choose download folder", self.choose))
        body.addWidget(button("Save preferences", self.save, "primary"))
        layout.addWidget(panel)
        panel, body = card("Device identity", "Compare the certificate fingerprint when pairing computers.")
        identity = label(values['device_id'] + "\n\nSHA-256 fingerprint\n" + app.identity.fingerprint, "muted")
        identity.setTextInteractionFlags(Qt.TextSelectableByMouse)
        body.addWidget(identity)
        layout.addWidget(panel)
        panel, body = card("Network help")
        body.addWidget(label(GUIDANCE, "muted"))
        layout.addWidget(panel)
        layout.addStretch()

    def choose(self):
        value = QFileDialog.getExistingDirectory(self, "Download location")
        if value:
            self.download.setText(value)

    def save(self):
        name = self.name.text().strip()
        destination = self.download.text().strip()
        if not name or len(name) > 100 or not destination:
            QMessageBox.warning(self, "Settings", "Enter a name (up to 100 characters) and destination")
            return
        self.app.settings.update(lambda x: x.update(name=name, download=destination))
        QMessageBox.information(self, "Saved", "Preferences saved. Your device name updates automatically.")
