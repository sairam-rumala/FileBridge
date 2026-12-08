"""Disk-backed folder-only ZIP transport, with bounded verified extraction."""
import hashlib
import io
import os
import re
import select
import shutil
import socket
import ssl
import stat
import struct
import tempfile
import time
import zipfile
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from app.config import CHUNK_SIZE
from core import manifests, protocol

FORMAT = 'zip-store-v1'


def check_cancelled(cancelled):
    if cancelled.is_set():
        raise InterruptedError('Cancelled')


def folder_entries(entries):
    return [item for item in entries if '/' in item['path']]


def loose_entries(entries):
    return [item for item in entries if '/' not in item['path']]


def archive_bound(entries):
    return sum(item['size'] + 2 * len(item['path'].encode('utf-8')) + 512 for item in entries) + 1024


def validate_offer(offer, entries):
    if 'folder_archive' not in offer:
        return None
    manifests.validate(entries)
    value, folders = offer['folder_archive'], folder_entries(entries)
    if (not folders or not isinstance(value, dict) or value.get('format') != FORMAT
            or type(value.get('size')) is not int or not 0 < value['size'] <= archive_bound(folders)
            or not isinstance(value.get('hash'), str) or not re.fullmatch('[0-9a-f]{64}', value['hash'])):
        raise ValueError('Invalid folder archive offer')
    return value


def wire_size(entries, archive=None):
    return (archive['size'] + sum(item['size'] for item in loose_entries(entries))
            if archive else sum(item['size'] for item in entries))


class _HashWriter:
    """Append-only ZIP output: hash each byte once, including its directory."""
    def __init__(self, stream):
        self.stream, self.digest, self.size = stream, hashlib.sha256(), 0

    def write(self, data):
        count = self.stream.write(data)
        if count != len(data):
            raise OSError('Could not write the complete temporary folder archive')
        self.digest.update(data)
        self.size += count
        return count

    def tell(self):
        return self.size

    def seek(self, *_):
        raise io.UnsupportedOperation('Append-only archive')

    def flush(self):
        self.stream.flush()


@dataclass(frozen=True)
class FolderArchive:
    path: Path
    size: int
    digest: str

    def metadata(self):
        return dict(format=FORMAT, size=self.size, hash=self.digest)


@contextmanager
def prepare(paths, cancelled, phase=lambda *_: None):
    roots, files, inventory = manifests.scan_selection(paths, cancelled)
    if not any('/' in relative for relative, _, _ in files):
        entries, sources = manifests.hash_selection(roots, files, inventory, cancelled)
        yield entries, sources, None
        return
    if not files:
        raise ValueError('No regular files selected. Empty folders are not transferred.')
    listing = [dict(path=relative, size=info.st_size) for relative, _, info in files]
    total = sum(item['size'] for item in listing)
    phase('Preparing folders', 0, total, listing)
    with tempfile.TemporaryDirectory(prefix='filebridge-folder-send-') as temporary:
        archive_path = Path(temporary) / 'folders.zip'
        if shutil.disk_usage(temporary).free < archive_bound(folder_entries(listing)):
            raise OSError('Not enough temporary disk space to prepare the folder ZIP')
        entries, sources, done = [], [], 0
        last_update = 0.
        with archive_path.open('wb') as output:
            writer = _HashWriter(output)
            with zipfile.ZipFile(writer, 'w', compression=zipfile.ZIP_STORED, allowZip64=True) as zipped:
                for relative, path, info in files:
                    check_cancelled(cancelled)
                    if '/' in relative:
                        digest, count = hashlib.sha256(), 0
                        member = zipfile.ZipInfo(relative)
                        member.compress_type = zipfile.ZIP_STORED
                        member.external_attr = (stat.S_IFREG | 0o600) << 16
                        with path.open('rb') as stream, zipped.open(member, 'w', force_zip64=True) as destination:
                            while data := stream.read(CHUNK_SIZE):
                                check_cancelled(cancelled)
                                count += len(data)
                                if count > info.st_size:
                                    raise ValueError(f'Source file changed while preparing folders: {path}')
                                digest.update(data)
                                destination.write(data)
                                done += len(data)
                                if time.monotonic() - last_update >= .1:
                                    phase('Preparing folders', done, total, listing)
                                    last_update = time.monotonic()
                        if count != info.st_size:
                            raise ValueError(f'Source file changed while preparing folders: {path}')
                        file_hash = digest.hexdigest()
                    else:
                        # Individually selected files keep the original hashing
                        # and direct streaming path, including in mixed sends.
                        file_hash = manifests.sha256(path, cancelled)
                        done += info.st_size
                    entries.append(dict(path=relative, size=info.st_size, hash=file_hash))
                    sources.append(path)
            output.flush()
        sources = manifests.PreparedSources(sources, roots, inventory)
        sources.verify(cancelled)
        manifests.validate(entries)
        phase('Preparing folders', total, total, listing)
        check_cancelled(cancelled)
        yield entries, sources, FolderArchive(archive_path, writer.size, writer.digest.hexdigest())


def _check_directory(path, entries):
    """Bound the central directory before ZipFile can allocate it.

    Our format writes no ZIP comment or split volumes. ZIP64 offsets/sizes are
    accepted, while central-directory allocation remains tied to the manifest.
    """
    size = path.stat().st_size
    with path.open('rb') as stream:
        if size < 22:
            raise ValueError('Incomplete folder archive')
        stream.seek(size - 22)
        signature, disk, start_disk, disk_count, count, length, offset, comment = struct.unpack('<4s4H2LH', stream.read(22))
        if signature != b'PK\x05\x06' or disk or start_disk or comment or disk_count != count:
            raise ValueError('Invalid folder archive directory')
        end = size - 22
        locator = b''
        if size >= 42:
            stream.seek(size - 42)
            locator = stream.read(20)
        if locator[:4] == b'PK\x06\x07':
            if size < 98:
                raise ValueError('Incomplete ZIP64 folder archive')
            locator, zip_disk, position, disks = struct.unpack('<4sLQL', locator)
            if locator != b'PK\x06\x07' or zip_disk or disks != 1 or position + 56 != size - 42:
                raise ValueError('Invalid ZIP64 folder directory')
            stream.seek(position)
            record = struct.unpack('<4sQ2H2L4Q', stream.read(56))
            if record[0] != b'PK\x06\x06' or record[1] != 44 or record[4] or record[5] or record[6] != record[7]:
                raise ValueError('Invalid ZIP64 folder directory')
            count, length, offset, end = record[7], record[8], record[9], position
        elif count == 0xffff or length == 0xffffffff or offset == 0xffffffff:
            raise ValueError('Missing ZIP64 folder directory')
        limit = sum(len(item['path'].encode('utf-8')) + 512 for item in entries) + 1024
        if count != len(entries) or length > limit or offset + length != end:
            raise ValueError('Folder archive directory does not match its inventory')


def check_peer(sock):
    """No sender payload is expected after the final data acknowledgement."""
    if not select.select([sock], [], [], 0)[0]:
        return
    previous = sock.gettimeout()
    try:
        sock.settimeout(.01)
        try:
            sock.recv(1)
        except (socket.timeout, ssl.SSLWantReadError):
            return
        raise ConnectionError('Sender disconnected or cancelled before folder verification finished')
    finally:
        sock.settimeout(previous)


def unpack(path, entries, stage, cancelled, phase=lambda *_: None, heartbeat=lambda *_: None, connected=lambda: None):
    check_cancelled(cancelled)
    _check_directory(path, entries)
    expected = {item['path']: item for item in entries}
    total, done = sum(item['size'] for item in entries), 0
    phase('Unpacking folders', 0, total)
    heartbeat('Unpacking folders', 0, total)
    last_update = time.monotonic()
    with zipfile.ZipFile(path, 'r') as zipped:
        members = zipped.infolist()
        if len(members) != len(expected) or {item.filename for item in members} != set(expected):
            raise ValueError('Folder archive has missing, duplicate or unexpected files')
        for item in members:
            manifests.safe_path(item.orig_filename)
            mode = item.external_attr >> 16
            if (item.filename != item.orig_filename or item.is_dir() or item.compress_type != zipfile.ZIP_STORED
                    or item.flag_bits & 1 or (stat.S_IFMT(mode) not in (0, stat.S_IFREG))
                    or item.file_size != expected[item.filename]['size'] or item.compress_size != item.file_size):
                raise ValueError('Unsafe or inconsistent folder archive entry')
        for item in members:
            check_cancelled(cancelled)
            connected()
            destination = stage / item.filename
            destination.parent.mkdir(parents=True, exist_ok=True)
            digest, count = hashlib.sha256(), 0
            with zipped.open(item, 'r') as source, destination.open('xb') as output:
                while data := source.read(CHUNK_SIZE):
                    check_cancelled(cancelled)
                    count += len(data)
                    if count > item.file_size:
                        raise ValueError('Unexpected extracted file size')
                    output.write(data)
                    digest.update(data)
                    done += len(data)
                    phase('Unpacking folders', done, total)
                    if time.monotonic() - last_update >= 1:
                        connected()
                        heartbeat('Unpacking folders', done, total)
                        last_update = time.monotonic()
                output.flush()
                os.fsync(output.fileno())
            if count != item.file_size or digest.hexdigest() != expected[item.filename]['hash']:
                raise ValueError(f'Folder file verification failed: {item.filename}')
            if time.monotonic() - last_update >= 1:
                heartbeat('Unpacking folders', done, total)
                last_update = time.monotonic()
        check_cancelled(cancelled)
        connected()
    phase('Unpacking folders', total, total)
    heartbeat('Unpacking folders', total, total)


def receive_archive(sock, descriptor, path, cancelled, progress):
    remaining, digest, done = descriptor['size'], hashlib.sha256(), 0
    with path.open('xb') as output:
        while remaining:
            check_cancelled(cancelled)
            message = protocol.receive(sock, {'CHUNK', 'CANCEL'})
            if message['type'] == 'CANCEL':
                raise InterruptedError('Sender cancelled')
            data = message['data']
            if len(data) > remaining:
                raise ValueError('Unexpected folder archive size')
            output.write(data)
            digest.update(data)
            remaining -= len(data)
            done += len(data)
            progress(done)
        output.flush()
        os.fsync(output.fileno())
    protocol.receive(sock, {'ACK'})
    if digest.hexdigest() != descriptor['hash']:
        raise ValueError('Folder archive SHA-256 mismatch')
    protocol.send(sock, 'ACK')


def wait_complete(sock, entries, cancelled, phase):
    expected_total = sum(item['size'] for item in folder_entries(entries))
    while True:
        check_cancelled(cancelled)
        message = protocol.receive(sock, {'PROGRESS', 'COMPLETE'})
        if message['type'] == 'COMPLETE':
            return message
        if (message.get('phase') != 'Unpacking folders' or type(message.get('bytes')) is not int
                or message.get('total') != expected_total or not 0 <= message['bytes'] <= expected_total):
            raise ValueError('Invalid folder extraction progress')
        phase(message['phase'], message['bytes'], expected_total)
