"""Bounded file streaming; no unverified resume offsets."""

from app.config import CHUNK_SIZE


def chunks(stream):
    return iter(lambda: stream.read(CHUNK_SIZE), b"")
