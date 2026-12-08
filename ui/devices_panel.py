"""Discoverable devices and manual address entry."""
import ipaddress
import threading
import sys
import time
from PySide6.QtCore import QByteArray, QEvent, QSize, QUrl, Qt, Signal, Slot
from PySide6.QtGui import QDesktopServices
from PySide6.QtSvgWidgets import QSvgWidget
from PySide6.QtWidgets import QWidget, QDialog, QVBoxLayout, QHBoxLayout, QLineEdit, QListWidget, QMenu, QMessageBox, QSizePolicy
from app.config import PORT
from core.discovery import connection_peers, lan_interfaces
from platform_windows.lan_access import fix_lan_access
from ui.components import label, button
from ui.smooth_network_combo import SmoothNetworkCombo
from platform_windows.hotspot_clients import connected_hotspot_clients
from ui.phone_connection_dialog import PhoneConnectionDialog

class DevicesPanel(QWidget):
    access_result = Signal(object)
    hotspot_result = Signal(object)

    def __init__(self, app, interfaces=None):
        super().__init__()
        self.app = app
        self._interfaces = interfaces or (lambda: lan_interfaces())
        self.peers = []
        self.mode = "ethernet"
        self._all_interfaces = []
        self._adapter_signature = None
        self._selected_adapters = {}
        self._mode_initialized = False
        self._hotspot_clients = []
        self._hotspot_checking = False
        self._hotspot_checked = -float("inf")
        self._manual_dialog = None
        self.hotspot_result.connect(self._hotspot_finished)
        self.access_result.connect(self._access_finished)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        tabs = QHBoxLayout()
        tabs.setSpacing(6)
        self.ethernet_tab = button("Ethernet", lambda: self.set_mode("ethernet"))
        self.wifi_tab = button("Wi-Fi / Hotspot", lambda: self.set_mode("wifi"))
        for tab in (self.ethernet_tab, self.wifi_tab):
            tab.setCheckable(True)
            tab.setMinimumWidth(0)
            tab.setFixedHeight(42)
            tab.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            tab.setStyleSheet("""
                QPushButton { background: #E8F6F5; color: #185753;
                    border: 2px solid #A4DCD6; border-radius: 12px;
                    font-size: 13px; padding: 7px 8px; }
                QPushButton:checked { background: #168F88; color: white; border-color: #168F88; }
                QPushButton:hover { border-color: #185753; }
                QPushButton:focus { border: 2px solid #185753; }
            """)
            tabs.addWidget(tab, 1)
        layout.addLayout(tabs)

        self.adapter_combo = SmoothNetworkCombo()
        self.adapter_combo.setMinimumWidth(0)
        self.adapter_combo.setMinimumContentsLength(10)
        self.adapter_combo.setFixedHeight(44)
        self.adapter_combo.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.adapter_combo.setAccessibleName("Local adapter used for sending")
        self.adapter_combo.setToolTip("Choose the sender's connected adapter and IP address.")
        layout.addWidget(self.adapter_combo)
        # Keep background diagnostic text out of the layout: its changing line
        # count used to resize the panel during every hotspot refresh.
        self.hotspot_status = label("", "muted")
        self.hotspot_status.setParent(self)
        self.hotspot_status.hide()

        device_heading = QHBoxLayout()
        title = label("Available devices", "section")
        title.setStyleSheet("border-bottom: none; padding-bottom: 0;")
        device_heading.addWidget(title, 1)
        self.refresh_button = button("Refresh", self.refresh_devices)
        self.refresh_button.setFixedSize(88, 36)
        self.refresh_button.setStyleSheet("padding: 4px 8px; border-radius: 18px;")
        device_heading.addWidget(self.refresh_button)
        layout.addLayout(device_heading)
        self.summary = label("Searching for devices on your network…", "muted")
        # Retained for compatibility, but no longer occupies space above the list.
        self.summary.hide()
        self.list = QListWidget()
        self.list.setMinimumWidth(240)
        self.list.setMinimumHeight(100)
        self.list.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOn)
        self.list.setTextElideMode(Qt.ElideRight)
        self.list.setAccessibleName("Available receiving devices")
        layout.addWidget(self.list, 1)

        # Reuse the file picker's viewport-overlay pattern for this empty list.
        self.empty = QWidget(self.list.viewport())
        self.empty.setAttribute(Qt.WA_TransparentForMouseEvents)
        empty_layout = QVBoxLayout(self.empty)
        empty_layout.setContentsMargins(14, 12, 14, 12)
        empty_layout.setSpacing(9)
        empty_layout.addStretch()

        self.empty_icon = QSvgWidget()
        self.empty_icon.load(QByteArray(b"""
            <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 48">
                <g fill="none" stroke="#79A6A1" stroke-width="4"
                   stroke-linejoin="round" stroke-linecap="round">
                    <rect x="9" y="4" width="46" height="32" rx="3"/>
                    <path d="M9 37 3 43h58l-6-6M26 41h12"/>
                </g>
            </svg>
        """))
        self.empty_icon.setFixedSize(58, 44)
        self.empty_icon.setAccessibleName("No nearby computers")
        empty_layout.addWidget(self.empty_icon, 0, Qt.AlignCenter)

        self.empty_title = label("No devices found")
        self.empty_title.setAlignment(Qt.AlignCenter)
        self.empty_title.setStyleSheet(
            "color: #185753; font-size: 18px; font-weight: 700;"
        )
        empty_layout.addWidget(self.empty_title)
        self.empty_help = label(
            "Open FileBridge on the other computer,\nor connect by IP below.", "muted"
        )
        self.empty_help.setAlignment(Qt.AlignCenter)
        empty_layout.addWidget(self.empty_help)
        empty_layout.addStretch()
        self.list.viewport().installEventFilter(self)

        self.address = QLineEdit()
        self.address.setParent(self)
        self.address.hide()
        self.address.setPlaceholderText("Local IP, e.g. 192.168.1.20")
        self.hint = label("Select a device, then add files and send.", "muted")
        self.hint.setFixedHeight(40)
        self.hint.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        layout.addWidget(self.hint)
        controls = QHBoxLayout()
        controls.setContentsMargins(0, 0, 0, 0)
        controls.setSpacing(8)
        self.phone_button = button("Connect phone", self.connect_phone)
        self.more_button = button("More options", lambda: None)
        controls.addWidget(self.phone_button, 1)
        controls.addWidget(self.more_button, 1)
        layout.addLayout(controls)
        self.options_menu = QMenu(self.more_button)
        self.options_menu.setStyleSheet("""
            QMenu { background: #FFFFFF; color: #185753; border: 1px solid #A4DCD6; padding: 6px; }
            QMenu::item { padding: 9px 18px; }
            QMenu::item:selected { background: #E8F6F5; }
            QMenu::item:disabled { color: #879C99; }
        """)
        self.options_menu.addAction("Connect by IP…", self._show_manual)
        self.hotspot_action = self.options_menu.addAction("Set up a hotspot…", self._show_hotspot_setup)
        self.options_menu.addSeparator()
        self.access_button = self.options_menu.addAction("Fix LAN access", self.fix_access)
        self.access_button.setToolTip("Check direct-transfer and discovery firewall rules. Windows may ask for administrator approval.")
        self.options_menu.addAction("Connection details…", self._show_connection_details)
        self.more_button.setMenu(self.options_menu)
        # Local styling keeps the rest of the application's buttons unchanged.
        control_style = """
            QPushButton {
                background-color: #EFF8F7;
                color: #185753;
                border: 1px solid #A4DCD6;
                border-radius: 18px;
                padding: 7px 8px;
                font-weight: 600;
            }
            QPushButton:hover {
                background-color: #E0F2EF;
                border-color: #2BA8A2;
            }
            QPushButton:pressed {
                background-color: #CDEFEA;
            }
            QPushButton:focus {
                border: 1px solid #1E8C86;
            }
            QPushButton:disabled {
                background-color: #ECF0EE;
                color: #879C99;
                border-color: #D6E1DF;
            }
        """
        for control in (self.phone_button, self.more_button):
            control.setMinimumWidth(0)
            control.setFixedHeight(42)
            control.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
            control.setStyleSheet(control_style)
        self.list.currentRowChanged.connect(self._update_hint)
        self.adapter_combo.currentIndexChanged.connect(self._adapter_changed)
        self.refresh()

    def _show_manual(self):
        if self._manual_dialog is None:
            self._manual_dialog = QDialog(self)
            self._manual_dialog.setWindowTitle("Connect by IP")
            self._manual_dialog.setMinimumWidth(330)
            layout = QVBoxLayout(self._manual_dialog)
            layout.addWidget(label("Connect by IP", "section"))
            layout.addWidget(label("Enter the other computer's local IP. FileBridge must be open there.", "muted"))
            layout.addWidget(self.address)
            self.address.show()
            def submit():
                if self.manual():
                    self._manual_dialog.accept()
            self.address.returnPressed.connect(submit)
            row = QHBoxLayout()
            row.addWidget(button("Connect", submit))
            row.addWidget(button("Cancel", self._manual_dialog.reject))
            layout.addLayout(row)
        self.address.setFocus()
        self.address.selectAll()
        self._manual_dialog.exec()

    def _show_hotspot_setup(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Set up a hotspot")
        dialog.setMinimumWidth(350)
        layout = QVBoxLayout(dialog)
        layout.addWidget(label("Connect both devices", "section"))
        layout.addWidget(label("1. Turn on a hotspot on one device.\n2. Join it from the other device.\n3. Return here and click Refresh.", "muted"))
        layout.addWidget(button("Open hotspot settings", lambda: self._open_settings("network-mobilehotspot")))
        layout.addWidget(button("Open Wi-Fi settings", lambda: self._open_settings("network-wifi")))
        layout.addWidget(button("Done", dialog.accept))
        dialog.exec()

    def _show_connection_details(self):
        selected = self.adapter_combo.currentText() or "No connected adapter"
        detail = self.hotspot_status.text() if self.mode == "wifi" else "Open FileBridge on the receiving computer, then refresh."
        QMessageBox.information(self, "Connection details", selected + "\n\n" + detail)

    def _update_hint(self, *_):
        index = self.list.currentRow()
        peer = self.peers[index] if 0 <= index < len(self.peers) else {}
        if peer.get("receiver_kind") == "hotspot":
            text = "Use Connect phone to let this device receive files."
        elif self.mode == "wifi":
            text = "Select a device, or use Connect phone for a phone or tablet."
        else:
            text = "Select a device, then add files and send."
        self.hint.setText(text)

    def connect_phone(self):
        self.refresh()
        adapter = next((row for row in self._all_interfaces if row["ip"] == self.adapter_combo.currentData()), None)
        browser = getattr(self.app, "browser", None)
        if not adapter or not browser or not getattr(browser, "nearby", None):
            QMessageBox.information(self, "Connect phone", "Select a connected Wi-Fi / hotspot adapter and wait for the browser service to start.")
            return
        try:
            dialog = PhoneConnectionDialog(self, browser, adapter)
            dialog.exec()
            self.refresh()
        except Exception as error:
            QMessageBox.warning(self, "Connect phone", str(error))

    def _check_hotspot(self, force=False):
        if self.mode != "wifi" or self._hotspot_checking:
            return
        if not force and time.monotonic() - self._hotspot_checked < 5:
            return
        self._hotspot_checking = True
        source = self.adapter_combo.currentData()
        self.hotspot_status.setText("Checking connected hotspot devices…")
        def work():
            try:
                result = connected_hotspot_clients()
            except Exception:
                result = {"clients": [], "message": "Hotspot client list unavailable. Use Connect phone / tablet."}
            result['source'] = source
            try:
                self.hotspot_result.emit(result)
            except RuntimeError:
                pass
        threading.Thread(target=work, daemon=True).start()

    def _hotspot_finished(self, result):
        self._hotspot_checking = False
        if result.get('source', self.adapter_combo.currentData()) != self.adapter_combo.currentData():
            self._hotspot_checked = -float('inf')
            self.refresh()
            return
        self._hotspot_checked = time.monotonic()
        self._hotspot_clients = result["clients"]
        self.hotspot_status.setText(result["message"])
        self.refresh()

    def _open_settings(self, page):
        if page not in ("network-mobilehotspot", "network-wifi"):
            return
        if sys.platform != "win32":
            QMessageBox.information(self, "Windows settings", "Hotspot setup uses Windows settings. Connect both computers to the same network, then refresh devices.")
            return
        if not QDesktopServices.openUrl(QUrl("ms-settings:" + page)):
            QMessageBox.information(self, "Open Windows settings", "Open Windows Settings > Network & internet, then choose Mobile hotspot or Wi-Fi.")

    def set_mode(self, mode):
        if mode not in ("ethernet", "wifi"):
            return
        previous = self.adapter_combo.currentData()
        if previous:
            self._selected_adapters[self.mode] = previous
        self.mode = mode
        self._mode_initialized = True
        self._adapter_signature = None
        self.refresh()

    def _adapter_changed(self, *_):
        if self.adapter_combo.currentData():
            self._selected_adapters[self.mode] = self.adapter_combo.currentData()
        self.refresh()

    def _refresh_adapters(self):
        self._all_interfaces = self._interfaces()
        if not self._mode_initialized:
            kinds = {row.get("kind", "ethernet") for row in self._all_interfaces}
            self.mode = "ethernet" if "ethernet" in kinds or "wifi" not in kinds else "wifi"
            self._mode_initialized = True
        self.ethernet_tab.setChecked(self.mode == "ethernet")
        self.wifi_tab.setChecked(self.mode == "wifi")
        self.hotspot_action.setEnabled(self.mode == "wifi")
        rows = [row for row in self._all_interfaces if row.get("kind", "ethernet") == self.mode]
        signature = (self.mode, tuple((row["name"], row["ip"]) for row in rows))
        if signature == self._adapter_signature:
            return
        self._hotspot_clients = []
        self._hotspot_checked = -float('inf')
        previous = self._selected_adapters.get(self.mode)
        blocked = self.adapter_combo.blockSignals(True)
        try:
            self.adapter_combo.clear()
            for row in rows:
                caption = "Wi-Fi hotspot" if row.get("hotspot") else row["name"]
                self.adapter_combo.addItem(f"{caption} — {row['ip']}", row["ip"])
                self.adapter_combo.setItemData(self.adapter_combo.count() - 1, f"{row['name']} — {row['ip']}", Qt.ToolTipRole)
            index = self.adapter_combo.findData(previous) if previous else -1
            self.adapter_combo.setCurrentIndex(index if index >= 0 else (0 if rows else -1))
            self.adapter_combo.setPlaceholderText("No connected Ethernet" if self.mode == "ethernet" else "No connected Wi-Fi / hotspot")
        finally:
            self.adapter_combo.blockSignals(blocked)
        self._adapter_signature = signature
        if self.adapter_combo.currentData():
            self._selected_adapters[self.mode] = self.adapter_combo.currentData()

    def _position_empty(self):
        rect = self.list.viewport().rect()
        self.empty.setGeometry(rect)
        # Keep the short title visible in small windows; hide decoration first.
        self.empty_icon.setVisible(rect.height() >= 140)
        self.empty_help.setVisible(rect.height() >= 100)
        self.empty.setVisible(not self.peers)
        if not self.peers:
            self.empty.raise_()

    def eventFilter(self, watched, event):
        if watched is self.list.viewport() and event.type() in (QEvent.Resize, QEvent.Show):
            self._position_empty()
        return super().eventFilter(watched, event)

    def refresh(self):
        self._refresh_adapters()
        source = self.adapter_combo.currentData()
        peers = connection_peers(self.app.peers.snapshot(), self._all_interfaces, self.mode, source)
        if self.mode == "wifi":
            self._check_hotspot()
            nearby = getattr(getattr(self.app, "browser", None), "nearby", None)
            browsers = [p for p in nearby.snapshot() if p["bound_source"] == source] if nearby else []
            known_ips = {p["ip"] for p in peers}
            for peer in connection_peers(browsers + self._hotspot_clients, self._all_interfaces, self.mode, source):
                if peer["ip"] not in known_ips:
                    known_ips.add(peer["ip"])
                    peers.append(peer)
            adapter = next((row for row in self._all_interfaces if row["ip"] == source), {})
            if adapter.get("hotspot"):
                peers.extend(dict(p, source_ip=source) for p in self._hotspot_clients if not p["addresses"])
        if self.adapter_combo.currentData() is None:
            peers = []
        if peers != self.peers:
            current = self.list.currentItem()
            selected_key = current.data(Qt.UserRole) if current else None
            self.peers = peers
            self.list.clear()
            for index, peer in enumerate(peers):
                kind = peer.get("receiver_kind")
                status = ("Needs connection" if kind == "hotspot" else
                          "Saved address" if peer.get('_manual_mode') else "Ready to receive")
                address = peer["ip"] or "IP not reported by Windows"
                self.list.addItem(f"{peer['name']}\n{status}\n{address}")
                self.list.item(index).setSizeHint(QSize(0, 88))
                key = (peer.get('device_id'), peer['ip'], peer.get('source_ip'))
                self.list.item(index).setData(Qt.UserRole, key)
                self.list.item(index).setToolTip(f"{peer['name']}\n{address}\n" + ("Use Connect phone to receive files." if kind == "hotspot" else "Saved address; availability is checked when sending." if peer.get('_manual_mode') else "Ready to receive files."))
                if key == selected_key:
                    self.list.setCurrentRow(index)
        self.summary.setText(f"{len(peers)} device(s) available · select a receiver" if peers else "No devices found")
        self.list.setAccessibleDescription(self.summary.text())
        busy = bool(getattr(self.app, "_discovery_refreshing", False))
        self.refresh_button.setEnabled(not busy)
        self.refresh_button.setToolTip("Refreshing devices…" if busy else "Refresh devices")
        self.phone_button.setEnabled(self.mode == "wifi" and self.adapter_combo.currentData() is not None)
        self.phone_button.setToolTip("Connect a phone or tablet with a QR code." if self.mode == "wifi" else "Select Wi-Fi / Hotspot to connect a phone.")
        if self.adapter_combo.currentData() is None:
            self.empty_title.setText("No Ethernet connection" if self.mode == "ethernet" else "No Wi-Fi connection")
            self.empty_help.setText("Connect an Ethernet cable, then refresh." if self.mode == "ethernet" else "Join Wi-Fi, or use More options to set up a hotspot.")
        else:
            self.empty_title.setText("No devices found")
            self.empty_help.setText("Open FileBridge on the other computer,\nor use Connect phone." if self.mode == "wifi" else "Open FileBridge on the other computer,\nor use More options to connect by IP.")
        self._update_hint()
        self._position_empty()

    def manual(self):
        try:
            self.refresh()
            source = self.adapter_combo.currentData()
            if not source:
                raise ValueError("Choose a connected adapter in this tab first.")
            address = str(ipaddress.IPv4Address(self.address.text().strip()))
            value = ipaddress.ip_address(address)
            if not value.is_private or value.is_loopback or value.is_link_local or value.is_unspecified or value.is_multicast:
                raise ValueError("Use the other computer's local/private IPv4 address")
            if address in {row["ip"] for row in self._all_interfaces}:
                raise ValueError("Enter the other computer's IP, not this computer's IP")
            self.app.peers.update("manual:" + self.mode + ":" + address, dict(name="Manual " + address, device_id="Verified during pairing", ip=address, port=PORT, _manual_mode=self.mode))
            self.refresh()
            for index, peer in enumerate(self.peers):
                if peer['ip'] == address:
                    self.list.setCurrentRow(index)
                    break
            return True
        except ValueError as error:
            QMessageBox.warning(self, "Address", str(error))
            return False

    def selected(self):
        self.refresh()
        index = self.list.currentRow()
        if index < 0:
            raise ValueError("Select a receiving device first")
        return self.peers[index]

    def refresh_devices(self):
        try:
            self._check_hotspot(force=True)
            self.app.refresh_discovery()
            self.refresh()
        except Exception as error:
            QMessageBox.warning(self, "Discovery", str(error))

    def fix_access(self):
        if not self.access_button.isEnabled():
            return
        self.access_button.setEnabled(False)
        self.access_button.setText("Checking LAN access…")
        port = self.app.transfers.port if self.app.transfers else PORT
        def work():
            try:
                result = {"message": fix_lan_access(port)}
            except Exception as error:
                result = {"error": str(error)}
            try:
                self.access_result.emit(result)
            except RuntimeError:
                pass
        threading.Thread(target=work, daemon=True).start()

    @Slot(object)
    def _access_finished(self, result):
        self.access_button.setEnabled(True)
        self.access_button.setText("Fix LAN access")
        if "error" in result:
            QMessageBox.warning(self, "LAN access", result["error"])
        else:
            QMessageBox.information(self, "LAN access", result["message"])
