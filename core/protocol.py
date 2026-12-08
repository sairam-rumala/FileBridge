"""Versioned JSON control frames and bounded binary CHUNK frames."""

import json
import struct
from app.config import VERSION, MAX_METADATA, CHUNK_SIZE

TYPES = {
    "PROGRESS",
    "PRESENCE",
    "HELLO",
    "OFFER",
    "ACCEPT",
    "REJECT",
    "ACK",
    "CANCEL",
    "COMPLETE",
    "ERROR",
    "AUTH",
}


def exact(sock, count):
    result = bytearray()
    while len(result) < count:
        data = sock.recv(count - len(result))
        if not data:
            raise ConnectionError("Peer disconnected")
        result.extend(data)
    return bytes(result)


def send(sock, kind, **values):
    if kind not in TYPES:
        raise ValueError("Unknown message")
    payload = json.dumps(dict(v=VERSION, type=kind, **values)).encode()
    if len(payload) > MAX_METADATA:
        raise ValueError("Metadata too large")
    sock.sendall(b"J" + struct.pack("!I", len(payload)) + payload)


def send_chunk(sock, data):
    if not 0 < len(data) <= CHUNK_SIZE:
        raise ValueError("Invalid chunk")
    sock.sendall(b"B" + struct.pack("!I", len(data)) + data)


def receive(sock, expected=None):
    kind, length = struct.unpack("!cI", exact(sock, 5))
    limit = CHUNK_SIZE if kind == b"B" else MAX_METADATA
    if kind not in (b"J", b"B") or not 0 < length <= limit:
        raise ValueError("Invalid frame")
    data = exact(sock, length)
    if kind == b"B":
        message = dict(type="CHUNK", data=data)
    else:
        message = json.loads(data)
        if (
            not isinstance(message, dict)
            or message.get("v") != VERSION
            or message.get("type") not in TYPES
        ):
            raise ValueError("Invalid protocol message/version")
    if expected and message["type"] not in expected:
        raise ValueError("Unexpected message: " + message["type"])
    return message
