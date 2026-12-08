"""Streaming content integrity."""

import hashlib


def sha256(path, cancelled=None):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(256 * 1024), b""):
            if cancelled is not None and cancelled.is_set():
                raise InterruptedError('Cancelled')
            digest.update(chunk)
    return digest.hexdigest()
