import socket
import threading
import pytest
from core.manifests import build
from core.sender import send_files
from core.receiver import receive_files
from core.protocol import receive


@pytest.mark.parametrize("size", [0, 10, 3 * 1024 * 1024])
def test_binary(tmp_path, size):
    source = tmp_path / "source"
    source.mkdir()
    path = source / "test.weird"
    path.write_bytes(bytes(range(256)) * (size // 256) + b"x" * (size % 256))
    entries, paths = build([source])
    a, b = socket.socketpair()
    errors = []

    def receiver():
        try:
            with b:
                receive_files(
                    b,
                    receive(b, {"OFFER"}),
                    tmp_path / "out",
                    lambda x: True,
                    threading.Event(),
                    lambda x: None,
                )
        except Exception as error:
            errors.append(error)

    thread = threading.Thread(target=receiver)
    thread.start()
    with a:
        send_files(a, entries, paths, threading.Event(), lambda x: None)
    thread.join(5)
    assert not errors and not thread.is_alive()
    assert (
        next((tmp_path / "out").rglob("test.weird")).read_bytes() == path.read_bytes()
    )


def test_rejected_no_write(tmp_path):
    path = tmp_path / "test"
    path.write_bytes(b"abc")
    entries, paths = build([path])
    a, b = socket.socketpair()
    errors = []

    def receiver():
        try:
            with b:
                receive_files(
                    b,
                    receive(b, {"OFFER"}),
                    tmp_path / "out",
                    lambda x: False,
                    threading.Event(),
                    lambda x: None,
                )
        except PermissionError:
            errors.append("rejected")

    t = threading.Thread(target=receiver)
    t.start()
    with a, pytest.raises(PermissionError):
        send_files(a, entries, paths, threading.Event(), lambda x: None)
    t.join(5)
    assert errors == ["rejected"]
    assert not (tmp_path / "out").exists()
