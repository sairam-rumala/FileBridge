"""Browser sharing with network selection and on-demand access repair."""

import sys
import logging
import threading
import time

from PySide6.QtCore import QEvent, QRectF, QSize, Qt, QTimer, Signal, Slot
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QHBoxLayout,
    QLineEdit,
    QMessageBox,
    QSizePolicy,
    QWidget,
)

from platform_windows.network_access import (
    inspect_network,
    repair_firewall,
    unverified_access,
)
from ui.animated_qr import AnimatedQR
from ui.components import button, card, label
from ui.file_picker import FilePicker
from ui.smooth_network_combo import SmoothNetworkCombo
from core.discovery import lan_interfaces

SHAREABLE_ACCESS_STATES = {"ready", "unverified"}


def available_networks():
    """List connected adapters and their usable IPv4 addresses."""
    rows = [(row["name"], row["ip"]) for row in lan_interfaces()
            if not row.get("virtual") or row.get("hotspot")]

    return sorted(
        rows,
        key=lambda row: (row[0].lower(), row[1]),
    )


class SharePanel(QWidget):
    network_result = Signal(object)
    create_result = Signal(object)
    access_result = Signal(object)
    retry_result = Signal(object)

    def __init__(self, app, networks=None):
        super().__init__()

        self.app = app
        self._networks = networks or (lambda: available_networks())
        self.token = None
        self._shared_selection = None
        self._network_fix_active = False
        self._create_busy = False
        self._create_angle = 0
        self._access = {"state": "unknown", "message": "Select the network shared with the receiver."}
        self._access_address = None
        self._confirmed_access = {}
        self._access_checking = False
        self._access_at = 0
        self._pending_create = None
        self._retry_active = False
        self._adapter_name = None
        self._network_signature = None
        self._link_notice = ""
        self._was_running = False
        self.access_result.connect(self._access_finished)
        self.retry_result.connect(self._retry_finished)

        self.create_result.connect(self._create_finished)
        self._create_spinner_timer = QTimer(self)
        self._create_spinner_timer.setInterval(40)
        self._create_spinner_timer.timeout.connect(self._animate_create_icon)
        self._create_feedback_timer = QTimer(self)
        self._create_feedback_timer.setSingleShot(True)
        self._create_feedback_timer.timeout.connect(self._reset_create_feedback)

        self.network_result.connect(
            self._network_finished
        )

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        # Left panel: network selection and files.
        left_panel, left_body = card(
            "1.Share file by browser"
        )

        self.picker = FilePicker()

        # Replace the large drop heading with network controls.
        self.picker.hint.hide()

        network_row = QHBoxLayout()
        network_row.setSpacing(10)

        network_row.addWidget(
            label("Share with", "muted")
        )

        self.network = SmoothNetworkCombo()
        self.network.setPlaceholderText(
            "Ethernet or Wi-Fi"
        )
        self.network.setMinimumWidth(0)
        self.network.setSizePolicy(
            QSizePolicy.Expanding,
            QSizePolicy.Fixed,
        )
        self.network.setSizeAdjustPolicy(
            QComboBox.AdjustToMinimumContentsLengthWithIcon
        )
        self.network.setMinimumContentsLength(15)

        network_row.addWidget(self.network, 1)
        network_row.addWidget(
            button("Refresh", self.refresh_networks)
        )

        self.picker.layout().insertLayout(
            0,
            network_row,
        )

        left_body.addWidget(self.picker)

        self.create_button = button(
            "Create share link",
            self.create,
            "primary",
        )
        self._create_idle_text = self.create_button.text()
        self._create_idle_icon = QIcon(self.create_button.icon())
        self._create_idle_icon_size = self.create_button.iconSize()
        self._create_idle_tooltip = self.create_button.toolTip()
        self.create_button.installEventFilter(self)
        left_body.addWidget(self.create_button)

        self.fix_network_button = button(
            "Fix network access",
            self.fix_network_access,
        )
        self.fix_network_button.setToolTip(
            "Check the browser server and LANShare firewall rule. "
            "Windows may request administrator approval."
        )
        self.retry_button = button("Retry browser sharing", self.retry_browser)
        recovery_actions = QHBoxLayout()
        recovery_actions.addWidget(self.fix_network_button, 1)
        recovery_actions.addWidget(self.retry_button, 1)
        left_body.addLayout(recovery_actions)
        self.service_status = label("Starting browser sharing…", "muted")
        self.service_status.setWordWrap(True)
        self.service_status.setTextFormat(Qt.PlainText)
        self.service_status.setMinimumWidth(0)
        self.service_status.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.service_status.setMinimumHeight(72)
        self.service_status.setAccessibleName("Browser sharing status")
        left_body.addWidget(self.service_status)

        layout.addWidget(left_panel, 3)

        # Right panel: animated tree, QR and sharing controls.
        right_panel, right_body = card(
            "2. Scan or copy"
        )

        self.qr = AnimatedQR()
        right_body.addWidget(self.qr, 1)

        self.reveal_button = button(
            "Click here",
            self.qr.reveal,
            "primary",
        )
        self.reveal_button.setEnabled(False)
        self.reveal_button.setToolTip(
            "Show the QR code or return to the blue tree."
        )

        self.qr.viewChanged.connect(
            lambda showing: self.reveal_button.setText(
                "Show tree" if showing else "Click here"
            )
        )

        self.url = QLineEdit()
        self.url.setReadOnly(True)
        self.url.setPlaceholderText(
            "Create a share to get a link"
        )
        right_body.addWidget(self.url)

        self.copy = button(
            "Copy link",
            self.copy_link,
        )
        self.stop_button = button(
            "Stop sharing",
            self.stop,
            "danger",
        )

        self.copy.setEnabled(False)
        self.stop_button.setEnabled(False)

        actions_row = QHBoxLayout()
        actions_row.setSpacing(10)
        actions_row.addWidget(self.copy, 1)
        actions_row.addWidget(self.stop_button, 1)

        right_body.addLayout(actions_row)
        right_body.addWidget(self.reveal_button)

        right_body.addWidget(
            label(
                "Expires after 15 minutes. Keep LANShare "
                "open. Browser downloads use unencrypted "
                "HTTP; use a trusted network.",
                "muted",
            )
        )

        right_body.addStretch()
        layout.addWidget(right_panel, 2)

        self.network.currentIndexChanged.connect(
            self._update_link
        )

        self.refresh_networks()
        self._health_timer = QTimer(self)
        self._health_timer.setInterval(1000)
        self._health_timer.timeout.connect(self.refresh_status)
        self.refresh_status()

    def showEvent(self, event):
        super().showEvent(event)
        self._health_timer.start()
        self.refresh_status()

    def hideEvent(self, event):
        self._health_timer.stop()
        super().hideEvent(event)

    def refresh_networks(self):
        """Refresh adapters while preserving a valid selection."""
        previous = self.network.currentData()
        rows = self._networks()
        self._network_signature = tuple(rows)

        self.network.blockSignals(True)

        try:
            self.network.clear()

            for name, address in rows:
                self.network.addItem(
                    f"{name} — {address}",
                    address,
                )

                self.network.setItemData(
                    self.network.count() - 1,
                    f"{name}: {address}",
                    Qt.ToolTipRole,
                )

            index = (
                self.network.findData(previous)
                if previous
                else -1
            )
            if index < 0 and self._adapter_name:
                matches = [i for i, row in enumerate(rows) if row[0] == self._adapter_name]
                if len(matches) == 1:
                    index = matches[0]
                    self._link_notice = "Network address changed. Share the updated link or scan the QR again."
            self.network.setCurrentIndex(index)

            self.network.setPlaceholderText(
                "Select Ethernet or Wi-Fi"
                if rows
                else "No connected IPv4 network"
            )
        finally:
            self.network.blockSignals(False)

        self._update_link()

    def refresh_status(self):
        """Keep service, expiry and adapter state current without blocking Qt."""
        if tuple(self._networks()) != self._network_signature:
            self.refresh_networks()
        browser = self.app.browser
        service = browser.snapshot()
        running = service["running"]
        self._clear_shared_selection()
        if self.token and not browser.share_active(self.token):
            self.stop()
            self._link_notice = "This share expired or was stopped. Create a new link."
        if running:
            self._schedule_access_check(force=not self._was_running)
        self._was_running = running
        self.create_button.setEnabled(running and not self._create_busy and self._pending_create is None)
        self.retry_button.setEnabled(not running and not self._retry_active)
        self.retry_button.setText("Reconnecting…" if self._retry_active else "Retry browser sharing")
        message = "" if running else service["message"]
        if running and self._access["state"] not in {"unknown", "ready"}:
            message = self._access["message"]
        if self._link_notice:
            message = "\n".join(filter(None, (message, self._link_notice)))
        self.service_status.setText(message)
        self.service_status.setVisible(bool(message))
        self.service_status.setToolTip(message)
        self.service_status.setAccessibleDescription(message)
        self._update_link()

    def _access_is_recent(self, address):
        interval = 60 if self._access["state"] == "unverified" else 30
        return address == self._access_address and time.monotonic() - self._access_at < interval

    def _schedule_access_check(self, force=False):
        address = self.network.currentData()
        if not address or self._access_checking or self._network_fix_active or not self.app.browser.snapshot()["running"]:
            return
        if not force and self._access_is_recent(address):
            return
        self._access_checking = True
        if address != self._access_address or self._access["state"] not in SHAREABLE_ACCESS_STATES:
            self._access = {"state": "checking", "message": "Checking this network’s browser access…"}
        browser = self.app.browser

        def work():
            local_healthy = False
            try:
                local_healthy = browser.check_health(address)
                if not local_healthy:
                    value = {"state": "server", "message": "Browser sharing is not responding on this network. Use Retry browser sharing."}
                elif sys.platform != "win32":
                    value = {"state": "ready", "message": "Local server responds. Check firewall access and test the link on the receiving device."}
                else:
                    value = inspect_network(address, browser.port)
            except Exception as error:
                logging.warning('Browser access check failed: %s', type(error).__name__)
                value = unverified_access() if local_healthy else {"state": "server", "message": "Browser sharing is not responding on this network. Use Retry browser sharing."}
            try:
                self.access_result.emit({"address": address, "value": value})
            except RuntimeError:
                pass
        threading.Thread(target=work, daemon=True).start()

    @Slot(object)
    def _access_finished(self, result):
        self._access_checking = False
        current = self.network.currentData()
        if result["address"] == current:
            self._store_access(current, result["value"])
        pending = self._pending_create
        self._pending_create = None
        if pending:
            paths, address, selection, folder_name = pending
            self._reset_create_feedback()
            self.stop_button.setEnabled(bool(self.token))
            if address == current == result["address"] and self._access["state"] in SHAREABLE_ACCESS_STATES and self.app.browser.snapshot()["running"]:
                self._start_share_creation(paths, selection, folder_name)
            else:
                self._link_notice = "Link not created. Check the network status, then try again."
        self.refresh_status()

    def _store_access(self, address, value):
        key = (address, self.network.currentText())
        if value['state'] in {'ready', 'blocked', 'profile', 'needs_rule'}:
            self._confirmed_access[key] = dict(value)
        elif value['state'] == 'unverified':
            previous = self._confirmed_access.get(key)
            if previous and previous['state'] in {'blocked', 'profile', 'needs_rule'}:
                value = dict(previous, message=previous['message'] + ' Windows could not recheck access yet.')
        self._access = value
        self._access_address = address
        self._access_at = time.monotonic()

    def retry_browser(self):
        if self._retry_active:
            return
        self._retry_active = True
        self.retry_button.setEnabled(False)
        def work():
            try:
                self.app.browser.retry()
                result = {}
            except Exception as error:
                result = {"error": str(error)}
            try:
                self.retry_result.emit(result)
            except RuntimeError:
                pass
        threading.Thread(target=work, daemon=True).start()

    @Slot(object)
    def _retry_finished(self, result):
        self._retry_active = False
        self._link_notice = result.get("error", "Browser sharing reconnected. Existing unexpired links can be retried.")
        self._access_at = 0
        self.refresh_status()

    def create(self):
        if self._create_busy or self._pending_create is not None:
            return
        self._clear_shared_selection()
        if not self.app.browser.snapshot()["running"]:
            self.refresh_status()
            return

        address = self.network.currentData()
        current_addresses = {
            ip for _, ip in self._networks()
        }

        if not address or address not in current_addresses:
            self.refresh_networks()

            QMessageBox.information(
                self,
                "Choose network",
                "Select your Ethernet or Wi-Fi IP "
                "under Share using first.",
            )
            return

        paths = list(self.picker.paths)

        if not paths:
            QMessageBox.information(
                self,
                "Choose files",
                "Add files or folders before "
                "creating a share.",
            )
            return

        self._link_notice = ""
        try:
            folder_name = self.picker.destination_name()
        except ValueError as error:
            QMessageBox.warning(self, "Folder name", str(error))
            return
        selection = self.picker.snapshot_selection()
        if (self._access["state"] in SHAREABLE_ACCESS_STATES and self._access_is_recent(address)
                and not self._access_checking and not self._network_fix_active):
            self._start_share_creation(paths, selection, folder_name)
            return
        self._pending_create = (paths, address, selection, folder_name)
        self.create_button.setEnabled(False)
        self.stop_button.setEnabled(False)
        self.create_button.setText("Checking network…")
        self._schedule_access_check(force=True)

    def _start_share_creation(self, paths, selection=None, folder_name=None):
        """Prepare the share off the GUI thread, with one job at a time."""
        if self._create_busy:
            return

        self._create_busy = True
        self._create_feedback_timer.stop()
        self._create_angle = 0
        self.create_button.setEnabled(False)
        self.create_button.setText("Creating link…")
        self.create_button.setToolTip("Preparing your files. Please wait.")
        self.stop_button.setEnabled(False)
        self._animate_create_icon()

        if self.create_button.isVisible():
            self._create_spinner_timer.start()

        browser = self.app.browser
        paths = list(paths)
        address = self.network.currentData()
        selection = self.picker.snapshot_selection() if selection is None else selection

        def work():
            token = None
            try:
                if not browser.check_health(address):
                    raise RuntimeError("Browser sharing disconnected while preparing the link. Use Retry browser sharing.")
                token = browser.create(paths, **({"folder_name": folder_name} if folder_name else {}))
                result = {"token": token, "address": address, "selection": selection}
            except Exception as error:
                result = {"error": str(error)}

            try:
                self.create_result.emit(result)
            except RuntimeError:
                # Clean up if the window was destroyed during creation.
                if token is not None:
                    browser.stop(token)

        try:
            threading.Thread(target=work, daemon=True).start()
        except Exception as error:
            self._create_finished({"error": str(error)})

    def _animate_create_icon(self):
        """Paint the spinner in the existing button, without new layout rows."""
        canvas = QPixmap(40, 40)
        canvas.fill(Qt.transparent)
        painter = QPainter(canvas)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(
            QColor("#185753"), 4,
            Qt.SolidLine, Qt.RoundCap,
        ))
        painter.drawArc(
            QRectF(6, 6, 28, 28),
            self._create_angle * 16,
            250 * 16,
        )
        painter.end()
        canvas.setDevicePixelRatio(2)
        self.create_button.setIcon(QIcon(canvas))
        self.create_button.setIconSize(QSize(20, 20))
        self._create_angle = (self._create_angle - 16) % 360

    def _show_created_icon(self):
        canvas = QPixmap(40, 40)
        canvas.fill(Qt.transparent)
        painter = QPainter(canvas)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(
            QColor("#185753"), 4,
            Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin,
        ))
        painter.drawLine(8, 21, 16, 29)
        painter.drawLine(16, 29, 32, 11)
        painter.end()
        canvas.setDevicePixelRatio(2)
        self.create_button.setIcon(QIcon(canvas))
        self.create_button.setIconSize(QSize(20, 20))

    @Slot(object)
    def _create_finished(self, result):
        """Handle success/failure only on the GUI thread."""
        self._create_spinner_timer.stop()
        self._create_busy = False
        self.create_button.setEnabled(True)
        self.stop_button.setEnabled(bool(self.token))

        if "error" in result:
            self._reset_create_feedback()
            QMessageBox.warning(
                self,
                "Could not create share link",
                result["error"],
            )
            return

        try:
            if result.get("address") != self.network.currentData():
                self.app.browser.stop(result["token"])
                raise RuntimeError("The selected network changed. Create the link again on the current network.")
            self.show_share(result["token"])
            self._shared_selection = result["selection"]
            self.refresh_status()
        except Exception as error:
            self._reset_create_feedback()
            QMessageBox.warning(
                self,
                "Could not display share link",
                str(error),
            )
            return

        if self.url.text():
            self._show_created_icon()
            self.create_button.setText("Link created")
            self.create_button.setToolTip(
                "Link created. Test it on the receiving device."
            )
        else:
            self.create_button.setText("Select network")
            self.create_button.setToolTip(
                "Files are prepared. Select a connected Ethernet or Wi-Fi "
                "address to display the link."
            )

        self._create_feedback_timer.start(2500)

    def _reset_create_feedback(self):
        if self._create_busy:
            return
        self._create_feedback_timer.stop()
        self.create_button.setText(self._create_idle_text)
        self.create_button.setIcon(self._create_idle_icon)
        self.create_button.setIconSize(self._create_idle_icon_size)
        self.create_button.setToolTip(self._create_idle_tooltip)

    def eventFilter(self, watched, event):
        if watched is self.create_button:
            if event.type() == QEvent.Hide:
                self._create_spinner_timer.stop()
            elif event.type() == QEvent.Show and self._create_busy:
                self._create_spinner_timer.start()
        return super().eventFilter(watched, event)

    def show_share(self, token):
        self.stop()

        self.token = token
        self.stop_button.setEnabled(True)

        self._update_link()

    def _update_link(self, *_):
        """Update the URL and QR using the selected adapter."""
        address = self.network.currentData()
        if address:
            caption = self.network.currentText()
            self._adapter_name = caption.rsplit(" — ", 1)[0]
        if address != self._access_address:
            self._access = {"state": "unknown", "message": "Checking the selected network before sharing."}
        if not self.token:
            return

        current_addresses = {
            ip for _, ip in self._networks()
        }

        if not address or address not in current_addresses:
            self.url.clear()
            self.url.setPlaceholderText(
                "Select a connected network on the left"
            )

            self.qr.clear()
            self.copy.setEnabled(False)
            self.reveal_button.setEnabled(False)
            return

        url = (
            f"http://{address}:{self.app.browser.port}"
            f"/share/{self.token}"
        )

        publish = (self.app.browser.snapshot()["running"] and self._access["state"] in SHAREABLE_ACCESS_STATES
                   and address == self._access_address)
        if not publish:
            self.url.setText(url)
            self.copy.setEnabled(False)
            self.reveal_button.setEnabled(False)
            self.qr.clear()
            return

        # Preserve the displayed QR when the address has not changed.
        if url == self.url.text() and self.copy.isEnabled():
            return

        self.url.setText(url)
        self.copy.setEnabled(True)

        try:
            self.qr.set_url(url)
            self.reveal_button.setEnabled(True)
        except Exception as error:
            self.qr.clear()
            self.reveal_button.setEnabled(False)

            QMessageBox.warning(
                self,
                "QR unavailable",
                "The share link can still be copied. "
                f"QR generation failed: {error}",
            )

    def copy_link(self):
        """Recheck the selected adapter before copying."""
        self._update_link()

        if self.token and self.url.text() and self.copy.isEnabled():
            QApplication.clipboard().setText(
                self.url.text()
            )

    def stop(self):
        self._clear_shared_selection()
        self._shared_selection = None
        if not self._create_busy:
            self._reset_create_feedback()

        if self.token:
            self.app.browser.stop(self.token)

        self.token = None

        self.url.clear()
        self.url.setPlaceholderText(
            "Create a share to get a link"
        )

        self.qr.clear()

        self.reveal_button.setEnabled(False)
        self.copy.setEnabled(False)
        self.stop_button.setEnabled(False)
        self._link_notice = ""

    def _clear_shared_selection(self):
        if self.token and self._shared_selection is not None and self.app.browser.download_completed(self.token):
            self.picker.discard_sent(self._shared_selection)
            self._shared_selection = None

    def fix_network_access(self):
        """Start checks only when the user clicks the repair button."""
        if self._network_fix_active:
            return

        address = self.network.currentData()
        current_addresses = {
            ip for _, ip in self._networks()
        }

        if not address or address not in current_addresses:
            QMessageBox.information(
                self,
                "Choose network",
                "Select a connected Ethernet or Wi-Fi address first.",
            )
            return

        if not self.app.browser.snapshot()["running"]:
            QMessageBox.warning(
                self,
                "Server unavailable",
                "The browser server is not running. Use Retry browser sharing.",
            )
            return

        self._network_fix_active = True
        self.fix_network_button.setEnabled(False)
        self.fix_network_button.setText(
            "Checking network..."
        )

        self._network_task(
            "check",
            address,
            self.app.browser.port,
        )

    def _network_task(self, phase, address, port):
        """Run Windows checks outside the GUI thread."""
        def work():
            try:
                if phase == "repair":
                    repair_firewall(port)

                if not self.app.browser.check_health(address):
                    raise RuntimeError("Browser sharing disconnected. Use Retry browser sharing.")

                value = inspect_network(
                    address,
                    port,
                )

                result = {
                    "phase": phase,
                    "address": address,
                    "port": port,
                    "value": value,
                }
            except Exception as error:
                result = {
                    "error": str(error),
                }

            try:
                self.network_result.emit(result)
            except RuntimeError:
                # The window may have closed while waiting
                # for Windows administrator approval.
                pass

        threading.Thread(
            target=work,
            daemon=True,
        ).start()

    @Slot(object)
    def _network_finished(self, result):
        """Handle background results on the GUI thread."""
        if "error" not in result and result["address"] != self.network.currentData():
            self._network_fix_active = False
            self.fix_network_button.setEnabled(True)
            self.fix_network_button.setText("Fix network access")
            self._link_notice = "Network changed during the check. Check the current network again."
            self.refresh_status()
            return
        if "error" not in result:
            value = result["value"]

            if (
                value["state"] == "needs_rule"
                and result["phase"] == "check"
            ):
                self.fix_network_button.setText(
                    "Waiting for Windows approval..."
                )

                self._network_task(
                    "repair",
                    result["address"],
                    result["port"],
                )
                return

        self._network_fix_active = False
        self.fix_network_button.setEnabled(True)
        self.fix_network_button.setText(
            "Fix network access"
        )

        if "error" in result:
            QMessageBox.warning(
                self,
                "Network access",
                result["error"],
            )
            return

        value = result["value"]
        if result["address"] == self.network.currentData():
            key = (result['address'], self.network.currentText())
            previous = self._confirmed_access.get(key)
            if (result['phase'] == 'repair' and value['state'] == 'unverified'
                    and previous and previous['state'] == 'needs_rule'):
                # The explicit repair succeeded; only its read-only recheck is
                # unavailable. Keep real block/profile findings intact.
                self._confirmed_access.pop(key, None)
            self._store_access(result["address"], value)
            value = self._access
            self.refresh_status()

        message = (
            f"Checked {result['address']}:{result['port']}\n\n"
            f"{value['message']}"
        )

        if value["state"] == "ready":
            QMessageBox.information(
                self,
                "Network access",
                message,
            )
        else:
            QMessageBox.warning(
                self,
                "Network access",
                message,
            )
