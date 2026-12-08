import ipaddress
from types import SimpleNamespace
from unittest.mock import MagicMock

from PySide6.QtNetwork import QHostAddress, QNetworkInterface
from core import discovery
from core.peer_manager import PeerManager


def row(ip, mask="255.255.255.0"):
    return dict(ip=ip, network=ipaddress.IPv4Network(f"{ip}/{mask}", strict=False), name="Ethernet", virtual=False)


def test_peer_prefers_shared_subnet_and_skips_self():
    local = [row("192.168.0.54")]
    assert discovery.peer_address(["172.30.32.1", "192.168.0.25"], local) == "192.168.0.25"
    assert discovery.peer_address(["::1", "127.0.0.1", "169.254.1.1", "192.168.0.54"], local) is None


def test_connected_adapter_selection(monkeypatch):
    flags = QNetworkInterface.InterfaceFlag
    active = flags.IsUp | flags.IsRunning | flags.CanMulticast
    def interface(name, ip, state=active):
        return SimpleNamespace(
            flags=lambda:state, name=lambda:name, humanReadableName=lambda:name,
            type=lambda:QNetworkInterface.InterfaceType.Ethernet,
            addressEntries=lambda:[SimpleNamespace(ip=lambda:QHostAddress(ip), netmask=lambda:QHostAddress("255.255.255.0"))],
        )
    monkeypatch.setattr(QNetworkInterface, "allInterfaces", lambda:[
        interface("vEthernet (WSL)", "172.30.32.1"),
        interface("Ethernet", "192.168.0.54"),
        interface("Wi-Fi", "192.168.43.105"),
        interface("Disconnected", "192.168.8.2", flags.IsUp),
        interface("Loopback", "127.0.0.1", active | flags.IsLoopBack),
    ])
    assert [item["ip"] for item in discovery.lan_interfaces()] == ["192.168.0.54", "192.168.43.105"]


def test_advertise_and_listen_on_both_interfaces(monkeypatch):
    monkeypatch.setattr(discovery, "lan_interfaces", lambda:[row("192.168.0.54"), row("192.168.43.105")])
    zc = MagicMock()
    monkeypatch.setattr(discovery, "Zeroconf", MagicMock(return_value=zc))
    browser = MagicMock()
    monkeypatch.setattr(discovery, "ServiceBrowser", MagicMock(return_value=browser))
    peers = PeerManager()
    service = discovery.Discovery({"device_id":"local", "name":"Local"},48732,peers)
    assert set(service.info.parsed_addresses()) == {"192.168.0.54", "192.168.43.105"}
    assert discovery.Zeroconf.call_args.kwargs["interfaces"] == ["192.168.0.54", "192.168.43.105"]
    zc.get_service_info.return_value = SimpleNamespace(
        properties={b"id":b"remote", b"name":b"Remote laptop"},
        parsed_addresses=lambda version:["172.30.32.1", "192.168.43.25"], port=48732,
    )
    service.add_service(zc,discovery.TYPE,"remote")
    assert peers.snapshot()[0]["ip"] == "192.168.43.25"
    zc.get_service_info.return_value.properties[b"id"] = b"local"
    service.add_service(zc,discovery.TYPE,"self")
    assert len(peers.snapshot()) == 1
    service.close();service.close()
    browser.cancel.assert_called_once();zc.close.assert_called_once()


def test_refresh_keeps_manual_entries():
    peers=PeerManager();peers.update("manual:192.168.0.12",{"ip":"192.168.0.12"});peers.update("found",{"ip":"192.168.0.13"})
    peers.clear_discovered()
    assert peers.snapshot()==[{"ip":"192.168.0.12"}]
