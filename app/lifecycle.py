"""Application service composition and UI-independent worker coordination."""

import logging
import threading
import time
from logging.handlers import RotatingFileHandler
from app.events import Events
from core.security import Identity
from core.discovery import Discovery, lan_interfaces
from core.presence import PresenceMonitor
from core.peer_manager import PeerManager
from core.transfer_manager import TransferManager
from browser_share.server import BrowserServer
from storage.settings_manager import SettingsManager
from storage.history_manager import HistoryManager
from storage.device_manager import DeviceManager
from storage.resume_manager import ResumeManager
from platform_windows.paths import runtime_root


class Application:
    def __init__(self):
        self.root = runtime_root()
        logging.basicConfig(
            level=logging.INFO,
            handlers=[
                RotatingFileHandler(
                    self.root / "logs/lanshare.log", maxBytes=2_000_000, backupCount=3
                )
            ],
            format="%(asctime)s %(levelname)s %(message)s",
        )
        self.events = Events()
        self.settings = SettingsManager(self.root)
        self.history = HistoryManager(self.root)
        self.devices = DeviceManager(self.root)
        self.resume = ResumeManager(self.root)
        self.identity = Identity(self.root, self.settings.read()["device_id"])
        self.peers = PeerManager()
        self.pending = []
        self.transfers = None
        self.discovery = None
        self._discovery_lock = threading.RLock()
        self._discovery_refreshing = False
        self._closing = False
        self._maintenance_stop = threading.Event()
        self._presence = None
        self._maintenance_thread = None
        self._last_discovery_attempt = None
        self._last_discovery_at = 0
        self.browser = BrowserServer(self.history)
        self.status = "Starting services"

    def ask(self, kind, cancelled=None, **values):
        request = dict(kind=kind, done=threading.Event(), answer=False, **values)
        self.pending.append(request)
        self.events.request.emit(request)
        deadline = time.monotonic() + 120
        while not request['done'].wait(.05):
            if (cancelled is not None and cancelled.is_set()) or time.monotonic() >= deadline:
                break
        request["expired"] = True
        self.pending.remove(request)
        if cancelled is not None and cancelled.is_set():
            request['answer'] = False
            raise InterruptedError('Cancelled')
        return request["answer"]

    def start(self):
        def work():
            messages = []
            try:
                self.transfers = TransferManager(
                    self.identity,
                    self.settings,
                    self.devices,
                    self.history,
                    lambda name, ident, fp: self.ask(
                        "pair", name=name, ident=ident, fingerprint=fp
                    ),
                    lambda peer, items: self.ask("incoming", peer=peer, items=items, folder_name=getattr(items, "folder_name", None)),
                    self.events.transfer.emit,
                    ask=self.ask,
                )
                messages.append("App transfer service ready")
                try:
                    with self._discovery_lock:
                        if not self._closing:
                            self.discovery = Discovery(
                                self.settings.read(), self.transfers.port, self.peers
                            )
                    messages.append("Discovery ready: " + ", ".join(self.discovery.addresses) if self.discovery else "Discovery stopped")
                except Exception as error:
                    logging.exception("Discovery startup failed")
                    messages.append("Discovery unavailable: " + str(error))
            except Exception as error:
                messages.append("Transfer service unavailable: " + str(error))
            if self.transfers and not self._closing:
                self._presence = PresenceMonitor(self.peers, stop=self._maintenance_stop)
                self._presence.start()
            try:
                self.browser.start()
                messages.append("Browser service ready")
            except Exception as error:
                messages.append("Browser service unavailable: " + str(error))
            self.status = " | ".join(messages)
            if self.transfers and not self._closing:
                self._maintenance_thread = threading.Thread(target=self._maintain_discovery, daemon=True)
                self._maintenance_thread.start()

        threading.Thread(target=work, daemon=True).start()

    def background(self, operation):
        def run():
            try:
                self.events.result.emit(dict(value=operation()))
            except Exception as error:
                logging.exception("Background action failed")
                self.events.result.emit(dict(error=str(error)))

        threading.Thread(target=run, daemon=True).start()

    def _discovery_signature(self, settings, interfaces):
        return (settings['name'], tuple(sorted((row['ip'], str(row['network']), row.get('name', ''), row.get('kind', '')) for row in interfaces)))

    def _maintain_discovery(self):
        while not self._maintenance_stop.wait(5):
            try:
                settings, rows = self.settings.read(), lan_interfaces()
                signature = self._discovery_signature(settings, rows)
                current = self.discovery
                if current and not current.closed:
                    active = self._discovery_signature(current.settings, current.interfaces)
                    if active == signature:
                        continue
                if signature == self._last_discovery_attempt and time.monotonic() - self._last_discovery_at < 15:
                    continue
                self._last_discovery_attempt, self._last_discovery_at = signature, time.monotonic()
                self.refresh_discovery(automatic=True)
            except Exception:
                logging.exception('Automatic discovery maintenance failed')

    def refresh_discovery(self, automatic=False):
        if not self.transfers:
            raise RuntimeError("App transfer service is not ready. Check Overview for the error.")
        with self._discovery_lock:
            if self._discovery_refreshing or self._closing:
                return
            self._discovery_refreshing = True

        def rebuild():
            try:
                with self._discovery_lock:
                    if self._closing:
                        return
                    previous, self.discovery = self.discovery, None
                    self.peers.clear_discovered()
                    if previous:
                        try:
                            previous.close()
                        except Exception:
                            logging.exception('Could not unregister the old discovery advertisement')
                    self.discovery = Discovery(self.settings.read(), self.transfers.port, self.peers)
                    parts = [part for part in self.status.split(" | ") if not part.startswith("Discovery ")]
                    self.status = " | ".join(parts + ["Discovery ready: " + ", ".join(self.discovery.addresses)])
                return {"discovery_refreshed": True}
            except Exception as error:
                parts = [part for part in self.status.split(" | ") if not part.startswith("Discovery ")]
                self.status = " | ".join(parts + ["Discovery unavailable: " + str(error)])
                raise
            finally:
                with self._discovery_lock:
                    self._discovery_refreshing = False
        if automatic:
            def run():
                try:
                    rebuild()
                except Exception:
                    logging.exception('Discovery will retry when the network is available')
            threading.Thread(target=run, daemon=True).start()
        else:
            self.background(rebuild)

    def close(self):
        self._closing = True
        self._maintenance_stop.set()
        for request in list(self.pending):
            request["done"].set()
        with self._discovery_lock:
            if self.discovery:
                try:
                    self.discovery.close()
                except Exception:
                    logging.exception('Discovery shutdown failed')
        if self.transfers:
            self.transfers.close()
        if self._presence:
            self._presence.close()
        self.browser.close()
        logging.info("LANShare shutdown")
