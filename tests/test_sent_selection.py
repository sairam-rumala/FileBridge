"""Successful sends consume submitted selections, never disk files/new choices."""
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.events import Events
from core.peer_manager import PeerManager
from core.security import Identity
from core.transfer_manager import TransferManager
from storage.device_manager import DeviceManager
from storage.history_manager import HistoryManager
from storage.settings_manager import SettingsManager
from ui.main_window import MainWindow


@pytest.fixture
def window(qapp, tmp_path, monkeypatch):
    submitted = []
    def send(peer, paths):
        transfer_id = f"send-{len(submitted)}"
        submitted.append((transfer_id, list(paths)))
        return transfer_id
    browser = SimpleNamespace(
        port=48733, sessions={},
        snapshot=lambda: dict(state="stopped", running=False, message="Browser disabled in selection test"),
        download_completed=lambda token: False, share_active=lambda token: True,
    )
    app = SimpleNamespace(
        events=Events(), settings=SettingsManager(tmp_path), history=HistoryManager(tmp_path),
        identity=SimpleNamespace(fingerprint="a"*64), peers=PeerManager(),
        status="Test services", transfers=SimpleNamespace(send=send), browser=browser,
        start=lambda: None, close=lambda: None,
    )
    widget = MainWindow(app)
    widget.timer.stop()
    widget.share._health_timer.stop()
    monkeypatch.setattr(widget.devices, "selected", lambda: dict(ip="127.0.0.1", port=48732))
    widget.submitted = submitted
    try:
        yield widget
    finally:
        widget.close()
        widget.deleteLater()
        qapp.processEvents()


def add_file(window, tmp_path, name="sent.txt"):
    path = tmp_path / name
    path.write_text("test payload")
    window.picker.add([str(path)])
    return str(path)


def test_hidden_browser_download_selection_is_consumed_by_global_refresh(window,tmp_path):
    path=tmp_path/'browser-sent.txt';path.write_text('payload')
    window.share.picker.add([str(path)])
    window.share._shared_selection=window.share.picker.snapshot_selection()
    window.share.token='completed-browser-share'
    window.app.browser.download_completed=lambda _:True
    window.navigate(4)
    window.refresh()
    assert not window.share.picker.paths and path.exists()


def test_navigation_uses_cached_adapters_while_system_scan_is_blocked(window,qapp,monkeypatch):
    from ui import main_window
    from PySide6.QtCore import QTimer
    entered,release=threading.Event(),threading.Event()
    deadline=time.monotonic()+5
    while window._refreshing and time.monotonic()<deadline:qapp.processEvents()
    assert not window._refreshing
    def slow_scan():entered.set();release.wait(4);return []
    monkeypatch.setattr(main_window,'lan_interfaces',slow_scan)
    try:
        window.show();qapp.processEvents();window.refresh();assert entered.wait(1)
        for page in (3,4,5,3,4):
            window.nav_buttons[page].click()
            assert window.pages.currentIndex()==page
        tick=[];QTimer.singleShot(0,lambda:tick.append(True));qapp.processEvents()
        assert tick and not release.is_set()
    finally:release.set()


def finish(qapp, window, transfer_id, status="Completed"):
    window.app.events.transfer.emit(dict(
        id=transfer_id, direction="sent", method="App-to-App", peer="Receiver",
        status=status, files=["sent.txt"], bytes=1, total=1, speed=0,
    ))
    qapp.processEvents()


def test_success_clears_selection_and_keeps_disk_files(qapp, window, tmp_path):
    path = add_file(window, tmp_path)
    window.send()
    assert window.picker.paths == [path]
    finish(qapp, window, window.submitted[0][0])
    assert window.picker.paths == []
    assert window.picker.list.count() == 0
    assert window.picker.count.text() == "No files selected"
    assert Path(path).exists()


def test_custom_received_name_is_sent_without_renaming_sources(qapp, window, tmp_path):
    path = add_file(window, tmp_path)
    calls = []
    def send(peer, paths, folder_name=None):
        calls.append((paths, folder_name))
        return 'named-transfer'
    window.app.transfers.send = send
    window.picker.folder_name.setText('Office Backup')
    window.send()
    assert calls == [([path], 'Office Backup')]
    assert Path(path).is_file()
    assert window._sent_selections['named-transfer']


def test_invalid_received_name_keeps_selection_and_does_not_send(qapp, window, tmp_path, monkeypatch):
    path = add_file(window, tmp_path)
    errors = []
    monkeypatch.setattr('ui.main_window.QMessageBox.warning', lambda *args: errors.append(args[-1]))
    window.picker.folder_name.setText('../escape')
    window.send()
    assert errors and not window.submitted
    assert window.picker.paths == [path]


@pytest.mark.parametrize("status", ["Cancelled", "Failed: Receiver declined", "Failed: Connection lost"])
def test_unsuccessful_transfer_keeps_selection(qapp, window, tmp_path, status):
    path = add_file(window, tmp_path)
    window.send()
    finish(qapp, window, window.submitted[0][0], status)
    assert window.picker.paths == [path]
    assert not window._sent_selections


def test_files_added_during_transfer_stay_for_next_send(qapp, window, tmp_path):
    old = add_file(window, tmp_path)
    window.send()
    new = add_file(window, tmp_path, "next.txt")
    assert window.submitted[0][1] == [old]
    finish(qapp, window, window.submitted[0][0])
    assert window.picker.paths == [new]


def test_reselected_same_file_is_not_removed_by_old_completion(qapp, window, tmp_path):
    path = add_file(window, tmp_path)
    window.send()
    window.picker.clear()
    window.picker.add([path])
    finish(qapp, window, window.submitted[0][0])
    assert window.picker.paths == [path]


def test_repeated_or_incoming_completion_does_not_clear_new_selection(qapp, window, tmp_path):
    path = add_file(window, tmp_path)
    window.send()
    ident = window.submitted[0][0]
    window.sent_transfer_finished(dict(id=ident, direction="received", status="Completed"))
    assert window.picker.paths == [path]
    finish(qapp, window, ident)
    window.picker.add([path])
    finish(qapp, window, ident)
    assert window.picker.paths == [path]


def test_concurrent_sends_do_not_clear_a_later_reselection(qapp, window, tmp_path):
    path = add_file(window, tmp_path)
    window.send()
    window.send()
    finish(qapp, window, window.submitted[0][0])
    assert window.picker.paths == []
    window.picker.add([path])
    finish(qapp, window, window.submitted[1][0])
    assert window.picker.paths == [path]


def test_phone_offer_keeps_files_until_download_completes(qapp, window, tmp_path, monkeypatch):
    path = add_file(window, tmp_path)
    done = set()
    window.app.browser.download_completed = lambda token: token in done
    monkeypatch.setattr(window.devices, "selected", lambda: dict(receiver_kind="browser"))
    class PhoneDialog:
        token = "phone-offer"
        def __init__(self, parent, browser, peer, paths):
            assert paths == [path]
        def exec(self):
            pass
    monkeypatch.setattr("ui.main_window.PhoneSendDialog", PhoneDialog)
    window.send()
    assert window.picker.paths == [path]
    done.add("phone-offer")
    window._clear_browser_selections()
    assert window.picker.paths == []


def test_phone_download_finishing_before_dialog_closes_is_not_missed(qapp, window, tmp_path, monkeypatch):
    old = add_file(window, tmp_path)
    next_path = str(tmp_path / "next.txt")
    Path(next_path).write_text("next")
    window.app.browser.download_completed = lambda token: True
    window.app.browser.share_active = lambda token: False
    monkeypatch.setattr(window.devices, "selected", lambda: dict(receiver_kind="browser"))
    class PhoneDialog:
        token = "already-served"
        def __init__(self, parent, browser, peer, paths):
            assert paths == [old]
        def exec(self):
            window.picker.add([next_path])
    monkeypatch.setattr("ui.main_window.PhoneSendDialog", PhoneDialog)
    window.send()
    assert window.picker.paths == [next_path]
    assert not window._browser_selections


def test_real_tls_success_clears_only_the_submitted_selection(qapp, window, tmp_path, monkeypatch):
    sender_root, receiver_root = tmp_path / "sender", tmp_path / "receiver"
    receiver_settings = SettingsManager(receiver_root)
    receiver_settings.update(lambda values: values.update(download=str(receiver_root / "received")))
    receiver_history = HistoryManager(receiver_root)
    approval_entered, approve = threading.Event(), threading.Event()
    def receiver_approve(*_):
        approval_entered.set()
        return approve.wait(5)
    receiver = TransferManager(
        Identity(receiver_root, receiver_settings.read()["device_id"]), receiver_settings,
        DeviceManager(receiver_root), receiver_history, lambda *_: True,
        receiver_approve, lambda state: None, port=0,
    )
    sender = TransferManager(
        Identity(sender_root, window.app.settings.read()["device_id"]), window.app.settings,
        DeviceManager(sender_root), window.app.history, lambda *_: True, lambda *_: True,
        window.app.events.transfer.emit, port=0,
    )
    window.app.transfers = sender
    monkeypatch.setattr(window.devices, "selected", lambda: dict(ip="127.0.0.1", port=receiver.port))
    try:
        old = add_file(window, tmp_path)
        window.send()
        assert approval_entered.wait(5)
        new = add_file(window, tmp_path, "next.txt")
        approve.set()
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            qapp.processEvents()
            if window.picker.paths == [new]:
                break
            time.sleep(.01)
        assert window.picker.paths == [new]
        assert window.app.history.read()[-1]["status"] == "Completed"
        received = receiver_history.read()[-1]
        assert Path(received["saved_path"], "sent.txt").read_bytes() == Path(old).read_bytes()
    finally:
        approve.set()
        sender.close()
        receiver.close()
