"""Expiring, bounded LAN downloads backed by immutable temporary ZIPs."""

import html
import http.client
import json
import logging
import secrets
import shutil
import socket
import tempfile
import threading
import time
import zipfile
from collections import deque
from pathlib import Path
from string import Template
from urllib.parse import quote
import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from browser_share.tokens import new_token
from browser_share.nearby import NearbyBrowsers
from core.manifests import build, folder_name as validate_folder_name
from platform_windows.paths import resource


class BrowserServer:
    def __init__(self, history, port=48733):
        self.history, self.port = history, port
        self.lock = threading.RLock()
        self.sessions = {}
        self._completed_downloads = deque(maxlen=128)
        self.app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
        self.app.get("/share/{token}")(self.page)
        self.app.get("/share/{token}/cat.gif")(self.cat)
        self.app.get("/share/{token}/download")(self.download)
        self.nearby = NearbyBrowsers(self)
        self.stopping = threading.Event()
        self.server = None
        self.thread = None
        self._socket = None
        self._lifecycle = threading.Lock()
        self._monitor_enabled = False
        self._state = "stopped"
        self._message = "Browser sharing is starting."
        self._attempts = 0
        self._next_retry = 0
        self._healthy_since = 0
        self._next_probe = 0
        self._probe_failures = 0
        self._instance = secrets.token_hex(16)
        self.app.get("/_filebridge/health")(self.health)
        self.reaper = threading.Thread(target=self._reap, daemon=True)
        self.reaper.start()

    def start(self):
        """Start once, serializing startup/retry/shutdown without touching shares."""
        with self._lifecycle:
            self._monitor_enabled = True
            self._attempts = 0
            self._start_locked()

    def retry(self):
        with self._lifecycle:
            if self.stopping.is_set():
                raise RuntimeError("FileBridge is closing.")
            if self.snapshot()["running"] and self.check_health():
                return
            self._monitor_enabled = True
            self._attempts = 0
            self._stop_worker_locked()
            self._start_locked()

    def _stop_worker_locked(self):
        if self.server:
            self.server.should_exit = True
        if self.thread and self.thread.is_alive():
            self.thread.join(timeout=2)
            if self.thread.is_alive():
                self.server.force_exit = True
                self.thread.join(timeout=1)
            if self.thread.is_alive():
                self._set_state("failed", "Browser sharing is not responding. Close and reopen FileBridge.")
                raise RuntimeError(self._message)

    def _set_state(self, state, message):
        with self.lock:
            changed = (state, message) != (self._state, self._message)
            self._state, self._message = state, message
        if changed:
            logging.info("Browser service %s: %s", state, message)

    def is_running(self):
        return bool(not self.stopping.is_set() and self.server
                    and self.server.started and not self.server.should_exit
                    and self.thread and self.thread.is_alive())

    def snapshot(self):
        with self.lock:
            running = self.is_running() and self._state == "running"
            state, message = self._state, self._message
            if state == "running" and not running:
                state, message = "recovering", "Browser sharing disconnected. Reconnecting…"
            return dict(state=state, message=message, running=running,
                        attempts=self._attempts)

    def health(self):
        return {"instance": self._instance}

    def check_health(self, address="127.0.0.1"):
        """Verify this server's HTTP response, not just an occupied TCP port."""
        connection = http.client.HTTPConnection(address, self.port, timeout=1)
        try:
            connection.request("GET", "/_filebridge/health")
            response = connection.getresponse()
            return (response.status == 200 and
                    json.loads(response.read(1024)).get("instance") == self._instance)
        except (OSError, ValueError, http.client.HTTPException):
            return False
        finally:
            connection.close()

    def require_running(self):
        if not self.snapshot()["running"]:
            raise RuntimeError(self.snapshot()["message"] + " Use Retry browser sharing.")

    def share_active(self, token):
        with self.lock:
            try:
                self._get(token)
                return True
            except HTTPException:
                return False

    def download_completed(self, token):
        """Server response completed; browser saving the ZIP is unconfirmed."""
        with self.lock:
            return token in self._completed_downloads

    def _start_locked(self):
        if self.stopping.is_set():
            raise RuntimeError("FileBridge is closing.")
        if self.is_running() and self._state == "running":
            return
        if self.thread and self.thread.is_alive():
            raise RuntimeError("Browser sharing is still stopping. Wait and retry.")
        self._set_state("starting", "Starting browser sharing…")
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            # Windows SO_REUSEADDR can permit another process to steal a port.
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            else:
                listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.bind(("0.0.0.0", self.port))
            listener.listen(128)
            listener.setblocking(False)
            self.port = listener.getsockname()[1]
        except OSError as error:
            listener.close()
            message = f"Cannot start browser sharing on port {self.port}: {error}. Close the other app using this port, then retry."
            self._set_state("recovering", message)
            self._next_retry = time.monotonic() + 1
            raise RuntimeError(message) from error
        self._socket = listener
        server = uvicorn.Server(
            uvicorn.Config(
                self.app,
                host="0.0.0.0",
                port=self.port,
                access_log=False,
                proxy_headers=False,
                # Windowed Windows builds have no stdout/stderr. Uvicorn's
                # default formatter calls stdout.isatty() and fails there.
                # Keep the application's existing rotating-file logging.
                log_config=None,
                log_level="warning",
            )
        )
        self.server = server
        failures = []

        def serve():
            try:
                server.run(sockets=[listener])
            except (Exception, SystemExit) as error:
                failures.append(str(error))
                logging.exception("Browser server stopped unexpectedly")
            finally:
                listener.close()

        self.thread = threading.Thread(target=serve, daemon=True)
        self.thread.start()
        deadline = time.monotonic() + 5
        while not server.started:
            if self.stopping.is_set() or not self.thread.is_alive() or time.monotonic() > deadline:
                server.should_exit = True
                self.thread.join(timeout=1)
                message = "Browser sharing could not start. " + (failures[0] if failures else "Use Retry browser sharing.")
                self._set_state("recovering", message)
                self._next_retry = time.monotonic() + 1
                raise RuntimeError(message)
            time.sleep(0.05)
        self._healthy_since = time.monotonic()
        self._next_probe = self._healthy_since + 5
        self._probe_failures = 0
        self._set_state("running", "Browser server connected. Keep FileBridge open.")

    def _supervise(self):
        if not self._monitor_enabled or self.stopping.is_set():
            return
        now = time.monotonic()
        if self.is_running() and self._state == "running":
            if now >= self._next_probe:
                self._next_probe = now + 5
                self._probe_failures = 0 if self.check_health() else self._probe_failures + 1
                if self._probe_failures < 3:
                    if now - self._healthy_since >= 60:
                        self._attempts = 0
                    return
            else:
                return
        if self._state == "failed" or now < self._next_retry:
            return
        if not self._lifecycle.acquire(blocking=False):
            return
        try:
            if self.stopping.is_set():
                return
            if self._attempts >= 3:
                self._set_state("failed", "Browser sharing could not reconnect after 3 attempts. "
                                "Check port/network access and use Retry browser sharing.")
                return
            self._attempts += 1
            self._set_state("recovering", f"Browser sharing disconnected. Reconnecting ({self._attempts}/3)…")
            try:
                self._stop_worker_locked()
                self._start_locked()
            except RuntimeError:
                logging.exception("Browser recovery attempt %s failed", self._attempts)
                if self._state == "failed":
                    return
                if self._attempts >= 3:
                    self._set_state("failed", f"Browser sharing could not reconnect on port {self.port} after 3 attempts. "
                                    "Close any other app using that port and use Retry browser sharing.")
                else:
                    self._next_retry = time.monotonic() + 2 ** self._attempts
        finally:
            self._lifecycle.release()

    def create(self, paths, ttl=900, folder_name=None):
        folder_name = validate_folder_name(folder_name)
        self.require_running()
        if not self.check_health():
            raise RuntimeError("Browser sharing is not responding. Wait for recovery or use Retry browser sharing.")
        entries, sources = build(paths)
        folder = Path(tempfile.mkdtemp(prefix="lanshare-share-"))
        try:
            archive = folder / ((folder_name or "LANShare") + ".zip")
            with zipfile.ZipFile(
                archive, "w", compression=zipfile.ZIP_STORED
            ) as zipped:
                for entry, source in zip(entries, sources):
                    zipped.write(source, (folder_name + "/" if folder_name else "") + entry["path"])
            sources.verify()
            token = new_token()
            with self.lock:
                self.require_running()
                if len(self.sessions) >= 4:
                    raise RuntimeError("Stop a share before creating another")
                self.sessions[token] = dict(
                    folder=folder,
                    archive=archive,
                    folder_name=folder_name,
                    entries=entries,
                    expires=time.time() + ttl,
                    downloads=0,
                    active=0,
                    stopped=False,
                )
            return token
        except Exception:
            shutil.rmtree(folder)
            raise

    def _get(self, token):
        session = self.sessions.get(token)
        if not session or session["stopped"] or time.time() >= session["expires"]:
            raise HTTPException(410, "Share expired or stopped")
        return session

    def page(self, token):
        with self.lock:
            try:
                session = self._get(token)
            except HTTPException:
                return self.expired_page()
            content = Template(
                resource("browser_share/templates/receive.html").read_text()
            ).substitute(
                files="".join(
                    "<li>" + html.escape((session.get("folder_name") + "/" if session.get("folder_name") else "") + x["path"]) + "</li>"
                    for x in session["entries"]
                ),
                size=sum(x["size"] for x in session["entries"]),
                link="/share/" + token + "/download",
                token=token,
            )
        return HTMLResponse(
            content,
            headers={"Referrer-Policy": "no-referrer", "Cache-Control": "no-store"},
        )

    @staticmethod
    def expired_page():
        return HTMLResponse(
            resource("browser_share/templates/expired.html").read_text(encoding="utf-8"),
            status_code=410,
            headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
        )

    def cat(self, token):
        with self.lock:
            self._get(token)
        return FileResponse(
            resource("assets/Cool Cat Sticker.gif"),
            media_type="image/gif",
            headers={"Cache-Control": "no-store"},
        )

    def download(self, token):
        with self.lock:
            try:
                session = self._get(token)
            except HTTPException:
                return self.expired_page()
            if session["downloads"] >= 10 or session["active"] >= 2:
                raise HTTPException(429, "Download limit reached")
            session["downloads"] += 1
            session["active"] += 1

        def stream():
            status = "Interrupted"
            try:
                with session["archive"].open("rb") as file:
                    while True:
                        with self.lock:
                            self._get(token)
                        data = file.read(256 * 1024)
                        if not data:
                            status = "Served to connection (receipt unconfirmed)"
                            break
                        yield data
            finally:
                with self.lock:
                    session["active"] -= 1
                    archive_size = session["archive"].stat().st_size if session["archive"].exists() else 0
                    if status == "Served to connection (receipt unconfirmed)" and token not in self._completed_downloads:
                        self._completed_downloads.append(token)
                try:
                    self.history.record(
                        direction="sent",
                        method="Browser",
                        peer="Browser client",
                        files=[x["path"] for x in session["entries"]],
                        total=archive_size,
                        status=status,
                    )
                except Exception:
                    logging.exception("Could not record browser download")
                if status == "Served to connection (receipt unconfirmed)":
                    if self.nearby.acknowledge_download(token):
                        self.stop(token)

        return StreamingResponse(
            stream(),
            media_type="application/zip",
            headers={
                "Content-Disposition": 'attachment; filename="LANShare.zip"' + ("; filename*=UTF-8''" + quote(session["archive"].name, safe="") if session.get("folder_name") else ""),
                "Cache-Control": "no-store",
            },
        )

    def stop(self, token):
        with self.lock:
            if token in self.sessions:
                self.sessions[token]["stopped"] = True
        self.cleanup()

    def cleanup(self):
        with self.lock:
            for token, session in list(self.sessions.items()):
                if (
                    session["stopped"] or time.time() >= session["expires"]
                ) and session["active"] == 0:
                    try:
                        shutil.rmtree(session["folder"])
                    except OSError:
                        logging.warning("Browser ZIP cleanup postponed", exc_info=True)
                        continue
                    del self.sessions[token]

    def _reap(self):
        while not self.stopping.wait(1):
            try:
                self.cleanup()
                self._supervise()
            except Exception:
                logging.exception("Browser maintenance failed; retrying on next check")

    def close(self):
        self.stopping.set()
        self._monitor_enabled = False
        for token in list(self.sessions):
            self.stop(token)
        with self._lifecycle:
            if self.server:
                self.server.should_exit = True
            if self.thread:
                self.thread.join(timeout=3)
                if self.thread.is_alive():
                    self.server.force_exit = True
                    self.thread.join(timeout=2)
            if self._socket:
                self._socket.close()
            self._set_state("stopped", "Browser sharing stopped.")
        if self.reaper is not threading.current_thread():
            self.reaper.join(timeout=2)
        self.cleanup()
