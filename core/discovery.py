"""IPv4 mDNS discovery across connected LAN adapters."""

import hashlib
import ipaddress
import logging
import socket

from PySide6.QtNetwork import QNetworkInterface
from zeroconf import IPVersion, ServiceBrowser, ServiceInfo, Zeroconf

TYPE = "_lanshare._tcp.local."


def interface_kind(interface):
    """Classify a usable adapter without changing Windows configuration."""
    name = (interface.humanReadableName() or interface.name()).casefold()
    kinds = QNetworkInterface.InterfaceType
    hotspot = any(marker in name for marker in (
        "wi-fi direct", "wifi direct", "hotspot", "local area connection*",
    ))
    wireless = hotspot or any(marker in name for marker in ("wi-fi", "wifi", "wlan", "wireless"))
    if wireless or interface.type() == kinds.Ieee80211:
        return "wifi", hotspot
    if interface.type() == kinds.Ethernet:
        return "ethernet", False
    return "other", False


def connection_peers(peers, interfaces, mode, source_ip=None):
    """Project each peer onto the selected local network, retaining all addresses."""
    local_rows = [row for row in interfaces if row.get("kind", "ethernet") == mode
                  and (source_ip is None or row["ip"] == source_ip)]
    if not local_rows:
        return []
    own = {row["ip"] for row in interfaces}
    result, seen = [], set()
    for peer in sorted(peers, key=lambda row: bool(row.get("_manual_mode"))):
        manual_mode = peer.get("_manual_mode")
        if manual_mode and manual_mode != mode:
            continue
        addresses = peer.get("addresses") or [peer.get("ip")]
        candidates = []
        for value in addresses:
            try:
                address = ipaddress.IPv4Address(value)
            except (ValueError, TypeError):
                continue
            if str(address) in own or address.is_loopback or address.is_link_local or address.is_multicast or address.is_unspecified:
                continue
            for local in local_rows:
                if address in local["network"]:
                    candidates.append((local["network"].prefixlen, str(address), local["ip"]))
        # An explicitly entered address may be routed beyond the local subnet.
        if not candidates and manual_mode == mode and peer.get("ip") not in own:
            try:
                address = ipaddress.IPv4Address(peer["ip"])
                if (address.is_private and not address.is_loopback and not address.is_link_local
                        and not address.is_unspecified and not address.is_multicast):
                    candidates.append((-1, str(address), local_rows[0]["ip"]))
            except (ValueError, TypeError):
                pass
        if not candidates:
            continue
        _, address, local_ip = max(candidates, key=lambda candidate: candidate[0])
        key = (address, peer["port"])
        if key in seen:
            continue
        seen.add(key)
        result.append(dict(peer, ip=address, source_ip=local_ip, connection_mode=mode))
    return result


def lan_interfaces():
    """Prefer real LAN adapters; do not depend on DNS or internet access."""
    rows = []
    flags_type = QNetworkInterface.InterfaceFlag
    virtual_names = ("vethernet", "vmware", "virtualbox", "vbox", "hyper-v", "wsl", "docker", "loopback")
    for interface in QNetworkInterface.allInterfaces():
        flags = interface.flags()
        if not (flags & flags_type.IsUp and flags & flags_type.IsRunning):
            continue
        if flags & flags_type.IsLoopBack or not flags & flags_type.CanMulticast:
            continue
        name = interface.humanReadableName() or interface.name()
        kind, hotspot = interface_kind(interface)
        virtual = interface.type() == QNetworkInterface.InterfaceType.Virtual or any(
            marker in name.lower() for marker in virtual_names
        )
        for entry in interface.addressEntries():
            try:
                address = ipaddress.IPv4Address(entry.ip().toString())
                if address.is_loopback or address.is_link_local or address.is_unspecified or address.is_multicast:
                    continue
                network = ipaddress.IPv4Network(f"{address}/{entry.netmask().toString()}", strict=False)
            except (ValueError, TypeError):
                continue
            row = dict(ip=str(address), network=network, name=name, virtual=virtual,
                       kind=kind, hotspot=hotspot)
            if not any(old["ip"] == row["ip"] for old in rows):
                rows.append(row)
    physical = [row for row in rows if not row["virtual"] or row["hotspot"]]
    return physical or rows


def local_ip():
    """Compatibility helper; direct discovery advertises all selected addresses."""
    rows = lan_interfaces()
    return rows[0]["ip"] if rows else "127.0.0.1"


def peer_address(addresses, interfaces):
    """Prefer a peer address on the most specific shared local subnet."""
    local = {row["ip"] for row in interfaces}
    candidates = []
    for text in addresses:
        try:
            address = ipaddress.IPv4Address(text)
        except ValueError:
            continue
        if str(address) in local or address.is_loopback or address.is_link_local or address.is_unspecified or address.is_multicast:
            continue
        prefix = max((row["network"].prefixlen for row in interfaces if address in row["network"]), default=-1)
        candidates.append((prefix, str(address)))
    candidates.sort(key=lambda item: item[0], reverse=True)
    return candidates[0][1] if candidates else None


class Discovery:
    def __init__(self, settings, port, peers, interfaces=None):
        self.peers, self.settings = peers, settings
        self.generation = peers.generation()
        self.interfaces = lan_interfaces() if interfaces is None else interfaces
        self.addresses = [row["ip"] for row in self.interfaces]
        self.closed = False
        self.browser = None
        if not self.addresses:
            raise RuntimeError("No connected multicast-capable IPv4 LAN adapter. Connect Ethernet/Wi-Fi and click Refresh devices.")
        self.zc = Zeroconf(interfaces=self.addresses, ip_version=IPVersion.V4Only)
        host = hashlib.sha256(settings["device_id"].encode()).hexdigest()[:16]
        self.info = ServiceInfo(
            TYPE,
            settings["device_id"] + "." + TYPE,
            server=f"lanshare-{host}.local.",
            addresses=[socket.inet_aton(address) for address in self.addresses],
            port=port,
            properties={"id": settings["device_id"], "name": settings["name"], "version": "1", "presence": "1"},
        )
        try:
            self.zc.register_service(self.info, allow_name_change=True)
            self.browser = ServiceBrowser(self.zc, TYPE, listener=self)
        except Exception:
            self.zc.close()
            raise
        logging.info("Discovery listening/advertising on %s", ", ".join(self.addresses))

    def add_service(self, zc, service_type, name):
        if self.closed:
            return
        try:
            info = zc.get_service_info(service_type, name, timeout=1500)
            if not info or self.closed:
                return
            ident = info.properties.get(b"id", b"").decode()
            if not ident or ident == self.settings["device_id"]:
                return
            addresses = info.parsed_addresses(IPVersion.V4Only)
            address = peer_address(addresses, self.interfaces)
            if address:
                self.peers.update(name, dict(
                    name=info.properties.get(b"name", b"Unknown").decode(),
                    device_id=ident, ip=address, port=info.port,
                    addresses=list(addresses),
                    presence=1 if info.properties.get(b'presence') == b'1' else 0,
                ), generation=self.generation)
                logging.info("Discovered %s at %s:%s", name, address, info.port)
        except Exception:
            logging.exception("Could not resolve discovered service %s", name)

    def update_service(self, zc, service_type, name):
        self.add_service(zc, service_type, name)

    def remove_service(self, zc, service_type, name):
        if not self.closed:
            self.peers.remove(name, generation=self.generation)

    def close(self):
        if self.closed:
            return
        self.closed = True
        try:
            if self.browser:
                self.browser.cancel()
            self.zc.unregister_service(self.info)
        finally:
            self.zc.close()
