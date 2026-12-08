"""Qt control state, asynchronous preflight, recovery and address changes."""
import threading
import time
import subprocess
from types import SimpleNamespace

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from browser_share.server import BrowserServer
from storage.history_manager import HistoryManager
from ui import share_link_dialog


def wait(qapp, condition, timeout=6):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        qapp.processEvents()
        if condition():
            return
        time.sleep(0.01)
    raise AssertionError("Timed out waiting for browser-sharing UI")


@pytest.fixture
def panel(qapp, tmp_path, monkeypatch):
    rows = [("Ethernet", "192.168.0.54")]
    monkeypatch.setattr(share_link_dialog, "available_networks", lambda: list(rows))
    monkeypatch.setattr(share_link_dialog, "inspect_network", lambda *_: dict(state="ready", message="Local check passed; verify on the receiving device."))
    server = BrowserServer(HistoryManager(tmp_path), port=0)
    server.start()
    monkeypatch.setattr(server, "check_health", lambda *_: True)
    widget = share_link_dialog.SharePanel(SimpleNamespace(browser=server))
    widget.network.setCurrentIndex(0)
    path = tmp_path / "hello.txt"
    path.write_text("hello")
    widget.picker.add([str(path)])
    try:
        yield widget, server, rows
    finally:
        widget._health_timer.stop()
        widget.close()
        server.close()
        widget.deleteLater()
        qapp.processEvents()


def create(qapp, widget):
    widget.create()
    wait(qapp, lambda: bool(widget.token) and widget.copy.isEnabled())


def test_hidden_browser_page_pauses_polling_but_keeps_downloads_running(qapp,panel,monkeypatch):
    import httpx
    widget,server,_=panel
    widget.show();qapp.processEvents();create(qapp,widget)
    wait(qapp,lambda:not widget._access_checking)
    assert widget._health_timer.isActive()
    widget.hide();qapp.processEvents()
    assert not widget._health_timer.isActive()
    scans=[];original=share_link_dialog.available_networks
    monkeypatch.setattr(share_link_dialog,'available_networks',lambda:(scans.append(True),original())[1])
    QTest.qWait(1100)
    assert not scans
    with httpx.Client(trust_env=False) as client:
        response=client.get(f'http://127.0.0.1:{server.port}/share/{widget.token}/download')
    assert response.status_code==200 and server.download_completed(widget.token)
    widget.show();qapp.processEvents()
    assert scans and widget._health_timer.isActive() and not widget.picker.paths


def test_create_waits_for_preflight_and_prevents_duplicate_submits(qapp, panel, monkeypatch):
    widget, server, _ = panel
    release = threading.Event()
    entered = threading.Event()
    def inspect(*_):
        entered.set()
        release.wait(3)
        return dict(state="ready", message="Checked")
    monkeypatch.setattr(share_link_dialog, "inspect_network", inspect)
    widget.create()
    assert entered.wait(1)
    widget.create()
    assert not widget.create_button.isEnabled()
    assert widget.token is None
    assert not server.sessions
    release.set()
    wait(qapp, lambda: bool(widget.token))
    assert len(server.sessions) == 1
    assert widget.copy.isEnabled()
    assert widget.reveal_button.isEnabled()


def test_received_name_is_snapshotted_before_network_preflight(qapp, panel, monkeypatch):
    widget, server, _ = panel
    release, entered = threading.Event(), threading.Event()
    def inspect(*_):
        entered.set()
        release.wait(3)
        return dict(state='ready', message='Checked')
    monkeypatch.setattr(share_link_dialog, 'inspect_network', inspect)
    widget.picker.folder_name.setText('Office Backup')
    widget.create()
    assert entered.wait(1)
    widget.picker.folder_name.setText('Next transfer')
    release.set()
    wait(qapp, lambda: bool(widget.token))
    assert server.sessions[widget.token]['folder_name'] == 'Office Backup'


def test_blocked_firewall_prevents_link_creation_without_changing_settings(qapp, panel, monkeypatch):
    widget, server, _ = panel
    monkeypatch.setattr(share_link_dialog, "inspect_network", lambda *_: dict(state="blocked", message="Windows blocks this executable."))
    widget.create()
    wait(qapp, lambda: widget._pending_create is None and not widget._access_checking)
    assert not server.sessions
    assert widget.token is None
    assert "Windows blocks" in widget.service_status.text()
    assert not widget.copy.isEnabled()


def test_windows_timeout_still_creates_downloadable_link_without_layout_explosion(qapp, panel, monkeypatch):
    import httpx
    import io
    import zipfile
    widget, server, _ = panel
    def timeout(*_):
        raise subprocess.TimeoutExpired(['powershell.exe', '-EncodedCommand', 'A'*8000],25)
    monkeypatch.setattr(share_link_dialog,'inspect_network',timeout)
    create(qapp,widget)
    assert widget._access['state']=='unverified'
    assert widget.reveal_button.isEnabled()
    assert widget.service_status.isHidden() is False
    assert 'EncodedCommand' not in widget.service_status.text()
    assert 'A'*40 not in widget.service_status.text()
    assert len(widget.service_status.text()) < 300
    assert widget.service_status.minimumWidth()==0
    with httpx.Client(trust_env=False) as client:
        response=client.get(f'http://127.0.0.1:{server.port}/share/{widget.token}/download')
    assert response.status_code==200
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        assert archive.read('hello.txt')==b'hello'


def test_timeout_during_server_health_does_not_publish_link(qapp,panel,monkeypatch):
    widget,server,_=panel
    def fail(*_):
        raise subprocess.TimeoutExpired(['powershell.exe','-EncodedCommand','A'*8000],25)
    monkeypatch.setattr(server,'check_health',fail)
    widget.create()
    wait(qapp,lambda:widget._pending_create is None and not widget._access_checking)
    assert not server.sessions and widget.token is None
    assert widget._access['state']=='server'
    assert 'EncodedCommand' not in widget.service_status.text()


def test_recent_access_result_is_reused_but_health_is_checked_before_creation(qapp,panel,monkeypatch):
    widget,server,_=panel
    create(qapp,widget)
    inspected=[]
    healthy=[]
    monkeypatch.setattr(server,'check_health',lambda *args:healthy.append(args) or True)
    monkeypatch.setattr(share_link_dialog,'inspect_network',lambda *_:inspected.append(True))
    widget.create()
    wait(qapp,lambda:not widget._create_busy)
    assert not inspected and widget.token and widget.copy.isEnabled()
    assert healthy


def test_timeout_does_not_forget_a_previously_confirmed_firewall_block(qapp,panel,monkeypatch):
    widget,server,_=panel
    monkeypatch.setattr(share_link_dialog,'inspect_network',lambda *_:dict(state='blocked',message='Windows blocks this executable.'))
    widget.create()
    wait(qapp,lambda:widget._pending_create is None and not widget._access_checking)
    assert widget._access['state']=='blocked'
    def timeout(*_):
        raise subprocess.TimeoutExpired(['powershell.exe','-EncodedCommand','A'*8000],25)
    monkeypatch.setattr(share_link_dialog,'inspect_network',timeout)
    widget.create()
    wait(qapp,lambda:widget._pending_create is None and not widget._access_checking)
    assert not server.sessions and widget.token is None
    assert widget._access['state']=='blocked'
    assert 'Windows blocks' in widget.service_status.text()


def test_existing_unverified_link_stays_usable_during_background_inspection(qapp,panel,monkeypatch):
    widget,server,_=panel
    monkeypatch.setattr(share_link_dialog,'inspect_network',lambda *_:share_link_dialog.unverified_access())
    create(qapp,widget)
    entered,release=threading.Event(),threading.Event()
    def inspect(*_):
        entered.set();release.wait(3)
        return dict(state='ready',message='Checked')
    monkeypatch.setattr(share_link_dialog,'inspect_network',inspect)
    widget._schedule_access_check(force=True)
    assert entered.wait(1)
    widget.refresh_status()
    assert widget.copy.isEnabled() and widget.reveal_button.isEnabled()
    release.set()
    wait(qapp,lambda:not widget._access_checking)
    assert widget._access['state']=='ready'


@pytest.mark.parametrize('previous,expected',[('needs_rule','unverified'),('blocked','blocked'),('profile','profile')])
def test_successful_explicit_repair_only_clears_the_rule_it_created(qapp,panel,monkeypatch,previous,expected):
    widget,server,_=panel
    address=widget.network.currentData()
    widget._store_access(address,dict(state=previous,message='Earlier finding'))
    monkeypatch.setattr(share_link_dialog.QMessageBox,'warning',lambda *_:None)
    widget._network_finished(dict(phase='repair',address=address,port=server.port,value=share_link_dialog.unverified_access()))
    assert widget._access['state']==expected


def test_server_loss_preserves_share_and_recovers_controls(qapp, panel):
    widget, server, _ = panel
    create(qapp, widget)
    token, url = widget.token, widget.url.text()
    server.server.should_exit = True
    server.thread.join(timeout=5)
    widget.refresh_status()
    assert widget.token == token
    assert not widget.copy.isEnabled()
    assert not widget.reveal_button.isEnabled()
    assert not widget.create_button.isEnabled()
    assert widget.retry_button.isEnabled()
    server._next_retry = 0
    server._supervise()
    widget.refresh_status()
    wait(qapp, lambda: widget.copy.isEnabled())
    assert widget.token == token
    assert widget.url.text() == url


def test_ip_change_on_same_adapter_updates_url_and_qr(qapp, panel):
    widget, server, rows = panel
    create(qapp, widget)
    token = widget.token
    rows[:] = [("Ethernet", "192.168.0.99")]
    widget.refresh_status()
    wait(qapp, lambda: widget.copy.isEnabled())
    assert widget.token == token
    assert widget.url.text().startswith("http://192.168.0.99:")
    assert widget.qr._url == widget.url.text()
    assert "updated link" in widget.service_status.text()


def test_expiry_clears_controls_with_explanation(qapp, panel):
    widget, server, _ = panel
    create(qapp, widget)
    server.sessions[widget.token]["expires"] = time.time() - 1
    widget.refresh_status()
    assert widget.token is None
    assert not widget.copy.isEnabled()
    assert not widget.reveal_button.isEnabled()
    assert "expired" in widget.service_status.text()


def test_old_network_check_cannot_create_share_on_a_new_selection(qapp, panel, monkeypatch):
    widget, server, rows = panel
    release = threading.Event()
    def inspect(*_):
        release.wait(3)
        return dict(state="ready", message="Checked")
    monkeypatch.setattr(share_link_dialog, "inspect_network", inspect)
    widget.create()
    rows[:] = [("Ethernet", "192.168.0.99")]
    widget.refresh_networks()
    release.set()
    wait(qapp, lambda: widget._pending_create is None)
    assert widget.token is None
    assert not server.sessions


def test_retry_button_recovers_the_service(qapp, panel):
    widget, server, _ = panel
    server.server.should_exit = True
    server.thread.join(timeout=5)
    widget.refresh_status()
    QTest.mouseClick(widget.retry_button, Qt.LeftButton)
    wait(qapp, lambda: server.snapshot()["running"] and not widget._retry_active)
    assert widget.create_button.isEnabled()
    assert not widget.retry_button.isEnabled()


def test_browser_network_picker_excludes_wsl_but_keeps_hotspot(monkeypatch):
    monkeypatch.setattr(share_link_dialog, "lan_interfaces", lambda: [
        dict(name="WSL", ip="172.30.32.1", virtual=True, hotspot=False),
        dict(name="Ethernet", ip="192.168.0.54", virtual=False, hotspot=False),
        dict(name="Hotspot", ip="192.168.137.1", virtual=True, hotspot=True),
    ])
    assert share_link_dialog.available_networks() == [("Ethernet", "192.168.0.54"), ("Hotspot", "192.168.137.1")]


def test_browser_files_clear_after_download_not_link_creation(qapp, panel):
    import httpx
    widget, server, _ = panel
    original = list(widget.picker.paths)
    create(qapp, widget)
    token = widget.token
    assert widget.picker.paths == original
    with httpx.Client(trust_env=False) as client:
        assert client.get(f"http://127.0.0.1:{server.port}/share/{token}/download").status_code == 200
    widget.refresh_status()
    assert widget.picker.paths == []
    assert widget.picker.count.text() == "No files selected"
    assert server.share_active(token)
    from pathlib import Path
    assert all(Path(path).exists() for path in original)


def test_browser_completion_keeps_new_and_reselected_files(qapp, panel, tmp_path):
    import httpx
    widget, server, _ = panel
    original = list(widget.picker.paths)
    create(qapp, widget)
    widget.picker.clear()
    widget.picker.add(original)
    path = tmp_path / "next.txt"
    path.write_text("next")
    widget.picker.add([str(path)])
    with httpx.Client(trust_env=False) as client:
        assert client.get(f"http://127.0.0.1:{server.port}/share/{widget.token}/download").status_code == 200
    widget.refresh_status()
    assert widget.picker.paths == original + [str(path)]


def test_stopped_browser_offer_keeps_files(qapp, panel):
    widget, server, _ = panel
    original = list(widget.picker.paths)
    create(qapp, widget)
    widget.stop()
    assert widget.picker.paths == original
