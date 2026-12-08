"""Offer metadata, then stream binary frames after explicit acceptance."""

from core import protocol
from core.chunking import chunks
from core.manifests import folder_name as validate_folder_name
from core import folder_archive as folders
import hashlib


def send_files(sock, entries, sources, cancelled, progress, folder_name=None, folder_archive=None, phase=lambda *_: None):
    folder_name = validate_folder_name(folder_name)
    if len(entries) != len(sources):
        raise ValueError("Prepared file inventory and source list do not match")
    verify = getattr(sources, "verify", None)
    if verify:
        sources.verify(cancelled) if folder_archive else verify()
    extra = {"folder_name": folder_name} if folder_name else {}
    if folder_archive:
        extra['folder_archive'] = folder_archive.metadata()
        folders.check_cancelled(cancelled)
    protocol.send(sock, "OFFER", files=entries, **extra)
    reply = protocol.receive(sock, {"ACCEPT", "REJECT", "ERROR"} if folder_archive else {"ACCEPT", "REJECT"})
    if reply["type"] == "REJECT":
        raise PermissionError("Receiver declined")
    if reply['type'] == 'ERROR':
        raise RuntimeError(str(reply.get('message', 'Receiver could not prepare the folder transfer'))[:500])
    if folder_archive and reply.get('folder_archive') != folders.FORMAT:
        raise RuntimeError('Update FileBridge on the receiving PC to receive ZIP folder transfers')
    if folder_name and reply.get("folder_name") != folder_name:
        raise RuntimeError("Update FileBridge on the receiving PC to use a custom received folder name")
    if verify:
        sources.verify(cancelled) if folder_archive else verify()
    transferred = 0
    direct = [(entry, source) for entry, source in zip(entries, sources)
              if not folder_archive or '/' not in entry['path']]
    if folder_archive:
        digest = hashlib.sha256()
        with folder_archive.path.open('rb') as stream:
            for data in chunks(stream):
                if cancelled.is_set():
                    protocol.send(sock, 'CANCEL')
                    raise InterruptedError('Cancelled')
                transferred += len(data)
                if transferred > folder_archive.size:
                    raise ValueError('Folder archive changed')
                digest.update(data)
                protocol.send_chunk(sock, data)
                progress(transferred)
        if transferred != folder_archive.size or digest.hexdigest() != folder_archive.digest:
            raise ValueError('Folder archive changed')
        if not direct and verify:
            sources.verify(cancelled)
        protocol.send(sock, 'ACK')
        protocol.receive(sock, {'ACK'})
    for index, (entry, source) in enumerate(direct):
        count = 0
        with source.open("rb") as stream:
            for data in chunks(stream):
                if cancelled.is_set():
                    protocol.send(sock, "CANCEL")
                    raise InterruptedError("Cancelled")
                if count + len(data) > entry["size"]:
                    raise ValueError("Source file changed")
                protocol.send_chunk(sock, data)
                count += len(data)
                transferred += len(data)
                progress(transferred)
        if count != entry["size"]:
            raise ValueError("Source file changed")
        if index == len(direct) - 1 and verify:
            # Receiver waits for this final ACK before verifying/publishing the
            # staging folder. Abort here if any source entry was omitted/changed.
            sources.verify(cancelled) if folder_archive else verify()
        protocol.send(sock, "ACK")
        protocol.receive(sock, {"ACK"})
    if folder_archive:
        return folders.wait_complete(sock, entries, cancelled, phase)
    return protocol.receive(sock, {"COMPLETE"})
