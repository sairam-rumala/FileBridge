"""Folder completeness: no suppressed scan failures or partial publication."""
import io
import os
import socket
import stat
import threading
import time
import zipfile
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from core import manifests
from core.protocol import receive
from core.receiver import receive_files
from core.sender import send_files
from core.security import Identity
from core.transfer_manager import TransferManager
from storage.device_manager import DeviceManager
from storage.history_manager import HistoryManager
from storage.settings_manager import SettingsManager
from browser_share.server import BrowserServer
from ui.components import folder_inventory_lines
from ui.incoming_dialog import IncomingRequestCard


def folders(tmp_path, same_name=False):
    roots = [tmp_path / "first" / "Reports", tmp_path / "second" / ("Reports" if same_name else "Pictures")]
    for index, root in enumerate(roots):
        (root / "nested").mkdir(parents=True)
        for number in range(10):
            parent = root if number < 6 else root / "nested"
            (parent / f"file-{number}.txt").write_bytes(f"folder={index}, file={number}".encode())
    return roots


def roundtrip(entries, sources, destination, progress=lambda _: None, approve=lambda _: True):
    a, b = socket.socketpair()
    a.settimeout(10)
    b.settimeout(10)
    errors, result = [], {}
    def receiver():
        try:
            result["folder"] = receive_files(b, receive(b, {"OFFER"}), destination,
                                               approve, threading.Event(), lambda _: None)
        except Exception as error:
            errors.append(error)
        finally:
            b.close()
    worker = threading.Thread(target=receiver)
    worker.start()
    sender_error = None
    try:
        send_files(a, entries, sources, threading.Event(), progress)
    except Exception as error:
        sender_error = error
    finally:
        a.close()
        worker.join(12)
    assert not worker.is_alive()
    return result.get("folder"), sender_error, errors


def test_multiple_folders_deliver_every_nested_hidden_and_empty_file(tmp_path):
    roots = folders(tmp_path)
    (roots[0] / "file-0.txt").rename(roots[0] / ".hidden.txt")
    (roots[1] / "file-0.txt").write_bytes(b"")
    entries, sources = manifests.build(roots)
    assert len(entries) == len(sources) == 20
    target, error, receiver_errors = roundtrip(entries, sources, tmp_path / "received")
    assert error is None and not receiver_errors
    assert len([p for p in target.rglob("*") if p.is_file()]) == 20
    for entry, source in zip(entries, sources):
        assert (target / entry["path"]).read_bytes() == source.read_bytes()


def test_unreadable_subfolder_aborts_before_hashing_instead_of_sending_16_of_20(tmp_path, monkeypatch):
    roots = folders(tmp_path)
    blocked = roots[1] / "nested"
    original = os.scandir
    def scan(path):
        if Path(path) == blocked:
            raise PermissionError("Access denied in regression test")
        return original(path)
    monkeypatch.setattr(manifests.os, "scandir", scan)
    def hash_must_not_run(_):
        pytest.fail("Hashing started before the complete directory inventory was checked")
    monkeypatch.setattr(manifests, "sha256", hash_must_not_run)
    with pytest.raises(OSError) as error:
        manifests.build(roots)
    assert str(blocked) in str(error.value)


def test_missing_selected_folder_is_not_ignored(tmp_path):
    roots = folders(tmp_path)
    missing = tmp_path / "missing-selected-folder"
    with pytest.raises(OSError) as error:
        manifests.build([roots[0], missing])
    assert str(missing) in str(error.value)


def test_same_named_folders_and_same_named_files_stay_separate(tmp_path):
    roots = folders(tmp_path, same_name=True)
    entries, sources = manifests.build(roots)
    assert len(entries) == 20
    assert {entry["path"].split("/")[0] for entry in entries} == {"Reports", "Reports (2)"}
    target, error, receiver_errors = roundtrip(entries, sources, tmp_path / "received")
    assert error is None and not receiver_errors
    for entry, source in zip(entries, sources):
        assert (target / entry["path"]).read_bytes() == source.read_bytes()


def test_generated_folder_name_does_not_steal_another_selected_name(tmp_path):
    roots = folders(tmp_path, same_name=True)
    third = tmp_path / "third" / "Reports (2)"
    third.mkdir(parents=True)
    (third / "unique.txt").write_text("third")
    entries, _ = manifests.build(roots + [third])
    assert {entry["path"].split("/")[0] for entry in entries} == {"Reports", "Reports (2)", "Reports (3)"}


def test_single_file_sharing_keeps_original_name_and_contents(tmp_path):
    path = tmp_path / "file.txt"
    path.write_text("unchanged")
    entries, sources = manifests.build([path])
    assert [entry["path"] for entry in entries] == ["file.txt"]
    target, error, receiver_errors = roundtrip(entries, sources, tmp_path / "received")
    assert error is None and not receiver_errors
    assert (target / "file.txt").read_bytes() == path.read_bytes()


def test_folder_changes_during_hashing_abort_preparation(tmp_path, monkeypatch):
    roots = folders(tmp_path)
    original = manifests.sha256
    added = roots[0] / "added-during-hashing.txt"
    def hash_then_add(path):
        digest = original(path)
        if not added.exists():
            added.write_text("not part of initial inventory")
        return digest
    monkeypatch.setattr(manifests, "sha256", hash_then_add)
    with pytest.raises(ValueError, match="changed"):
        manifests.build(roots)


@pytest.mark.parametrize("when", ["during-approval", "during-transfer"])
def test_added_file_aborts_and_receiver_publishes_nothing(tmp_path, when):
    roots = folders(tmp_path)
    entries, sources = manifests.build(roots)
    added = roots[0] / "added-after-inventory.txt"
    def mutate():
        if not added.exists():
            added.write_text("must not be silently omitted")
    def approval(_):
        if when == "during-approval":
            mutate()
        return True
    def progress(_):
        if when == "during-transfer":
            mutate()
    destination = tmp_path / "received"
    target, error, receiver_errors = roundtrip(entries, sources, destination, progress, approval)
    assert isinstance(error, ValueError)
    assert "changed" in str(error)
    assert receiver_errors and target is None
    assert not list(destination.glob("LANShare-*"))
    assert not list(destination.glob(".lanshare-*.part"))


def test_file_modified_after_it_was_sent_prevents_final_publication(tmp_path):
    roots = folders(tmp_path)
    entries, sources = manifests.build(roots)
    changed = False
    def progress(count):
        nonlocal changed
        if count > entries[0]["size"] and not changed:
            changed = True
            sources[0].write_bytes(b"changed after its bytes were sent")
    destination = tmp_path / "received"
    target, error, receiver_errors = roundtrip(entries, sources, destination, progress)
    assert changed
    assert isinstance(error, ValueError) and "changed" in str(error)
    assert receiver_errors and target is None
    assert not list(destination.glob("LANShare-*"))
    assert not list(destination.glob(".lanshare-*.part"))


def test_scan_limits_fail_instead_of_truncating_inventory(tmp_path, monkeypatch):
    roots = folders(tmp_path)
    monkeypatch.setattr(manifests, "_MAX_SCAN_ENTRIES", 8)
    with pytest.raises(ValueError, match="exceeds"):
        manifests.build(roots)


def test_a_truncated_prepared_list_cannot_silently_offer_fewer_files(tmp_path):
    entries, sources = manifests.build(folders(tmp_path))
    entries.pop()
    sources.pop()
    target, error, receiver_errors = roundtrip(entries, sources, tmp_path / "received")
    assert isinstance(error, ValueError) and "file list changed" in str(error)
    assert target is None and receiver_errors
    assert not (tmp_path / "received").exists()


def test_junction_is_rejected_without_following_it(tmp_path, monkeypatch):
    root = tmp_path / "junction"
    root.mkdir()
    original = Path.lstat
    def lstat(path):
        if path == root:
            return SimpleNamespace(st_mode=stat.S_IFDIR, st_reparse_tag=manifests._MOUNT_POINT_TAG)
        return original(path)
    monkeypatch.setattr(Path, "lstat", lstat)
    with pytest.raises(ValueError, match="junction"):
        manifests.build([root])


def test_browser_zip_uses_the_complete_separate_folder_inventory(tmp_path):
    roots = folders(tmp_path, same_name=True)
    server = BrowserServer(HistoryManager(tmp_path / "history"), port=0)
    try:
        server.start()
        token = server.create(roots)
        with httpx.Client(trust_env=False, timeout=10) as client:
            response = client.get(f"http://127.0.0.1:{server.port}/share/{token}/download")
        assert response.status_code == 200
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            assert len(archive.namelist()) == 20
            assert {name.split("/")[0] for name in archive.namelist()} == {"Reports", "Reports (2)"}
    finally:
        server.close()


def test_browser_link_is_not_published_if_source_changes_while_zipping(tmp_path, monkeypatch):
    roots = folders(tmp_path)
    server = BrowserServer(HistoryManager(tmp_path / "history"), port=0)
    original = zipfile.ZipFile.write
    added = roots[0] / "added-during-zip.txt"
    def write_then_add(archive, *args, **kwargs):
        result = original(archive, *args, **kwargs)
        if not added.exists():
            added.write_text("new file")
        return result
    try:
        server.start()
        monkeypatch.setattr(zipfile.ZipFile, "write", write_then_add)
        with pytest.raises(ValueError, match="changed"):
            server.create(roots)
        assert not server.sessions
    finally:
        server.close()


def test_approval_and_summary_show_per_folder_file_counts(qapp, tmp_path):
    roots = folders(tmp_path)
    entries, _ = manifests.build(roots)
    assert folder_inventory_lines(entry["path"] for entry in entries) == ["Reports: 10 files", "Pictures: 10 files"]
    request = dict(kind="incoming", peer=dict(name="Sender"), items=entries,
                   done=threading.Event(), answer=False)
    card = IncomingRequestCard(request)
    try:
        assert "Reports: 10 files" in card.popup.informativeText()
        assert "Pictures: 10 files" in card.popup.informativeText()
        assert "20 file(s)" in card.popup.informativeText()
    finally:
        card.finish(False)
        card.deleteLater()
        qapp.processEvents()


@pytest.mark.parametrize("received_name", [None, "Office Backup", "a" * 100])
def test_real_tls_multifolder_transfer_contains_all_20_files(tmp_path, received_name):
    roots = folders(tmp_path, same_name=True)
    managers, histories, settings_list = [], [], []
    try:
        for number in range(2):
            root = tmp_path / f"device-{number}"
            settings = SettingsManager(root)
            settings.update(lambda values: values.update(download=str(root / "received")))
            history = HistoryManager(root)
            managers.append(TransferManager(
                Identity(root, settings.read()["device_id"]), settings, DeviceManager(root),
                history, lambda *_: True, lambda *_: True, lambda state: None, port=0,
            ))
            histories.append(history)
            settings_list.append(settings)
        if received_name and len(received_name) == 100:
            (tmp_path / 'device-1' / 'received' / received_name).mkdir(parents=True)
        managers[0].send(dict(ip="127.0.0.1", port=managers[1].port), roots, folder_name=received_name)
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline and not histories[0].read():
            time.sleep(.02)
        assert histories[0].read()[-1]["status"] == "Completed"
        received = histories[1].read()[-1]
        assert received["status"] == "Completed"
        assert received['transport'] == histories[0].read()[-1]['transport'] == 'zip-store-v1'
        target = Path(received["saved_path"])
        if received_name:
            assert target.name == received_name + (" (2)" if len(received_name) == 100 else "")
        assert histories[0].read()[-1]['folder_name'] == received['folder_name'] == target.name
        entries, sources = manifests.build(roots)
        assert len(received["files"]) == len(entries) == 20
        for entry, source in zip(entries, sources):
            assert (target / entry["path"]).read_bytes() == source.read_bytes()
    finally:
        for manager in managers:
            manager.close()
