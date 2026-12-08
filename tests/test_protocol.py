import socket
import struct
import pytest
from core.protocol import send, receive
from app.config import MAX_METADATA


def test_roundtrip():
    a, b = socket.socketpair()
    with a, b:
        send(a, "HELLO", name="Device")
        assert receive(b, {"HELLO"})["name"] == "Device"


@pytest.mark.parametrize(
    "frame", [b"J" + struct.pack("!I", MAX_METADATA + 1), b"X" + struct.pack("!I", 1)]
)
def test_invalid_header(frame):
    a, b = socket.socketpair()
    with a, b:
        a.sendall(frame)
        with pytest.raises(ValueError):
            receive(b)


def test_disconnect():
    a, b = socket.socketpair()
    a.close()
    with b, pytest.raises(ConnectionError):
        receive(b)


def test_order():
    a, b = socket.socketpair()
    with a, b:
        send(a, "ACK")
        with pytest.raises(ValueError):
            receive(b, {"HELLO"})
