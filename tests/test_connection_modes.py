"""Connection routing and UI isolation for Ethernet/Wi-Fi selection."""
import ipaddress
from copy import deepcopy
from types import SimpleNamespace

import pytest
from PySide6.QtNetwork import QNetworkInterface
from core.discovery import connection_peers, interface_kind
from core.peer_manager import PeerManager
from ui import devices_panel


def local(ip, kind):
    return dict(ip=ip, kind=kind, name=kind,
                network=ipaddress.ip_network(ip + "/24", strict=False))


@pytest.fixture
def networks():
    return [local("192.168.0.54", "ethernet"), local("192.168.43.105", "wifi")]


@pytest.fixture
def peer():
    return dict(name="Receiver", device_id="receiver", port=48732,
                ip="192.168.0.25", addresses=["192.168.0.25", "192.168.43.25"])


def test_dual_address_peer_uses_selected_connection(networks, peer):
    original = deepcopy(peer)
    for mode, remote, source in (("ethernet", "192.168.0.25", "192.168.0.54"),
                                  ("wifi", "192.168.43.25", "192.168.43.105")):
        result = connection_peers([peer], networks, mode)
        assert len(result) == 1
        assert (result[0]["ip"], result[0]["source_ip"]) == (remote, source)
    assert peer == original


def test_explicit_source_prevents_wrong_adapter_selection(networks, peer):
    networks.append(local("10.10.0.1", "ethernet"))
    assert connection_peers([peer], networks, "ethernet", "10.10.0.1") == []
    assert connection_peers([peer], networks, "wifi", "192.168.0.54") == []
    assert connection_peers([peer], [], "wifi") == []


def test_manual_routed_address_stays_in_its_mode(networks):
    manual = dict(name="Manual", device_id="manual", ip="10.2.3.4", port=48732,
                  _manual_mode="wifi")
    assert connection_peers([manual], networks, "ethernet") == []
    result = connection_peers([manual], networks, "wifi")
    assert result[0]["source_ip"] == "192.168.43.105"


def test_own_and_unrelated_addresses_are_not_discovered(networks, peer):
    peer["addresses"] = ["192.168.0.54", "127.0.0.1", "169.254.2.3", "10.2.3.4"]
    assert connection_peers([peer], networks, "ethernet") == []


@pytest.mark.parametrize("name,kind,expected", [
    ("Ethernet", QNetworkInterface.InterfaceType.Ethernet, ("ethernet", False)),
    ("Wireless adapter", QNetworkInterface.InterfaceType.Ieee80211, ("wifi", False)),
    ("Local Area Connection* 12", QNetworkInterface.InterfaceType.Virtual, ("wifi", True)),
    ("vEthernet (WSL)", QNetworkInterface.InterfaceType.Virtual, ("other", False)),
])
def test_adapter_classification(name, kind, expected):
    interface = SimpleNamespace(humanReadableName=lambda: name, name=lambda: name,
                                type=lambda: kind)
    assert interface_kind(interface) == expected


def test_tab_selection_and_manual_entry(qapp, monkeypatch, networks, peer):
    monkeypatch.setattr(devices_panel, "lan_interfaces", lambda: networks)
    app = SimpleNamespace(peers=PeerManager())
    app.peers.update("receiver", peer)
    panel = devices_panel.DevicesPanel(app)
    try:
        panel.list.setCurrentRow(0)
        assert panel.selected()["ip"] == "192.168.0.25"
        panel.set_mode("wifi")
        with pytest.raises(ValueError, match="Select a receiving"):
            panel.selected()
        panel.list.setCurrentRow(0)
        assert panel.selected()["ip"] == "192.168.43.25"
        panel.address.setText("10.2.3.4")
        panel.manual()
        assert panel.selected()["ip"] == "10.2.3.4"
        panel.set_mode("ethernet")
        assert all(p["ip"] != "10.2.3.4" for p in panel.peers)
        networks.clear()
        panel.refresh()
        assert panel.peers == []
        with pytest.raises(ValueError):
            panel.selected()
    finally:
        panel.close()
        panel.deleteLater()
        qapp.processEvents()


def test_settings_buttons_only_open_requested_windows_page(qapp, monkeypatch, networks):
    monkeypatch.setattr(devices_panel, "lan_interfaces", lambda: networks)
    monkeypatch.setattr(devices_panel.sys, "platform", "win32")
    opened = []
    monkeypatch.setattr(devices_panel.QDesktopServices, "openUrl", lambda url: opened.append(url.toString()) or True)
    panel = devices_panel.DevicesPanel(SimpleNamespace(peers=PeerManager()))
    try:
        panel._open_settings("network-mobilehotspot")
        panel._open_settings("network-wifi")
        panel._open_settings("unexpected")
        assert opened == ["ms-settings:network-mobilehotspot", "ms-settings:network-wifi"]
    finally:
        panel.close()
        panel.deleteLater()
        qapp.processEvents()
