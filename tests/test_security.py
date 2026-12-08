import pytest
from core.security import Identity
from storage.device_manager import DeviceManager


def test_stable_certificate(tmp_path):
    assert (
        Identity(tmp_path, "test").fingerprint == Identity(tmp_path, "test").fingerprint
    )


def test_trust(tmp_path):
    devices = DeviceManager(tmp_path)
    with pytest.raises(PermissionError):
        devices.verify("test", "a" * 64, lambda *x: False)
    devices.verify("test", "a" * 64, lambda *x: True)
    with pytest.raises(ValueError):
        devices.verify("test", "b" * 64, lambda *x: True)


@pytest.mark.parametrize("source_ip", [None, "127.0.0.1"])
def test_real_tls_transfer(tmp_path, monkeypatch, source_ip):
    import threading
    import time
    from storage.settings_manager import SettingsManager
    from storage.history_manager import HistoryManager
    from core.transfer_manager import TransferManager
    import socket

    actual_connect = socket.create_connection
    connections = []
    def connect(*args, **kwargs):
        connections.append(kwargs.copy())
        return actual_connect(*args, **kwargs)
    monkeypatch.setattr(socket, "create_connection", connect)

    managers = []
    histories = []
    events = []
    try:
        for index in range(2):
            root = tmp_path / str(index)
            settings = SettingsManager(root)
            settings.update(lambda x: x.update(download=str(root / "received")))
            history = HistoryManager(root)
            histories.append(history)
            manager = TransferManager(
                Identity(root, settings.read()["device_id"]),
                settings,
                DeviceManager(root),
                history,
                lambda *x: True,
                lambda *x: True,
                lambda x: events.append(x),
                port=0,
            )
            managers.append(manager)
        source = tmp_path / "source.dat"
        source.write_bytes(b"tls binary\x00" * 10000)
        peer = {"ip": "127.0.0.1", "port": managers[1].port}
        if source_ip:
            peer["source_ip"] = source_ip
        managers[0].send(peer, [source])
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline and not all(h.read() for h in histories):
            time.sleep(0.05)
        assert all(h.read()[-1]["status"] == "Completed" for h in histories), events
        assert (
            next((tmp_path / "1/received").rglob("source.dat")).read_bytes()
            == source.read_bytes()
        )
        assert len(connections) == 1
        if source_ip:
            assert connections[0]["source_address"] == (source_ip, 0)
        else:
            assert "source_address" not in connections[0]
    finally:
        for manager in managers:
            manager.close()
