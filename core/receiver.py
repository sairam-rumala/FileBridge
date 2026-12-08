"""Receive to an isolated staging directory and publish only verified content."""

import os
import shutil
import tempfile
import uuid
from pathlib import Path
from core import protocol
from core.manifests import validate, folder_name, IncomingFiles
from core.integrity import sha256
from core import folder_archive as folders


def receive_files(sock, offer, destination, approve, cancelled, progress, phase=lambda *_: None):
    name = folder_name(offer.get("folder_name"))
    entries = IncomingFiles(validate(offer["files"]), name)
    archive = folders.validate_offer(offer, entries)
    if not approve(entries):
        protocol.send(sock, "REJECT")
        raise PermissionError("Transfer rejected")
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    # Stage on destination volume, allowing an atomic final directory rename.
    stage = Path(tempfile.mkdtemp(prefix=".lanshare-", suffix=".part", dir=destination))
    total = 0
    try:
        extra = {"folder_name": name} if name else {}
        if archive:
            required = archive['size'] + sum(item['size'] + 4096 for item in entries)
            if shutil.disk_usage(destination).free < required:
                protocol.send(sock, 'ERROR', message='Not enough space on the receiving PC to unpack these folders')
                raise OSError('Not enough space on the receiving PC to unpack these folders')
            extra['folder_archive'] = folders.FORMAT
        protocol.send(sock, "ACCEPT", **extra)
        if archive:
            archive_directory = tempfile.TemporaryDirectory(prefix='.lanshare-zip-', suffix='.part', dir=destination)
            archive_path = Path(archive_directory.name) / 'folders.zip'
            try:
                folders.receive_archive(sock, archive, archive_path, cancelled, progress)
                total = archive['size']
                _receive_direct(sock, folders.loose_entries(entries), stage, cancelled, progress, total)
                folders.unpack(archive_path, folders.folder_entries(entries), stage, cancelled, phase,
                    lambda status, count, size: protocol.send(sock, 'PROGRESS', phase=status, bytes=count, total=size),
                    lambda: folders.check_peer(sock))
            finally:
                archive_directory.cleanup()
        else:
            _receive_direct(sock, entries, stage, cancelled, progress)
        folders.check_cancelled(cancelled)
        base = name or ("LANShare-" + uuid.uuid4().hex[:12])
        for number in range(1, 10001):
            target = destination / (base if number == 1 else f"{base} ({number})")
            if os.path.lexists(target):
                continue
            try:
                # Windows rename never replaces an existing destination. Retry
                # a concurrent arrival rather than merging or overwriting it.
                stage.rename(target)
                break
            except FileExistsError:
                continue
        else:
            raise FileExistsError("Too many folders already use this name. Choose another name and try again.")
        protocol.send(sock, "COMPLETE", folder_name=target.name)
        return target
    finally:
        if stage.exists():
            shutil.rmtree(stage)


def _receive_direct(sock, entries, stage, cancelled, progress, total=0):
    for entry in entries:
        path = stage / entry["path"]
        path.parent.mkdir(parents=True, exist_ok=True)
        remaining = entry["size"]
        with path.open("xb") as stream:
            while remaining:
                if cancelled.is_set():
                    raise InterruptedError("Cancelled")
                message = protocol.receive(sock, {"CHUNK", "CANCEL"})
                if message["type"] == "CANCEL":
                    raise InterruptedError("Sender cancelled")
                data = message["data"]
                if len(data) > remaining:
                    raise ValueError("Unexpected file size")
                stream.write(data)
                remaining -= len(data)
                total += len(data)
                progress(total)
            stream.flush()
            os.fsync(stream.fileno())
        protocol.receive(sock, {"ACK"})
        if sha256(path, cancelled) != entry["hash"]:
            raise ValueError("SHA-256 mismatch")
        protocol.send(sock, "ACK")
