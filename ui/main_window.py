"""FileBridge desktop shell with a teal, cream and gold theme."""

import logging
import threading
from PySide6.QtCore import QTimer, Qt, QSize, Signal, Slot
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QMainWindow,
    QWidget,
    QFrame,
    QVBoxLayout,
    QHBoxLayout,
    QStackedWidget,
    QScrollArea,
    QMessageBox,
)

from app.config import BUILD_ID
from core.discovery import lan_interfaces
from platform_windows.paths import resource

from ui.components import (
    label,
    button,
    card,
    heading,
    terminal_status,
)
from ui.devices_panel import DevicesPanel
from ui.phone_connection_dialog import PhoneSendDialog
from ui.file_picker import FilePicker
from ui.transfer_queue import TransferQueue
from ui.history_view import HistoryView
from ui.share_link_dialog import SharePanel
from ui.settings_window import SettingsPanel
from ui.transfer_notifications import TransferNotifications
from ui.overview_panel import OverviewPanel, icon


class MainWindow(QMainWindow):
    snapshot_ready = Signal(object)

    def __init__(self, app):
        super().__init__()

        self.app = app
        self._interfaces = []
        self._settings = None
        self._refreshing = False
        self.snapshot_ready.connect(self._snapshot_ready)
        self._sent_selections = {}
        self._browser_selections = {}

        self.setWindowTitle(f"FileBridge — {BUILD_ID}")
        self.resize(1280, 820)
        self.setMinimumSize(1080, 700)

        root = QWidget()
        root.setObjectName("appRoot")

        shell = QHBoxLayout(root)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)

        self.setCentralWidget(root)

        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(230)

        sidebar.setStyleSheet("""
            QFrame#sidebar {
                background: #FFFFFF;
                border-radius: 0;
                border-right: 1px solid #D4EAE6;
            }

            QFrame#sidebar QLabel {
                color: #073F42;
            }

            QFrame#sidebar QLabel[role="brand"] {
                font-size: 27px;
                font-weight: 750;
            }

            QFrame#sidebar QPushButton {
                color: #073F42;
                background: transparent;
                border: 2px solid transparent;
                border-radius: 17px;
                text-align: left;
                padding: 9px 10px;
                font-size: 15px;
                font-weight: 600;
            }

            QFrame#sidebar QPushButton:hover {
                background: #E8F6F3;
            }

            QFrame#sidebar QPushButton:pressed {
                background: #ACDDD5;
            }

            QFrame#sidebar QPushButton:checked {
                background: #C0EAE4;
                color: #073F42;
            }

            QFrame#sidebar QPushButton:focus {
                border: 2px solid #006B65;
            }
        """)

        nav = QVBoxLayout(sidebar)
        nav.setContentsMargins(12, 30, 12, 20)
        nav.setSpacing(12)

        brand_row = QHBoxLayout()

        # Display your transparent logo beside the application name.
        brand_icon = label("")
        brand_icon.setFixedSize(44, 44)
        brand_icon.setAlignment(Qt.AlignCenter)

        logo = QPixmap(
            str(resource("assets/filebridge_logo.png"))
        )

        brand_icon.setPixmap(
            logo.scaled(
                44,
                44,
                Qt.KeepAspectRatio,
                Qt.SmoothTransformation,
            )
        )

        brand_row.addWidget(brand_icon)
        brand_row.addWidget(label("FileBridge", "brand"))

        nav.addLayout(brand_row)
        nav.addSpacing(24)

        self.nav_buttons = []

        titles = [
            "Overview",
            "Local sharing",
            "Transfers",
            "Browser sharing",
            "History",
            "Settings",
        ]

        navigation_icons = (
            "home",
            "send",
            "transfer",
            "browser",
            "history",
            "settings",
        )

        for index, title in enumerate(titles):
            item = button(
                title,
                lambda checked=False, i=index: self.navigate(i),
            )

            item.setCheckable(True)
            item.setIcon(icon(navigation_icons[index]))
            item.setIconSize(QSize(26, 26))
            item.setMinimumHeight(48)

            self.nav_buttons.append(item)
            nav.addWidget(item)

        nav.addStretch()
        shell.addWidget(sidebar)

        content = QVBoxLayout()
        content.setSpacing(16)
        content.setContentsMargins(24, 22, 24, 20)

        self.top_bar = QWidget()

        top = QHBoxLayout(self.top_bar)
        top.setContentsMargins(0, 0, 0, 0)

        eyebrow = label(
            "YOUR LOCAL SHARING SPACE",
            "muted",
        )
        eyebrow.setMinimumWidth(300)

        top.addWidget(eyebrow)
        top.addStretch()

        self.device_name = label("", "badge")
        self.device_name.setMinimumWidth(180)

        top.addWidget(self.device_name)
        content.addWidget(self.top_bar)

        self.pages = QStackedWidget()
        content.addWidget(self.pages, 1)

        shell.addLayout(content, 1)

        # Overview.
        self.overview = OverviewPanel(self.navigate)
        self.metrics = self.overview.metrics

        self.add_page(self.overview)

        # Local sharing.
        send, send_layout = self.page(
            "Share anything by your local network",
            "1. Select a receiving device     "
            "2. Add files or folders     "
            "3. Send",
        )

        columns = QHBoxLayout()

        panel, body = card()

        self.devices = DevicesPanel(app, interfaces=lambda: self._interfaces)
        body.addWidget(self.devices)

        columns.addWidget(panel, 2)

        panel, body = card("Drop files or folders here")

        self.picker = FilePicker()
        self.picker.hint.hide()

        body.addWidget(self.picker, 1)
        body.addWidget(
            button(
                "Send to selected device  →",
                self.send,
                "primary",
            )
        )

        columns.addWidget(panel, 3)

        send_layout.addLayout(columns, 1)
        self.add_page(send)

        # Transfers and incoming requests.
        page = QWidget()

        layout = QVBoxLayout(page)
        layout.setContentsMargins(2, 6, 10, 16)

        self.queue = TransferQueue(app, self.navigate)

        layout.addWidget(self.queue, 1)
        self.add_page(page)

        # Browser sharing.
        page = QWidget()

        layout = QVBoxLayout(page)
        layout.setContentsMargins(2, 6, 10, 16)
        layout.setSpacing(18)

        self.share = SharePanel(app, networks=lambda: sorted(
            [(row['name'], row['ip']) for row in self._interfaces
             if not row.get('virtual') or row.get('hotspot')],
            key=lambda row: (row[0].lower(), row[1])))

        layout.addWidget(self.share, 1)
        self.add_page(page)

        # History.
        page, layout = self.page(
            "Your sharing story.",
            "A record of sent and received files.",
        )

        self.history = HistoryView()

        layout.addWidget(self.history, 1)
        self.add_page(page)

        # Settings.
        page, layout = self.page(
            "How would you like to be remembered?",
            "Manage your device name, download folder "
            "and pairing identity.",
        )

        layout.addWidget(SettingsPanel(app))
        self.add_page(page)

        # Transfer and request events.
        app.events.transfer.connect(
            self.queue.update_transfer
        )
        app.events.transfer.connect(self.sent_transfer_finished, Qt.QueuedConnection)

        self.transfer_notifications = TransferNotifications(
            self,
            app.history,
        )

        app.events.transfer.connect(
            self.transfer_notifications.update_transfer
        )

        self.queue.receivedAction.connect(
            self.transfer_notifications.show_received
        )

        self.transfer_notifications.pathChanged.connect(
            self.queue.update_saved_path
        )

        app.events.request.connect(self.request)
        app.events.result.connect(self.result)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(1000)

        self.navigate(0)
        self.refresh()

        app.start()

    def page(self, title, subtitle):
        page = QWidget()

        layout = QVBoxLayout(page)
        layout.setContentsMargins(2, 6, 10, 16)
        layout.setSpacing(18)

        heading(layout, title, subtitle)

        return page, layout

    def add_page(self, page):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(page)

        self.pages.addWidget(scroll)

    def navigate(self, index):
        self.pages.setCurrentIndex(index)
        self.top_bar.setVisible(index != 0)

        for i, item in enumerate(self.nav_buttons):
            item.setChecked(i == index)

        if index == 4:
            self.history.refresh(self.app.history)

    def refresh(self):
        self._clear_browser_selections()
        self.share._clear_shared_selection()
        self.history.refresh(self.app.history, render=self.pages.currentIndex() == 4)
        self._refresh_cached()
        if self._refreshing:
            return
        self._refreshing = True
        def work():
            result = {}
            for key, read in (('settings', self.app.settings.read), ('interfaces', lan_interfaces)):
                try:
                    result[key] = read()
                except Exception:
                    logging.exception('Could not refresh UI %s', key)
            try:
                self.snapshot_ready.emit(result)
            except RuntimeError:
                pass
        threading.Thread(target=work, daemon=True).start()

    @Slot(object)
    def _snapshot_ready(self, result):
        self._refreshing = False
        self._interfaces = result.get('interfaces', self._interfaces)
        self._settings = result.get('settings', self._settings)
        self._refresh_cached()

    def _refresh_cached(self):
        settings = self._settings
        if settings is None:
            return

        self.device_name.setText(settings["name"])
        if self.pages.currentIndex() in (0, 1):
            self.devices.refresh()

        if self.pages.currentIndex() != 0:
            return

        self.overview.update_data(
            name=settings["name"],
            peers=self.app.peers.snapshot(),
            transfers=list(self.queue.rows.values()),
            history_count=self.history.record_count,
            status=" | ".join(part for part in self.app.status.split(" | ")
                              if not part.startswith("Browser service"))
                   + " | " + self.app.browser.snapshot()["message"],
            adapters=self._interfaces,
        )

    def send(self):
        try:
            self._clear_browser_selections()
            peer = self.devices.selected()
            if peer.get("receiver_kind") == "hotspot":
                self.devices.connect_phone()
                return
            if peer.get("receiver_kind") == "browser":
                if not self.picker.paths:
                    raise ValueError("Select files or folders")
                selection = self.picker.snapshot_selection()
                name = self.picker.destination_name()
                dialog = PhoneSendDialog(self, self.app.browser, peer, list(selection), **({"folder_name": name} if name else {}))
                dialog.exec()
                if dialog.token:
                    self._browser_selections[dialog.token] = selection
                    self._clear_browser_selections()
                return
            if not self.app.transfers:
                raise RuntimeError(
                    "Transfer service unavailable"
                )

            if not self.picker.paths:
                raise ValueError(
                    "Select files or folders"
                )

            selection = self.picker.snapshot_selection()
            name = self.picker.destination_name()
            transfer_id = self.app.transfers.send(
                peer,
                list(selection),
                **({"folder_name": name} if name else {}),
            )
            self._sent_selections[transfer_id] = selection

            self.navigate(2)

        except Exception as error:
            QMessageBox.warning(
                self,
                "Send",
                str(error),
            )

    def sent_transfer_finished(self, state):
        if state.get("direction") != "sent":
            return
        status = state.get("status", "")
        if status != "Completed" and status != "Cancelled" and not status.startswith("Failed"):
            return
        selection = self._sent_selections.pop(state.get("id"), None)
        if selection is not None and status == "Completed":
            self.picker.discard_sent(selection)

    def _clear_browser_selections(self):
        for token, selection in list(self._browser_selections.items()):
            if self.app.browser.download_completed(token):
                self.picker.discard_sent(selection)
                self._browser_selections.pop(token, None)
            elif not self.app.browser.share_active(token):
                self._browser_selections.pop(token, None)

    def request(self, request):
        if (
            request.get("expired")
            or request["done"].is_set()
        ):
            return

        self.navigate(2)
        self.queue.add_request(request)

    def result(self, result):
        if "error" in result:
            QMessageBox.warning(
                self,
                "Action failed",
                result["error"],
            )

        elif (
            isinstance(result.get("value"), dict)
            and "share" in result["value"]
        ):
            self.share.show_share(
                result["value"]["share"]
            )

    def closeEvent(self, event):
        self.queue.close_requests()
        self.timer.stop()
        self.app.close()
        event.accept()
