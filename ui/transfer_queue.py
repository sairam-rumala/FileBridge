"""FileBridge Transfers: incoming approvals and one shared activity list."""

import ast
import threading
from pathlib import PurePosixPath

from PySide6.QtCore import QByteArray, QEasingCurve, QRectF, Qt, QTimer, QUrl, QVariantAnimation, Signal, Slot
from PySide6.QtGui import QColor, QDesktopServices, QPainter, QPen, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QLabel, QFrame, QHBoxLayout, QProgressBar, QScrollArea, QSizePolicy, QVBoxLayout, QWidget, QMessageBox

from ui.components import button, label, size_text, terminal_status, folder_inventory_lines
from ui.incoming_dialog import IncomingRequestCard

TEAL = "#185753"
REQUEST_ART = '''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 240 165">
<ellipse cx="116" cy="148" rx="90" ry="9" fill="#E2F2EF"/>
<g fill="none" stroke="#147D75" stroke-width="4" stroke-linejoin="round">
<rect x="49" y="46" width="137" height="88" rx="7" fill="#DDF3EF"/>
<path d="M48 134H30v8q0 5 9 5h157q9 0 9-5v-8h-19" fill="#FFF"/>
<path d="M91 66h36l16 16v43H91Z" fill="#FFF"/><path d="M127 66v17h16M117 89v23m-9-9 9 9 9-9"/>
<path d="M177 20q39-9 40 19 0 22-32 23l-15 12 3-17q-14-11-11-21 3-12 15-16Z" fill="#EFF9F7"/>
<path d="M183 35q1-11 11-5 7 5-3 11v5M190 51v2M51 30l-7-11M36 41l-12-3"/>
</g></svg>'''
ACTIVITY_ART = '''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 420 180">
<g fill="#E9F5F2"><ellipse cx="57" cy="157" rx="41" ry="5"/><ellipse cx="363" cy="157" rx="41" ry="5"/></g>
<path d="M91 101Q210-29 329 101" fill="none" stroke="#209B8E" stroke-width="3" stroke-dasharray="5 9" stroke-linecap="round"/>
<g fill="#FFFFFF" stroke="#148B82" stroke-width="3.2" stroke-linecap="round" stroke-linejoin="round">
<rect x="23" y="99" width="68" height="51" rx="5"/>
<path d="M23 110h68M15 150h84l-6 7H21Z" fill="#F1FAF7"/>
<path d="M57 139v-19m-7 7 7-7 7 7"/>
<rect x="329" y="99" width="68" height="51" rx="5"/>
<path d="M329 110h68M321 150h84l-6 7h-72Z" fill="#F1FAF7"/>
<path d="M363 120v19m-7-7 7 7 7-7"/>
<path d="M186 30h17l8 10h24v41h-49Z" fill="#FFD23F"/>
</g></svg>'''


def plain(value, role="body"):
    item = label(str(value), role)
    item.setTextFormat(Qt.PlainText)
    item.setMinimumWidth(0)
    return item


def empty_state(svg, title, description, roomy=False):
    widget = QWidget()
    layout = QVBoxLayout(widget)
    layout.setContentsMargins(16, 12 if roomy else 20, 16, 12 if roomy else 20)
    layout.setSpacing(0 if roomy else 12)
    layout.addStretch()
    art = QLabel()
    width, height = (280, 125) if roomy else (220, 150)
    art.setFixedSize(width, height)
    canvas = QPixmap(width * 2, height * 2)
    canvas.fill(Qt.transparent)
    painter = QPainter(canvas)
    renderer = QSvgRenderer(QByteArray(svg.encode()))
    if roomy:
        bounds = renderer.viewBoxF()
        scale = min(canvas.width() / bounds.width(), canvas.height() / bounds.height())
        fitted_width, fitted_height = bounds.width() * scale, bounds.height() * scale
        renderer.render(painter, QRectF(
            (canvas.width() - fitted_width) / 2,
            (canvas.height() - fitted_height) / 2,
            fitted_width, fitted_height,
        ))
    else:
        renderer.render(painter)
    painter.end()
    canvas.setDevicePixelRatio(2)
    art.setPixmap(canvas)
    art.setAccessibleName(title)
    layout.addWidget(art, 0, Qt.AlignHCenter)
    if roomy:
        layout.addSpacing(28)
    heading = plain(title)
    heading.setStyleSheet("font-size: 20px; font-weight: 700; color: #185753;")
    heading.setAlignment(Qt.AlignCenter)
    layout.addWidget(heading)
    if roomy:
        layout.addSpacing(12)
    detail = plain(description, "muted")
    detail.setAlignment(Qt.AlignCenter)
    layout.addWidget(detail)
    layout.addStretch()
    return widget, layout


class PacketFlow(QWidget):
    """Small transfer indicator; runs only during visible, actual byte transfer."""
    def __init__(self):
        super().__init__()
        self.setFixedSize(145, 42)
        self.setAccessibleName("File transfer activity")
        self.phase = 0.0
        self.active = False
        self.receiving = False
        self.timer = QTimer(self)
        self.timer.setInterval(33)
        self.timer.timeout.connect(self._tick)

    def _tick(self):
        self.phase = (self.phase + 0.018) % 1
        self.update()

    def set_active(self, active, receiving=False):
        self.active, self.receiving = active, receiving
        if active and self.isVisible():
            self.timer.start()
        else:
            self.timer.stop()
        self.update()

    def showEvent(self, event):
        super().showEvent(event)
        self.set_active(self.active, self.receiving)

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor("#147D75"), 1.8))
        for x in (3, 113):
            painter.drawRoundedRect(QRectF(x, 8, 27, 21), 2, 2)
            painter.drawLine(x-2, 32, x+30, 32)
        painter.setPen(QPen(QColor("#83B8B0"), 1.3, Qt.DashLine))
        painter.drawLine(37, 21, 106, 21)
        painter.setPen(QPen(QColor("#147D75"), 1.5))
        painter.setBrush(QColor("#FFFFFF"))
        for offset in (0.0, 0.5):
            phase = (self.phase + offset) % 1
            x = 40 + 54 * (1-phase if self.receiving else phase)
            painter.drawRoundedRect(QRectF(x, 13, 9, 13), 1, 1)
            painter.drawLine(int(x+2), 18, int(x+7), 18)
        painter.end()


class TransferCard(QFrame):
    def __init__(self, owner, ident):
        super().__init__()
        self.setObjectName("txTransfer")
        self.ident = ident
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(12)
        top = QHBoxLayout()
        self.title = plain("", "section")
        self.title.setStyleSheet("border: none; padding: 0; font-size: 16px;")
        self.status = plain("")
        self.status.setObjectName("txBadge")
        top.addWidget(self.title, 1)
        top.addWidget(self.status)
        layout.addLayout(top)
        file_row = QHBoxLayout()
        file_labels = QVBoxLayout()
        self.filename = plain("")
        self.filename.setStyleSheet("font-size: 16px; font-weight: 700;")
        self.file_detail = plain("", "muted")
        file_labels.addWidget(self.filename)
        file_labels.addWidget(self.file_detail)
        file_row.addLayout(file_labels, 1)
        self.flow = PacketFlow()
        file_row.addWidget(self.flow)
        layout.addLayout(file_row)
        progress_row = QHBoxLayout()
        self.progress = QProgressBar()
        self.progress.setRange(0, 1000)
        self.progress.setValue(0)
        self.progress.setTextVisible(False)
        self.percent = plain("0%")
        self.percent.setMinimumWidth(42)
        self.percent.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        progress_row.addWidget(self.progress, 1)
        progress_row.addWidget(self.percent)
        layout.addLayout(progress_row)
        numbers = QHBoxLayout()
        self.amount = plain("", "muted")
        self.speed = plain("", "muted")
        self.eta = plain("", "muted")
        numbers.addWidget(self.amount, 1)
        numbers.addWidget(self.speed)
        numbers.addWidget(self.eta)
        layout.addLayout(numbers)
        actions = QHBoxLayout()
        self.detail = plain("", "muted")
        actions.addWidget(self.detail, 1)
        self.cancel = button("Cancel transfer", lambda: owner.cancel(ident), "danger")
        actions.addWidget(self.cancel)
        layout.addLayout(actions)
        self.received_actions = QWidget()
        received = QHBoxLayout(self.received_actions)
        received.setContentsMargins(0, 0, 0, 0)
        received.addWidget(button("Open folder", lambda: owner.open_folder(ident)))
        received.addWidget(button("Save elsewhere…", lambda: owner.save_elsewhere(ident)))
        layout.addWidget(self.received_actions)
        self.received_actions.hide()
        self.animation = QVariantAnimation(self)
        self.animation.setDuration(180)
        self.animation.setEasingCurve(QEasingCurve.OutCubic)
        self.animation.valueChanged.connect(lambda value: self.progress.setValue(int(value)))

    def update_state(self, state):
        status = str(state.get("status", "Connecting"))
        completed = status.lower() == "completed"
        terminal = terminal_status(status)
        receiving = state.get("direction") == "received"
        peer = state.get("peer", "Device")
        if isinstance(peer, str) and peer.startswith(("{", "(")):
            try:
                peer = ast.literal_eval(peer)
            except (ValueError, SyntaxError):
                peer = "Device"
        if isinstance(peer, dict):
            peer = peer.get("name") or peer.get("ip") or "Device"
        elif isinstance(peer, tuple):
            peer = peer[0] if peer else "Device"
        direction = ("Received from" if completed else "Receiving from") if receiving else ("Sent to" if completed else "Sending to")
        self.title.setText(f"{direction} {peer}")
        self.status.setText(status)
        files = state.get("files", [])
        names = [PurePosixPath(str(name).replace("\\", "/")).name for name in files]
        self.filename.setText(names[0] if len(names) == 1 else f"{len(names)} files" if names else "Preparing files…")
        self.filename.setToolTip("\n".join(str(name) for name in files))
        total = max(0, state.get("total", 0))
        done = max(0, state.get("bytes", 0))
        speed = max(0, state.get("speed", 0))
        content_total = state.get('content_total', total)
        self.file_detail.setText(f"{len(files)} file(s) · {size_text(content_total)}")
        folders = folder_inventory_lines(files)
        if folders:
            preview = folders[:3] + ([f"and {len(folders) - 3} more folders"] if len(folders) > 3 else [])
            self.file_detail.setText(f"{len(files)} file(s) · {size_text(content_total)}\n" + " · ".join(preview))
        if state.get("folder_name"):
            self.file_detail.setText(self.file_detail.text() + "\nFolder: " + str(state["folder_name"]))
        self.file_detail.setToolTip("\n".join(folders))
        transferring = status.lower() == "transferring"
        self.flow.set_active(transferring, receiving)
        self.flow.setVisible(not terminal)
        self.animation.stop()
        if total > 0 or terminal:
            old = self.progress.value() if self.progress.maximum() else 0
            target = 1000 if completed else min(1000, int(1000*done/max(1,total)))
            self.progress.setRange(0, 1000)
            if self.isVisible() and transferring and target > old:
                self.animation.setStartValue(max(0, old))
                self.animation.setEndValue(target)
                self.animation.start()
            else:
                self.progress.setValue(target)
            self.percent.setText(f"{target//10}%")
        else:
            self.progress.setRange(0, 0)
            self.percent.setText("—")
        self.amount.setText(f"{size_text(done)} / {size_text(total)}")
        self.speed.setText(f"{size_text(speed)}/s" if transferring else "")
        remaining = max(0, total-done)
        seconds = max(1, round(remaining/speed)) if speed and remaining else 0
        eta = f"About {seconds} sec left" if seconds < 60 else f"About {(seconds+59)//60} min left"
        self.eta.setText(eta if transferring and seconds else "")
        self.detail.setText(status)
        self.cancel.setVisible(not terminal)
        self.cancel.setEnabled(not terminal)
        if status == 'Cancelling…':
            self.cancel.setText('Cancelling…')
            self.cancel.setEnabled(False)
        else:
            self.cancel.setText('Cancel transfer')
        self.received_actions.setVisible(receiving and completed and bool(state.get("saved_path")))


class TransferQueue(QWidget):
    receivedAction = Signal(object, bool)
    cancel_failed = Signal(str, str)

    def __init__(self, app, navigate=None):
        super().__init__()
        self.app, self.navigate = app, navigate
        self.rows, self.widgets, self.requests, self.received_buttons = {}, {}, {}, {}
        self._cancelling = {}
        self.cancel_failed.connect(self._cancel_failed)
        self.setObjectName("txPage")
        self.setMinimumWidth(760)
        self.setStyleSheet('''
            QWidget#txPage { background: transparent; }
            QFrame#txPanel, QFrame#txTransfer { background: white; border: 1px solid #B9DEDA; border-radius: 15px; }
            QWidget#txPage QLabel { color: #185753; }
            QWidget#txPage QLabel[role="section"] { border: none; padding-bottom: 0; }
            QLabel#txBadge { background: #E0F2EF; border: none; border-radius: 12px; padding: 4px 10px; font-weight: 700; }
            QLabel#txNote { background: #E3F3F0; border: none; border-radius: 10px; padding: 12px; }
            QWidget#txPage QProgressBar { border: none; border-radius: 8px; min-height: 15px; max-height: 15px; background: #E0F2EF; }
            QWidget#txPage QProgressBar::chunk { background: #209D90; border-radius: 8px; }
            QPushButton#txLink { border: none; background: transparent; color: #08786F; text-decoration: underline; font-weight: 500; padding: 4px 8px; }
            QPushButton#txLink:hover { background: #E3F3F0; }
            QPushButton#txLink:focus { border: 2px solid #1E8C86; }
        ''')
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(18)
        header = QHBoxLayout()
        title_area = QVBoxLayout()
        title_area.addWidget(plain("Transfers", "title"))
        title_area.addWidget(plain("Manage incoming requests and follow your file transfers.", "muted"))
        header.addLayout(title_area, 1)
        header.addWidget(button("Send files  ↑", lambda: self._go(1), "primary"))
        layout.addLayout(header)
        columns = QHBoxLayout()
        columns.setSpacing(18)
        left, left_layout, self.request_badge = self._panel("Incoming requests", "0")
        right, right_layout, self.active_badge = self._panel("Transfer activity", "0 active", history=True)
        columns.addWidget(left, 1)
        columns.addWidget(right, 2)
        layout.addLayout(columns, 1)
        self.request_scroll, request_body = self._scroller()
        self.request_content = QVBoxLayout(request_body)
        self.request_content.setContentsMargins(0, 0, 0, 0)
        self.request_empty, _ = empty_state(REQUEST_ART, "No requests waiting", "When someone sends you files,\nyou can accept or decline here.")
        self.request_content.addWidget(self.request_empty, 1)
        self.request_cards = QVBoxLayout()
        self.request_cards.setContentsMargins(0, 0, 0, 0)
        self.request_content.addLayout(self.request_cards)
        self.request_content.addStretch()
        left_layout.addWidget(self.request_scroll, 1)
        note = plain("ⓘ  You approve each incoming transfer.", "muted")
        note.setObjectName("txNote")
        left_layout.addWidget(note)
        self.activity_scroll, activity_body = self._scroller()
        self.activity_content = QVBoxLayout(activity_body)
        self.activity_content.setContentsMargins(0, 0, 0, 0)
        self.empty, empty_layout = empty_state(
            ACTIVITY_ART,
            "No transfers in progress",
            "Send files or accept an incoming request\nto get started.",
            roomy=True,
        )
        empty_layout.insertSpacing(empty_layout.count()-1, 20)
        # empty_layout.insertWidget(empty_layout.count()-1, button("Send files  →", lambda: self._go(1)), 0, Qt.AlignHCenter)
        self.activity_content.addWidget(self.empty, 1)
        self.cards = QVBoxLayout()
        self.cards.setContentsMargins(0, 0, 0, 0)
        self.activity_content.addLayout(self.cards)
        self.activity_content.addStretch()
        right_layout.addWidget(self.activity_scroll, 1)
        right_layout.addWidget(plain("↔  Sending and receiving activity appears here.", "muted"))
        helper = plain("Keep FileBridge open on both computers to send and receive files.", "muted")
        helper.setObjectName("txNote")
        layout.addWidget(helper)

    def _go(self, index):
        callback = self.navigate or getattr(self.window(), "navigate", None)
        if callback:
            callback(index)

    def _panel(self, title, count, history=False):
        panel = QFrame()
        panel.setObjectName("txPanel")
        panel.setMinimumHeight(440)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(12)
        top = QHBoxLayout()
        top.addWidget(plain(title, "section"), 1)
        badge = plain(count)
        badge.setObjectName("txBadge")
        top.addWidget(badge)
        if history:
            link = button("View history", lambda: self._go(4))
            link.setObjectName("txLink")
            top.addWidget(link)
        layout.addLayout(top)
        line = QFrame()
        line.setFixedHeight(1)
        line.setStyleSheet("background: #C9E4E0; border: none;")
        layout.addWidget(line)
        return panel, layout, badge

    @staticmethod
    def _scroller():
        scroll = QScrollArea()
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body = QWidget()
        scroll.setWidget(body)
        return scroll, body

    def add_request(self, request):
        key = id(request)
        if key in self.requests or request.get("expired") or request["done"].is_set():
            return
        item = IncomingRequestCard(request, self)
        self.requests[key] = item
        self.request_cards.addWidget(item)
        item.resolved.connect(self._request_finished)
        self.request_empty.hide()
        self.request_badge.setText(str(len(self.requests)))
        if item.finished:
            self._request_finished(item)
        else:
            item.show_notification()

    def _request_finished(self, item):
        self.requests.pop(id(item.request), None)
        self.request_cards.removeWidget(item)
        item.hide()
        # Detach before deferred deletion: the request scroller may be destroyed
        # before Qt drains its pending deletions when the window closes.
        item.setParent(None)
        item.deleteLater()
        self.request_empty.setVisible(not self.requests)
        self.request_badge.setText(str(len(self.requests)))

    def close_requests(self):
        for item in list(self.requests.values()):
            item.finish(False)

    def update_transfer(self, state):
        ident = state["id"]
        if ident in self._cancelling:
            if terminal_status(state['status']):
                self._cancelling.pop(ident, None)
            else:
                state = dict(state, status='Cancelling…', speed=0)
        self.rows[ident] = dict(state)
        self.empty.hide()
        if ident not in self.widgets:
            panel = TransferCard(self, ident)
            self.widgets[ident] = panel
            self.received_buttons[ident] = panel.received_actions
            self.cards.addWidget(panel)
        self.widgets[ident].update_state(state)
        active = sum(not terminal_status(row["status"]) for row in self.rows.values())
        self.active_badge.setText(f"{active} active")

    def _received_state(self, ident):
        state = dict(self.rows[ident])
        for row in self.app.history.read():
            if row.get("id") == ident and row.get("saved_path"):
                state["saved_path"] = row["saved_path"]
                break
        return state

    def open_folder(self, ident):
        path = self._received_state(ident).get("saved_path")
        if path and not QDesktopServices.openUrl(QUrl.fromLocalFile(path)):
            QMessageBox.warning(self, "Open folder", f"Could not open:\n{path}")

    def save_elsewhere(self, ident):
        self.receivedAction.emit(self._received_state(ident), True)

    @Slot(str, str)
    def update_saved_path(self, ident, path):
        if ident in self.rows:
            self.rows[ident]["saved_path"] = path

    def cancel(self, ident):
        state = self.rows.get(ident)
        if not self.app.transfers or not state or terminal_status(state['status']) or ident in self._cancelling:
            return
        self._cancelling[ident] = state['status']
        self.update_transfer(dict(state, status='Cancelling…', speed=0))
        def work():
            try:
                self.app.transfers.cancel(ident)
            except Exception as error:
                try:
                    self.cancel_failed.emit(ident, str(error))
                except RuntimeError:
                    pass
        threading.Thread(target=work, daemon=True).start()

    @Slot(str, str)
    def _cancel_failed(self, ident, error):
        status = self._cancelling.pop(ident, None)
        if status is not None and not terminal_status(self.rows[ident]['status']):
            self.update_transfer(dict(self.rows[ident], status=status))
            QMessageBox.warning(self, 'Could not cancel transfer', error)
