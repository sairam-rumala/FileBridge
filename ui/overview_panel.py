"""Approved Overview design: white navigation and teal file-sharing banner.

Edit TEXT to change wording without changing the layout. Data is supplied by
MainWindow; this module never starts servers or creates transfers by itself.
"""

from PySide6.QtCore import QByteArray, Qt, QSize, QRectF
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtSvgWidgets import QSvgWidget
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QProgressBar, QSizePolicy, QVBoxLayout, QWidget,
)

from ui.components import button, terminal_status, size_text

# All text for the approved front page is kept together for easy editing.
TEXT = {
    "eyebrow": "Overview",
    "title": "Good things travel together.",
    "hero_title": "Share without care.",
    "hero_description": "Share files directly with your local devices.",
    "send": "Send files",
    "browser": "Share with a browser",
    "devices": "Your network",
    "devices_description": "Devices on your local network.",
    "transfers": "Transfer activity",
    "empty_title": "No transfers running",
    "empty_description": "Your next transfer will appear here.",
    "view_transfers": "View transfers",
}

COLORS = {
    "ink": "#073F42", "teal": "#006B65", "mint": "#EAF7F5",
    "line": "#B9E0DC", "muted": "#537774", "gold": "#FFD23F",
    "white": "#FFFFFF", "green": "#237A3B", "warning": "#946300",
}

# One icon family, rendered as SVG at the actual display's pixel density.
PATHS = {
    "home": '<path d="M3 11 12 3l9 8M5 10v11h5v-7h4v7h5V10"/>',
    "send": '<path d="M12 16V3m-5 5 5-5 5 5M4 15v6h16v-6"/>',
    "transfer": '<path d="M3 7h17m-5-5 5 5-5 5M21 17H4m5-5-5 5 5 5"/>',
    "browser": '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 9h18M7 6.5h.1M10 6.5h.1"/>',
    "history": '<circle cx="12" cy="12" r="9"/><path d="M12 6v6l4 2"/>',
    "settings": '<path d="m9 3-.5 3-2 .9L4 6 2 10l2.5 2L4 15l2 3 3-1 2 1 .5 3h4l.5-3 2-1 2.5 1 2-4-2.5-2 .5-3-2-3-3 1-2-1L13 3Z"/><circle cx="12" cy="12" r="3"/>',
    "laptop": '<path d="M5 17V4h14v13M2 20l3-3h14l3 3H2Z"/>',
    "user": '<circle cx="12" cy="7" r="4"/><path d="M4 22v-3a8 8 0 0 1 16 0v3"/>',
    "network": '<circle cx="5" cy="13" r="3"/><circle cx="19" cy="4" r="3"/><circle cx="19" cy="21" r="3"/><path d="m8 12 8-6m-8 9 8 5M19 7v11"/>',
    "ethernet": '<rect x="3" y="4" width="18" height="13" rx="1"/><path d="M7 12v5m3-5v5m4-5v5m3-5v5M9 17v4h6v-4"/>',
}


def icon(name, color=None, size=28):
    color = color or COLORS["teal"]
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">{PATHS[name]}</svg>'
    renderer = QSvgRenderer(QByteArray(svg.encode()))
    result = QIcon()
    for scale in (1, 2, 3):
        pixmap = QPixmap(size * scale, size * scale)
        pixmap.fill(Qt.transparent)
        pixmap.setDevicePixelRatio(scale)
        painter = QPainter(pixmap)
        renderer.render(painter, QRectF(0, 0, size, size))
        painter.end()
        result.addPixmap(pixmap)
    return result


def text(value, role="body"):
    item = QLabel(value)
    item.setTextFormat(Qt.PlainText)
    item.setProperty("homeRole", role)
    item.setWordWrap(True)
    item.setMinimumWidth(0)
    return item


def icon_label(name, color=None, size=30):
    item = QLabel()
    item.setPixmap(icon(name, color, size).pixmap(QSize(size, size)))
    item.setFixedSize(size, size)
    return item


ILLUSTRATION = '''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 430 200">
<g opacity=".16" fill="#79D6CC"><path d="M15 167C-18 110 20 26 93 50c48-39 100 15 83 57 57 37 13 87-43 62Z"/><path d="M240 172c-22-41 1-76 36-85-8-59 58-85 89-49 49-18 79 28 55 58 25 50-19 91-64 66Z"/></g>
<g fill="none" stroke="#FFF" stroke-width="5" stroke-linecap="round" stroke-dasharray="3 12"><path d="M102 88Q192 1 318 83"/></g><path fill="#FFF" d="m305 73 21 14-24 3Z"/>
<ellipse cx="91" cy="181" rx="70" ry="8" fill="#004C49"/><ellipse cx="340" cy="181" rx="70" ry="8" fill="#004C49"/>
<g stroke="#D9F9F4" stroke-width="5" stroke-linejoin="round"><rect x="34" y="88" width="116" height="75" rx="6" fill="#7CC6BF"/><rect x="43" y="98" width="98" height="54" rx="2" fill="#ECFCF9" stroke="none"/><path d="M83 164v13h-20m20 0h21m-12-13v13h23" fill="none"/>
<rect x="282" y="88" width="116" height="75" rx="6" fill="#7CC6BF"/><rect x="291" y="98" width="98" height="54" rx="2" fill="#ECFCF9" stroke="none"/><path d="M331 164v13h-20m20 0h21m-12-13v13h23" fill="none"/></g>
<g fill="#8CB8B5"><rect x="52" y="108" width="21" height="7" rx="2"/><rect x="81" y="108" width="47" height="6" rx="2"/><rect x="52" y="124" width="21" height="7" rx="2"/><rect x="81" y="124" width="40" height="6" rx="2"/><rect x="300" y="108" width="21" height="7" rx="2"/><rect x="329" y="108" width="47" height="6" rx="2"/><rect x="300" y="124" width="21" height="7" rx="2"/><rect x="329" y="124" width="40" height="6" rx="2"/></g>
<path d="M188 32h20l7 9h34a5 5 0 0 1 5 6l-7 37h-66l4-47a5 5 0 0 1 3-5Z" fill="#FFD23F" stroke="#FFE987" stroke-width="2"/><path d="m182 49 72-3-7 38h-66Z" fill="#FFCA25"/><path d="m205 17-3-10m21 8 3-10m15 17 8-8" fill="none" stroke="#FFD23F" stroke-width="5" stroke-linecap="round"/>
</svg>'''


class OverviewPanel(QWidget):
    def __init__(self, navigate):
        super().__init__()
        self.navigate = navigate
        self.setObjectName("overviewPanel")
        self.setMinimumWidth(760)
        self._peers = None
        c = COLORS
        self.setStyleSheet(f'''
            QWidget#overviewPanel {{ background: transparent; }}
            QWidget#overviewPanel QLabel {{ color: {c['ink']}; background: transparent; border: none; padding: 0; font-family: "Segoe UI", "DejaVu Sans"; font-size: 14px; }}
            QWidget#overviewPanel QLabel[homeRole="eyebrow"] {{ font-size: 15px; color: {c['teal']}; }}
            QWidget#overviewPanel QLabel[homeRole="title"] {{ font-size: 30px; font-weight: 750; }}
            QWidget#overviewPanel QLabel[homeRole="section"] {{ font-size: 20px; font-weight: 700; }}
            QWidget#overviewPanel QLabel[homeRole="muted"] {{ color: {c['muted']}; }}
            QWidget#overviewPanel QLabel[homeRole="strong"] {{ font-size: 16px; font-weight: 700; }}
            QFrame#homeHero {{ border: none; border-radius: 18px; background: qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #146F69,stop:1 #005951); }}
            QFrame#homeHero QLabel {{ color: white; }}
            QFrame#homeHero QLabel[homeRole="heroTitle"] {{ font-size: 30px; font-weight: 750; }}
            QFrame#homeHero QLabel[homeRole="heroBody"] {{ font-size: 16px; }}
            QFrame#homeCard, QFrame#homeMetrics {{ background: {c['white']}; border: 1px solid {c['line']}; border-radius: 15px; }}
            QFrame#homePeer {{ background: {c['mint']}; border: none; border-radius: 12px; }}
            QFrame#homeStatus {{ background: transparent; border: 1px solid {c['line']}; border-radius: 14px; }}
            QFrame#homeUserBadge {{ background: #D7F1ED; border-radius: 20px; border: none; }}
            QWidget#overviewPanel QPushButton {{ border: 1px solid #178B82; border-radius: 21px; padding: 8px 18px; color: {c['ink']}; background: transparent; font-size: 15px; font-weight: 700; }}
            QWidget#overviewPanel QPushButton:hover {{ background: #D5EFEA; }}
            QWidget#overviewPanel QPushButton:pressed {{ background: #B9DFD8; }}
            QWidget#overviewPanel QPushButton:focus {{ border: 2px solid #073F42; }}
            QWidget#overviewPanel QPushButton:disabled {{ color: #688680; background: #E5EEEB; border-color: #C0D1CC; }}
            QWidget#overviewPanel QPushButton#homeSend {{ background: {c['gold']}; border-color: {c['gold']}; }}
            QWidget#overviewPanel QPushButton#homeSend:hover {{ background: #FFE16B; }}
            QWidget#overviewPanel QPushButton#homeSend:pressed {{ background: #E9BA1C; }}
            QWidget#overviewPanel QPushButton#homeBrowser {{ color: white; border: 2px solid #DFF7F1; }}
            QWidget#overviewPanel QPushButton#homeBrowser:hover {{ background: #267E75; }}
            QWidget#overviewPanel QPushButton#homeBrowser:pressed {{ background: #004E49; }}
            QWidget#overviewPanel QPushButton#homeBrowser:focus {{ border-color: #FFD23F; }}
            QWidget#overviewPanel QPushButton#homeViewTransfers {{ color: {c['teal']}; border: none; font-weight: 500; text-decoration: underline; }}
            QWidget#overviewPanel QProgressBar {{ background: #E1F1ED; min-height: 8px; max-height: 8px; border: none; border-radius: 4px; }}
            QWidget#overviewPanel QProgressBar::chunk {{ background: #1E8C86; border-radius: 4px; }}
        ''')
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(18)

        header = QHBoxLayout()
        header.setContentsMargins(0, 8, 0, 14)
        titles = QVBoxLayout()
        titles.setSpacing(8)
        titles.addWidget(text(TEXT["eyebrow"], "eyebrow"))
        titles.addWidget(text(TEXT["title"], "title"))
        header.addLayout(titles, 1)
        badge = QFrame()
        badge.setObjectName("homeUserBadge")
        badge_layout = QHBoxLayout(badge)
        badge_layout.setContentsMargins(14, 8, 16, 8)
        badge_layout.addWidget(icon_label("user", size=24))
        self.user = text("", "strong")
        badge_layout.addWidget(self.user)
        self.user.setWordWrap(False)
        self.user.setMaximumWidth(220)
        header.addWidget(badge, 0, Qt.AlignTop)
        layout.addLayout(header)

        hero = QFrame()
        hero.setObjectName("homeHero")
        hero.setMinimumHeight(200)
        hero_layout = QHBoxLayout(hero)
        hero_layout.setContentsMargins(26, 24, 20, 24)
        hero_layout.setSpacing(8)
        hero_text = QVBoxLayout()
        hero_text.setSpacing(10)
        hero_text.addStretch()
        hero_text.addWidget(text(TEXT["hero_title"], "heroTitle"))
        hero_text.addWidget(text(TEXT["hero_description"], "heroBody"))
        hero_text.addSpacing(7)
        actions = QHBoxLayout()
        actions.setSpacing(10)
        self.send_button = button(TEXT["send"] + "  →", lambda: navigate(1))
        self.send_button.setObjectName("homeSend")
        self.browser_button = button(TEXT["browser"], lambda: navigate(3))
        self.browser_button.setObjectName("homeBrowser")
        actions.addWidget(self.send_button)
        actions.addWidget(self.browser_button)
        actions.addStretch()
        hero_text.addLayout(actions)
        hero_text.addStretch()
        hero_layout.addLayout(hero_text, 6)
        illustration = QSvgWidget()
        illustration.load(QByteArray(ILLUSTRATION.encode()))
        illustration.setMinimumWidth(190)
        illustration.setMaximumHeight(170)
        illustration.setMaximumWidth(390)
        illustration.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        illustration.setAccessibleName("Two computers sharing a folder")
        hero_layout.addWidget(illustration, 4)
        layout.addWidget(hero, 1)

        columns = QHBoxLayout()
        columns.setSpacing(18)
        network, network_layout = self._card(TEXT["devices"])
        network_layout.addWidget(text(TEXT["devices_description"], "muted"))
        self.device_container = QWidget()
        self.device_layout = QVBoxLayout(self.device_container)
        self.device_layout.setContentsMargins(0, 9, 0, 0)
        self.device_layout.setSpacing(8)
        network_layout.addWidget(self.device_container)
        network_layout.addStretch()
        columns.addWidget(network, 1)

        activity, activity_layout = self._card(TEXT["transfers"])
        self.activity_icon = icon_label("transfer", "#72C9BF", 42)
        activity_layout.addStretch()
        activity_layout.addWidget(self.activity_icon, 0, Qt.AlignHCenter)
        self.activity_title = text(TEXT["empty_title"], "strong")
        self.activity_title.setAlignment(Qt.AlignCenter)
        activity_layout.addWidget(self.activity_title)
        self.activity_detail = text(TEXT["empty_description"], "muted")
        self.activity_detail.setAlignment(Qt.AlignCenter)
        activity_layout.addWidget(self.activity_detail)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setTextVisible(False)
        self.progress.hide()
        activity_layout.addWidget(self.progress)
        self.view_button = button(TEXT["view_transfers"], lambda: navigate(2))
        self.view_button.setObjectName("homeViewTransfers")
        activity_layout.addWidget(self.view_button, 0, Qt.AlignHCenter)
        activity_layout.addStretch()
        columns.addWidget(activity, 1)
        layout.addLayout(columns, 1)

        metrics = QFrame()
        metrics.setObjectName("homeMetrics")
        metrics.setMinimumHeight(78)
        metrics_layout = QHBoxLayout(metrics)
        metrics_layout.setContentsMargins(20, 16, 20, 16)
        self.metrics = []
        for index, (symbol, caption) in enumerate((
            ("laptop", "device available"), ("transfer", "active transfers"), ("history", "history records")
        )):
            if index:
                metrics_layout.addWidget(self._divider())
            metrics_layout.addWidget(icon_label(symbol))
            number = text("0", "section")
            caption_label = text(caption)
            metrics_layout.addWidget(number)
            metrics_layout.addWidget(caption_label, 1)
            self.metrics.append(number)
            if index == 0:
                self.device_caption = caption_label
        layout.addWidget(metrics)

        footer = QFrame()
        footer.setObjectName("homeStatus")
        footer.setMinimumHeight(54)
        footer_layout = QHBoxLayout(footer)
        footer_layout.setContentsMargins(18, 12, 18, 12)
        self.connection = text("●  Starting services…", "strong")
        footer_layout.addWidget(self.connection, 3)
        footer_layout.addWidget(self._divider())
        footer_layout.addWidget(icon_label("ethernet", size=24))
        self.network_address = text("Checking network…")
        self.network_address.setFont(QFont("Consolas", 11))
        footer_layout.addWidget(self.network_address, 3)
        footer_layout.addWidget(self._divider())
        self.services = text("Services: Starting", "strong")
        footer_layout.addWidget(self.services, 2)
        layout.addWidget(footer)

    @staticmethod
    def _divider():
        item = QFrame()
        item.setFrameShape(QFrame.VLine)
        item.setFixedWidth(1)
        item.setStyleSheet("background: #B9E0DC; border: none;")
        return item

    @staticmethod
    def _card(title):
        frame = QFrame()
        frame.setObjectName("homeCard")
        frame.setMinimumHeight(210)
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(10)
        layout.addWidget(text(title, "section"))
        return frame, layout

    def update_data(self, *, name, peers, transfers, history_count, status, adapters):
        # Bound the badge; a renamed device must never widen the whole window.
        self.user.setText(self.user.fontMetrics().elidedText(name, Qt.ElideRight, 170))
        self.user.setToolTip(name)
        if peers != self._peers:
            self._peers = [dict(peer) for peer in peers]
            while self.device_layout.count():
                item = self.device_layout.takeAt(0)
                if item.widget():
                    item.widget().deleteLater()
            if not peers:
                self.device_layout.addWidget(text(
                    "No devices found yet. Open LANShare on the other computer.", "muted"
                ))
            for peer in peers[:2]:
                row = QFrame()
                row.setObjectName("homePeer")
                row_layout = QHBoxLayout(row)
                row_layout.setContentsMargins(14, 12, 14, 12)
                row_layout.addWidget(icon_label("laptop"))
                peer_name = text(str(peer.get("name", "Device")), "strong")
                peer_name.setToolTip(f"{peer.get('name', 'Device')}\n{peer.get('ip', '')}")
                row_layout.addWidget(peer_name, 1)
                available = text("● Available")
                available.setStyleSheet("color: #006B65;")
                row_layout.addWidget(available)
                self.device_layout.addWidget(row)
            if len(peers) > 2:
                more = button(f"View all {len(peers)} devices", lambda: self.navigate(1))
                self.device_layout.addWidget(more)
        active = [row for row in transfers if not terminal_status(row["status"])]
        for widget, value in zip(self.metrics, (len(peers), len(active), history_count)):
            widget.setText(str(value))
        self.device_caption.setText("device available" if len(peers) == 1 else "devices available")
        self.progress.setVisible(bool(active))
        if active:
            total = sum(row.get("total", 0) for row in active)
            done = sum(row.get("bytes", 0) for row in active)
            self.activity_title.setText(f"{len(active)} transfer(s) in progress")
            self.activity_detail.setText(f"{size_text(done)} / {size_text(total)}")
            self.progress.setValue(min(100, int(done * 100 / max(total, 1))))
        else:
            self.activity_title.setText(TEXT["empty_title"])
            self.activity_detail.setText(TEXT["empty_description"])
        raw = status.lower()
        ready = all(part in raw for part in (
            "app transfer service ready", "discovery ready", "browser service ready"
        )) and not any(word in raw for word in ("unavailable", "failed", "stopped", "refreshing"))
        if ready and adapters:
            connection, services, tone = "●  Local network ready", "Services: Ready", COLORS["green"]
        elif "starting" in raw:
            connection, services, tone = "●  Starting services…", "Services: Starting", COLORS["muted"]
        else:
            connection, services, tone = "●  Check connection", "Services: Check status", COLORS["warning"]
        self.connection.setText(connection)
        self.connection.setStyleSheet(f"color: {tone};")
        self.services.setText(services)
        self.services.setStyleSheet(f"color: {tone};")
        # The complete diagnostic text is always available as a tooltip.
        self.connection.setToolTip(status)
        self.services.setToolTip(status)
        addresses = " · ".join(f"{row['name']} · {row['ip']}" for row in adapters)
        self.network_address.setText(addresses or "No connected LAN adapter")
        self.network_address.setToolTip(addresses or status)
