"""One desktop instance per runtime directory, with local window activation."""

import hashlib
import os
import time
from pathlib import Path

from PySide6.QtCore import QObject, QLockFile, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket


class SingleInstance(QObject):
    activation_requested = Signal()

    def __init__(self, root):
        super().__init__()
        root = Path(root).resolve()
        root.mkdir(parents=True, exist_ok=True)
        key = os.path.normcase(str(root)).encode("utf-8")
        self.name = "FileBridge-" + hashlib.sha256(key).hexdigest()[:32]
        self.lock = QLockFile(str(root / "filebridge.lock"))
        # A running application must never lose its lock just because it is old.
        self.lock.setStaleLockTime(0)
        self.server = QLocalServer(self)
        self.server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self.server.newConnection.connect(self._connected)
        self.clients = set()
        self.pending_activation = False
        self.window = None
        self.activation_requested.connect(self._activate)

    def acquire_or_notify(self):
        """Return True only for the owner; duplicates signal it and return False."""
        if not self.lock.tryLock(0):
            if self.lock.error() != QLockFile.LockError.LockFailedError:
                raise RuntimeError("Could not create the FileBridge startup lock.")
            # The owner may still be starting its local listener. Never start a
            # second set of services if activation fails or startup is slow.
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline:
                client = QLocalSocket()
                client.connectToServer(self.name)
                if client.waitForConnected(100):
                    queued = client.write(b"activate\n")
                    client.flush()
                    if client.bytesToWrite():
                        client.waitForBytesWritten(500)
                    # A fast owner can read and disconnect before the wait.
                    # Check the remaining buffer, rather than the wait result.
                    sent = queued == len(b"activate\n") and client.bytesToWrite() == 0
                    client.disconnectFromServer()
                    if sent:
                        return False
                client.abort()
                time.sleep(0.05)
            raise RuntimeError(
                "FileBridge is already running but is not responding yet. "
                "Wait a moment and open it again."
            )
        if not self.server.listen(self.name):
            # Only the lock owner can remove an endpoint left by a crashed app.
            QLocalServer.removeServer(self.name)
            if not self.server.listen(self.name):
                self.lock.unlock()
                raise RuntimeError("Could not start FileBridge's local activation service.")
        return True

    def _connected(self):
        while self.server.hasPendingConnections():
            client = self.server.nextPendingConnection()
            self.clients.add(client)
            client.readyRead.connect(lambda c=client: self._read(c))
            client.disconnected.connect(lambda c=client: self._discard(c))
            self._read(client)

    def _read(self, client):
        if client.bytesAvailable() > 64:
            client.abort()
            return
        if client.canReadLine():
            if bytes(client.readLine(65)) == b"activate\n":
                self.activation_requested.emit()
            client.disconnectFromServer()

    def _discard(self, client):
        self.clients.discard(client)
        client.deleteLater()

    def set_window(self, window):
        self.window = window
        if self.pending_activation:
            self._activate()

    def _activate(self):
        if self.window is None:
            self.pending_activation = True
            return
        self.pending_activation = False
        if self.window.isMinimized():
            self.window.showNormal()
        else:
            self.window.show()
        self.window.raise_()
        self.window.activateWindow()

    def close(self):
        for client in list(self.clients):
            client.abort()
        self.server.close()
        self.lock.unlock()
