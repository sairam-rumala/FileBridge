"""Bounded availability checks over the existing desktop-transfer port.

Presence is discovery metadata, never a substitute for TLS identity/pairing.
"""
import logging
import json
import socket
import struct
import threading
from concurrent.futures import ThreadPoolExecutor

from core import protocol
from core.discovery import connection_peers, lan_interfaces

MAGIC = b'FILEBRIDGE-PRESENCE/1\n'


def serve_presence(sock, settings, port):
    if protocol.exact(sock, len(MAGIC)) != MAGIC:
        raise ValueError('Invalid presence request')
    protocol.send(sock, 'PRESENCE', device_id=settings['device_id'], name=settings['name'], port=port)


def probe(peer, timeout=1):
    options = dict(timeout=timeout)
    if peer.get('source_ip'):
        options['source_address'] = (peer['source_ip'], 0)
    with socket.create_connection((peer['ip'], peer['port']), **options) as sock:
        sock.settimeout(timeout)
        sock.sendall(MAGIC)
        # Presence replies are tiny; do not accept general transfer-sized frames.
        kind, size = struct.unpack('!cI', protocol.exact(sock, 5))
        if kind != b'J' or not 0 < size <= 2048:
            raise ValueError('Invalid presence response')
        value = json.loads(protocol.exact(sock, size))
        if (not isinstance(value, dict) or value.get('v') != 1 or value.get('type') != 'PRESENCE'
                or not isinstance(value.get('device_id'), str) or not 0 < len(value['device_id']) <= 100
                or not isinstance(value.get('name'), str) or not 0 < len(value['name']) <= 200
                or type(value.get('port')) is not int or not 0 < value['port'] <= 65535):
            raise ValueError('Invalid presence response')
        return value


def routes(peer, interfaces):
    result, seen = [], set()
    for address in (peer.get('addresses') or [peer.get('ip')])[:16]:
        for local in interfaces:
            candidates = connection_peers([dict(peer, addresses=[address])], interfaces,
                                          local.get('kind', 'ethernet'), local['ip'])
            for candidate in candidates:
                key = (candidate['ip'], candidate['source_ip'])
                if key not in seen:
                    seen.add(key)
                    result.append(candidate)
    return result


class PresenceMonitor:
    def __init__(self, peers, stop=None, interval=5, interfaces=lan_interfaces, check=probe, routing=routes):
        self.peers, self.interval = peers, interval
        self.stop = stop if stop is not None else threading.Event()
        self.interfaces, self.check, self.routing = interfaces, check, routing
        self.thread = None

    def _check(self, candidate, interfaces):
        key, peer, version = candidate
        responses = []
        for route in self.routing(peer, interfaces):
            if self.stop.is_set():
                return
            try:
                responses.append((route['ip'], self.check(route)))
            except (OSError, ValueError, ConnectionError):
                pass
        if not self.stop.is_set():
            self.peers.presence_result(key, version, responses)

    def cycle(self, pool):
        interfaces = self.interfaces()
        futures = [pool.submit(self._check, candidate, interfaces) for candidate in self.peers.presence_candidates()]
        for future in futures:
            future.result()

    def _run(self):
        with ThreadPoolExecutor(max_workers=4, thread_name_prefix='FileBridge-presence') as pool:
            while not self.stop.is_set():
                try:
                    self.cycle(pool)
                except Exception:
                    logging.exception('Device availability check failed')
                self.stop.wait(self.interval)

    def start(self):
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def close(self):
        self.stop.set()
        if self.thread:
            self.thread.join(timeout=3)
