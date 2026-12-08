"""Sender-chosen outer folders preserve payload names and existing data."""
import io
import socket
import threading
import zipfile
from pathlib import Path

import httpx
import pytest

from core.manifests import build, folder_name
from core import protocol
from core.receiver import receive_files
from core.sender import send_files
from browser_share.server import BrowserServer
from storage.history_manager import HistoryManager
from ui.incoming_dialog import IncomingRequestCard


@pytest.mark.parametrize('name', ['../escape', r'..\escape', 'C:/escape', 'NUL', 'CON.txt', 'bad:name', 'name.', 'a/b', 'a'*101, 42])
def test_invalid_name_is_rejected_before_approval_or_writing(tmp_path, name):
    source = tmp_path / 'file.txt'
    source.write_text('payload')
    entries, _ = build([source])
    with pytest.raises(ValueError):
        receive_files(None, dict(files=entries, folder_name=name), tmp_path/'out',
                      lambda _: pytest.fail('approval must not run'), threading.Event(), lambda _: None)
    assert not (tmp_path/'out').exists()


def named_roundtrip(tmp_path, name, approve=lambda _: True):
    source = tmp_path/'source'/'Reports'
    source.mkdir(parents=True, exist_ok=True)
    (source/'report.txt').write_text('keep original content')
    entries, sources = build([source])
    a, b = socket.socketpair()
    a.settimeout(5); b.settimeout(5)
    result, errors = {}, []
    def receiver():
        try:
            with b:
                result['target'] = receive_files(b, protocol.receive(b, {'OFFER'}), tmp_path/'out',
                    approve, threading.Event(), lambda _: None)
        except Exception as error:
            errors.append(error)
    thread = threading.Thread(target=receiver)
    thread.start()
    try:
        with a:
            completed = send_files(a, entries, sources, threading.Event(), lambda _: None, folder_name=name)
    finally:
        thread.join(6)
    assert not thread.is_alive() and not errors
    assert (source/'report.txt').read_text() == 'keep original content'
    return result['target'], completed


@pytest.mark.parametrize('name', ['Office Backup', 'Résumé 2026', 'a'*100, None])
def test_named_folder_and_default_preserve_contents(tmp_path, name):
    approved = []
    target, completed = named_roundtrip(tmp_path, name, lambda entries: approved.append(entries.folder_name) or True)
    assert target.name == name if name else target.name.startswith('LANShare-')
    assert approved == [name]
    assert completed['folder_name'] == target.name
    assert (target/'Reports'/'report.txt').read_text() == 'keep original content'


@pytest.mark.parametrize('existing', ['directory', 'file'])
def test_existing_destination_is_preserved_and_numbered(tmp_path, existing):
    destination = tmp_path/'out'
    destination.mkdir()
    occupied = destination/'Office Backup'
    if existing == 'directory':
        occupied.mkdir()
        marker = occupied/'original.txt'
    else:
        marker = occupied
    marker.write_text('do not overwrite')
    (destination/'Office Backup (2)').mkdir()
    target, completed = named_roundtrip(tmp_path, 'Office Backup')
    assert target.name == completed['folder_name'] == 'Office Backup (3)'
    assert marker.read_text() == 'do not overwrite'
    assert (target/'Reports'/'report.txt').is_file()


def test_old_receiver_must_acknowledge_name_before_any_file_data(tmp_path):
    source = tmp_path/'file.txt'
    source.write_text('payload')
    entries, sources = build([source])
    a, b = socket.socketpair()
    a.settimeout(5); b.settimeout(5)
    received = []
    def old_receiver():
        with b:
            received.append(protocol.receive(b, {'OFFER'}))
            protocol.send(b, 'ACCEPT')
            received.append(b.recv(1))
    worker = threading.Thread(target=old_receiver)
    worker.start()
    try:
        with a, pytest.raises(RuntimeError, match='Update FileBridge'):
            send_files(a, entries, sources, threading.Event(), lambda _: None, folder_name='Office Backup')
    finally:
        worker.join(6)
    assert not worker.is_alive()
    assert received[0]['folder_name'] == 'Office Backup' and received[1] == b''


def test_browser_zip_has_named_outer_folder_and_unicode_download_filename(tmp_path):
    root = tmp_path/'Reports'
    root.mkdir()
    (root/'original.txt').write_text('payload')
    server = BrowserServer(HistoryManager(tmp_path/'history'), port=0)
    try:
        server.start()
        token = server.create([root], folder_name='Résumé Backup')
        with httpx.Client(trust_env=False) as client:
            response = client.get(f'http://127.0.0.1:{server.port}/share/{token}/download')
            page = client.get(f'http://127.0.0.1:{server.port}/share/{token}')
        assert response.status_code == 200
        assert "filename*=UTF-8''R%C3%A9sum%C3%A9%20Backup.zip" in response.headers['content-disposition']
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            assert archive.namelist() == ['Résumé Backup/Reports/original.txt']
            assert archive.read(archive.namelist()[0]) == b'payload'
        assert 'Résumé Backup/Reports/original.txt' in page.text
        assert not (tmp_path/'Résumé Backup').exists()
    finally:
        server.close()


def test_approval_displays_received_folder_name_as_plain_text(qapp):
    request = dict(kind='incoming', peer=dict(name='Sender'), folder_name='Office & Backup',
                   items=[dict(path='Reports/file.txt', size=7)], done=threading.Event())
    card = IncomingRequestCard(request)
    try:
        assert 'Receive into: Office & Backup' in card.popup.informativeText()
    finally:
        card.finish(False)
        card.deleteLater()
        qapp.processEvents()
