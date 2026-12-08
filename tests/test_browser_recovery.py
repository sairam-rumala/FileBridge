"""Real HTTP recovery, failed startup and bounded retry regressions."""
import io
import socket
import threading
import time
import zipfile

import httpx
import pytest

from browser_share.server import BrowserServer
from storage.history_manager import HistoryManager


@pytest.fixture
def browser(tmp_path):
    server = BrowserServer(HistoryManager(tmp_path), port=0)
    try:
        yield server
    finally:
        server.close()


def test_unstarted_or_closed_server_cannot_create_links(browser, tmp_path):
    path = tmp_path / "file.txt"
    path.write_text("example")
    with pytest.raises(RuntimeError):
        browser.create([path])
    browser.start()
    browser.close()
    with pytest.raises(RuntimeError):
        browser.create([path])
    with pytest.raises(RuntimeError, match="closing"):
        browser.retry()
    assert not browser.sessions


def test_port_conflict_stops_after_three_retries_and_manual_retry_recovers(browser, tmp_path):
    occupied = socket.socket()
    occupied.bind(("0.0.0.0", 0))
    occupied.listen(1)
    browser.port = occupied.getsockname()[1]
    try:
        with pytest.raises(RuntimeError, match="port"):
            browser.start()
        for _ in range(3):
            browser._next_retry = 0
            browser._supervise()
        status = browser.snapshot()
        assert status["state"] == "failed"
        assert status["attempts"] == 3
        assert not status["running"]
        browser._supervise()
        assert browser.snapshot()["attempts"] == 3
    finally:
        occupied.close()
    browser.retry()
    assert browser.snapshot()["running"]
    assert browser.check_health()


def test_recovery_preserves_same_link_archive_and_original_expiry(browser, tmp_path):
    path = tmp_path / "file.txt"
    path.write_text("kept across recovery")
    browser.start()
    token = browser.create([path])
    original = dict(browser.sessions[token])
    browser.server.should_exit = True
    browser.thread.join(timeout=5)
    assert not browser.thread.is_alive()
    with pytest.raises(RuntimeError):
        browser.create([path])
    browser._next_retry = 0
    browser._supervise()
    # The watchdog can already own the lifecycle lock; its restart is async.
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline and not browser.snapshot()["running"]:
        time.sleep(0.02)
    assert browser.snapshot()["running"]
    assert browser.sessions[token]["archive"] == original["archive"]
    assert browser.sessions[token]["expires"] == original["expires"]
    with httpx.Client(trust_env=False) as client:
        url = f"http://127.0.0.1:{browser.port}/share/{token}"
        assert client.get(url).status_code == 200
        response = client.get(url + "/download")
        assert response.status_code == 200
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            assert archive.read("file.txt") == path.read_bytes()


def test_watchdog_automatically_recovers_a_stopped_worker(browser, tmp_path):
    browser.start()
    old_thread = browser.thread
    browser.server.should_exit = True
    old_thread.join(timeout=5)
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline and browser.thread is old_thread:
        time.sleep(0.05)
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and not browser.snapshot()["running"]:
        time.sleep(0.05)
    assert browser.thread is not old_thread
    assert browser.check_health()


def test_expired_and_stopped_links_return_readable_html(browser, tmp_path):
    path = tmp_path / "file.txt"
    path.write_text("example")
    browser.start()
    token = browser.create([path], ttl=-1)
    assert not browser.share_active(token)
    with httpx.Client(trust_env=False) as client:
        for suffix in ["", "/download"]:
            response = client.get(f"http://127.0.0.1:{browser.port}/share/{token}" + suffix)
            assert response.status_code == 410
            assert response.headers["content-type"].startswith("text/html")
            assert "Ask the sender to create a new link" in response.text
    live = browser.create([path])
    browser.stop(live)
    assert not browser.share_active(live)


def test_health_checks_reject_another_instances_identity(browser):
    browser.start()
    assert browser.check_health()
    # The route retains the bound method; changing its instance identity via
    # an HTTP response stand-in exercises identity matching without LAN access.
    import http.client
    from unittest.mock import MagicMock, patch
    connection = MagicMock()
    connection.getresponse.return_value.status = 200
    connection.getresponse.return_value.read.return_value = b'{"instance":"another-app"}'
    with patch.object(http.client, "HTTPConnection", return_value=connection):
        assert not browser.check_health()


def test_cleanup_failure_does_not_remove_share_or_stop_monitor(browser, tmp_path, monkeypatch):
    path = tmp_path / "file.txt"
    path.write_text("example")
    browser.start()
    token = browser.create([path])
    browser.sessions[token]["stopped"] = True
    with monkeypatch.context() as scoped:
        scoped.setattr("browser_share.server.shutil.rmtree", lambda *_: (_ for _ in ()).throw(PermissionError("busy")))
        browser.cleanup()
        assert token in browser.sessions
        assert browser.reaper.is_alive()
    browser.cleanup()
    assert token not in browser.sessions


def test_close_during_startup_cannot_leave_a_late_server(browser, monkeypatch):
    import uvicorn
    entered = threading.Event()
    def delayed_run(server, sockets):
        entered.set()
        time.sleep(0.2)
        if not server.should_exit:
            server.started = True
        while not server.should_exit:
            time.sleep(0.01)
    monkeypatch.setattr(uvicorn.Server, "run", delayed_run)
    errors = []
    def start():
        try:
            browser.start()
        except RuntimeError as error:
            errors.append(error)
    starter = threading.Thread(target=start)
    starter.start()
    assert entered.wait(2)
    browser.close()
    starter.join(timeout=3)
    assert not starter.is_alive()
    assert not browser.thread.is_alive()
    assert browser.snapshot()["state"] == "stopped"


def test_manual_retry_can_replace_an_unhealthy_but_live_worker(browser):
    browser.start()
    old_thread = browser.thread
    browser._set_state("failed", "Browser sharing is not responding.")
    browser.retry()
    assert not old_thread.is_alive()
    assert browser.thread is not old_thread
    assert browser.snapshot()["running"]
    assert browser.check_health()


def test_three_failed_http_probes_trigger_recovery(browser, monkeypatch):
    browser.start()
    old_thread = browser.thread
    with monkeypatch.context() as scoped:
        scoped.setattr(browser, "check_health", lambda *_: False)
        for _ in range(3):
            browser._next_probe = 0
            browser._supervise()
    assert not old_thread.is_alive()
    assert browser.thread is not old_thread
    assert browser.check_health()


def test_phone_connection_invitation_is_rejected_without_a_server(browser):
    with pytest.raises(RuntimeError):
        browser.nearby.invite("192.168.0.54", "192.168.0.0/24")
