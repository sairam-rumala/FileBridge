"""TLS transfers, cancellation and saved-location reporting."""

import logging
import socket
import threading
import time
import uuid
from contextlib import ExitStack

from app.config import PORT, TIMEOUT
from core.manifests import folder_name as validate_folder_name
from core.protocol import receive
from core.receiver import receive_files
from core.security import client_context
from core.sender import send_files
from core.presence import MAGIC, serve_presence
from core import folder_archive as folders


class TransferManager:
    def __init__(
        self,
        identity,
        settings,
        devices,
        history,
        confirm,
        approve,
        emit,
        port=PORT,
        ask=None,
    ):
        self.identity = identity
        self.settings = settings
        self.devices = devices
        self.history = history
        self.confirm = confirm
        self.approve = approve
        self.ask = ask
        self.emit = emit

        self.lock = threading.RLock()
        self.active = {}
        self.slots = threading.BoundedSemaphore(4)
        self.arrivals = threading.BoundedSemaphore(8)
        self.pending_connections = set()
        self.stopping = threading.Event()

        self.listener = socket.socket()
        self.listener.setsockopt(
            socket.SOL_SOCKET,
            socket.SO_REUSEADDR,
            1,
        )
        self.listener.bind(("0.0.0.0", port))
        self.port = self.listener.getsockname()[1]
        self.listener.listen(8)
        self.listener.settimeout(0.5)

        self.thread = threading.Thread(
            target=self._listen,
            daemon=True,
        )
        self.thread.start()

    def _listen(self):
        while not self.stopping.is_set():
            try:
                sock, address = self.listener.accept()
            except socket.timeout:
                continue
            except OSError:
                break

            if not self.arrivals.acquire(False):
                sock.close()
                continue
            with self.lock:
                self.pending_connections.add(sock)
            try:
                threading.Thread(target=self._accept_connection, args=(sock, address), daemon=True).start()
            except Exception:
                with self.lock:
                    self.pending_connections.discard(sock)
                self.arrivals.release()
                sock.close()

    def _accept_connection(self, sock, address):
        transfer = False
        try:
            sock.settimeout(2)
            first = sock.recv(1, socket.MSG_PEEK)
            if self.stopping.is_set() or not first:
                return
            if first == MAGIC[:1]:
                serve_presence(sock, self.settings.read(), self.port)
            else:
                transfer = self.slots.acquire(False)
        except (OSError, ValueError, ConnectionError):
            pass
        finally:
            with self.lock:
                self.pending_connections.discard(sock)
            self.arrivals.release()
            if not transfer:
                sock.close()
        if transfer:
            self._run(False, sock, address, None)

    def send(self, peer, paths, folder_name=None):
        folder_name = validate_folder_name(folder_name)
        if not self.slots.acquire(False):
            raise RuntimeError(
                "Four transfers are already active"
            )

        transfer_id = uuid.uuid4().hex
        with self.lock:
            self.active[transfer_id] = [threading.Event(), None]
        try:
            threading.Thread(
                target=self._run,
                args=(True, None, peer, list(paths), transfer_id, folder_name),
                daemon=True,
            ).start()
        except Exception:
            with self.lock:
                self.active.pop(transfer_id, None)
            self.slots.release()
            raise
        return transfer_id

    def _run(self, outgoing, sock, peer, paths, transfer_id=None, folder_name=None):
        transfer_id = transfer_id or uuid.uuid4().hex
        with self.lock:
            cancelled = self.active.get(transfer_id, [threading.Event()])[0]

        state = {
            "id": transfer_id,
            "direction": (
                "sent" if outgoing else "received"
            ),
            "peer": str(peer),
            "method": "App-to-App",
            "status": "Connecting",
            "bytes": 0,
            "total": 0,
            "speed": 0,
            "files": [],
            "folder_name": folder_name,
        }

        started = time.monotonic()
        preparation = ExitStack()
        archive = None
        transport_total = None

        with self.lock:
            self.active[transfer_id] = [
                cancelled,
                sock,
            ]

        last_progress = [0.]
        def progress(count):
            if cancelled.is_set():
                raise InterruptedError('Cancelled')
            now = time.monotonic()
            if last_progress[0] and now - last_progress[0] < .1 and count != state['total']:
                return
            last_progress[0] = now
            state.update(
                bytes=count,
                speed=count / max(
                    time.monotonic() - started,
                    0.001,
                ),
                status="Transferring",
            )
            self.emit(dict(state))

        last_phase_update = [0., None]
        def phase(status, count, total, listing=None):
            changed = last_phase_update[1] != status
            if not changed and count != total and time.monotonic() - last_phase_update[0] < .1:
                return
            state.update(status=status, bytes=count, total=total, speed=0)
            if listing is not None:
                state['files'] = [item['path'] for item in listing]
                state['content_total'] = sum(item['size'] for item in listing)
            last_phase_update[:] = [time.monotonic(), status]
            self.emit(dict(state))

        try:
            if self.stopping.is_set():
                cancelled.set()
            if cancelled.is_set():
                raise InterruptedError('Application is closing')
            self.emit(dict(state))

            if outgoing:
                state["status"] = "Preparing files"
                self.emit(dict(state))
                entries, sources, archive = preparation.enter_context(folders.prepare(paths, cancelled, phase))
                if cancelled.is_set():
                    raise InterruptedError('Cancelled')

                state.update(
                    files=[
                        item["path"]
                        for item in entries
                    ],
                    total=sum(
                        item["size"]
                        for item in entries
                    ),
                    status="Files prepared",
                )
                if archive:
                    state['transport'] = folders.FORMAT
                    state['content_total'] = sum(item['size'] for item in entries)
                    state['total'] = folders.wire_size(entries, archive.metadata())
                    state['bytes'] = 0
                    transport_total = state['total']
                self.emit(dict(state))

                connection_options = {"timeout": 10}
                if peer.get("source_ip"):
                    connection_options["source_address"] = (peer["source_ip"], 0)
                sock = socket.create_connection(
                    (peer["ip"], peer["port"]),
                    **connection_options,
                )
                sock.settimeout(TIMEOUT)

                sock = client_context().wrap_socket(
                    sock,
                    server_hostname=None,
                    do_handshake_on_connect=False,
                )

            else:
                sock.settimeout(TIMEOUT)
                sock = self.identity.context.wrap_socket(
                    sock,
                    server_side=True,
                    do_handshake_on_connect=False,
                )

            with self.lock:
                self.active[transfer_id][1] = sock

            if cancelled.is_set():
                raise InterruptedError("Cancelled")
            sock.do_handshake()

            settings = self.settings.read()

            remote = self.identity.handshake(
                sock,
                settings,
                self.devices,
                (lambda name, ident, fp: self.ask('pair', cancelled=cancelled,
                    name=name, ident=ident, fingerprint=fp)) if self.ask else self.confirm,
                client=outgoing,
            )

            state["peer"] = remote["name"]
            state["status"] = "Waiting for approval"
            self.emit(dict(state))

            if outgoing:
                completed = send_files(
                    sock,
                    entries,
                    sources,
                    cancelled,
                    progress,
                    folder_name=folder_name,
                    folder_archive=archive,
                    phase=phase,
                )
                actual_name = completed.get("folder_name")
                state["folder_name"] = actual_name if isinstance(actual_name, str) and len(actual_name) <= 120 else folder_name

            else:
                offer = receive(sock, {"OFFER"})
                state["folder_name"] = validate_folder_name(offer.get("folder_name"))
                entries = offer["files"]
                descriptor = folders.validate_offer(offer, entries)

                state.update(
                    files=[
                        item["path"]
                        for item in entries
                    ],
                    total=sum(
                        item["size"]
                        for item in entries
                    ),
                )
                if descriptor:
                    state['transport'] = folders.FORMAT
                    state['content_total'] = sum(item['size'] for item in entries)
                    state['total'] = folders.wire_size(entries, descriptor)
                    transport_total = state['total']

                target = receive_files(
                    sock,
                    offer,
                    settings["download"],
                    lambda items: self.ask('incoming', cancelled=cancelled, peer=remote,
                        items=items, folder_name=getattr(items, 'folder_name', None))
                        if self.ask else self.approve(remote, items),
                    cancelled,
                    progress,
                    phase=phase,
                )

                state["saved_path"] = str(
                    target.resolve()
                )
                state["folder_name"] = target.name

            if transport_total is not None:
                state.update(total=transport_total, bytes=transport_total, speed=0)
            state["status"] = "Completed"

        except Exception as error:
            state["status"] = (
                "Cancelled"
                if cancelled.is_set()
                else "Failed: " + str(error)
            )

            logging.exception(
                "Transfer %s failed",
                transfer_id,
            )

        finally:
            if sock:
                sock.close()
            try:
                preparation.close()
            except OSError:
                logging.exception('Could not remove a temporary outgoing folder archive')

            with self.lock:
                self.active.pop(
                    transfer_id,
                    None,
                )

            try:
                self.history.record(**state)
            except Exception:
                logging.exception(
                    "Could not save transfer history"
                )

            try:
                self.emit(dict(state))
            finally:
                self.slots.release()

    def cancel(self, transfer_id):
        with self.lock:
            item = self.active.get(transfer_id)

            if item:
                item[0].set()

                if item[1]:
                    try:
                        item[1].shutdown(
                            socket.SHUT_RDWR
                        )
                    except OSError:
                        logging.debug(
                            "Socket already closed"
                        )

    def close(self):
        self.stopping.set()
        self.listener.close()
        with self.lock:
            for sock in list(self.pending_connections):
                sock.close()

        for key in list(self.active):
            self.cancel(key)

        self.thread.join(timeout=2)
