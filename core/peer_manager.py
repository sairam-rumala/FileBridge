"""Concurrent discovery registry, separate from certificate trust."""

import threading


class PeerManager:
    def __init__(self):
        self.lock = threading.Lock()
        self.peers = {}
        self._versions = {}
        self._health = {}
        self._revision = 0
        self._generation = 0

    def update(self, key, peer, generation=None):
        with self.lock:
            if generation is not None and generation != self._generation:
                return
            if self.peers.get(key) == peer:
                return
            old = self.peers.get(key, {})
            if (old.get('device_id'), old.get('addresses'), old.get('port')) != (peer.get('device_id'), peer.get('addresses'), peer.get('port')):
                self._health.pop(key, None)
            self._revision += 1
            self._versions[key] = self._revision
            self.peers[key] = dict(peer)

    def remove(self, key, generation=None):
        with self.lock:
            if generation is not None and generation != self._generation:
                return
            self.peers.pop(key, None)
            self._versions.pop(key, None)
            self._health.pop(key, None)

    def snapshot(self):
        with self.lock:
            result = []
            for key, peer in self.peers.items():
                health = self._health.get(key)
                if health and health['misses'] >= 2:
                    continue
                value = dict(peer)
                if health and health.get('addresses'):
                    value['addresses'] = list(health['addresses'])
                    value['ip'] = value['addresses'][0]
                    value['name'] = health['name']
                result.append(value)
            return result

    def generation(self):
        with self.lock:
            return self._generation

    def presence_candidates(self):
        with self.lock:
            return [(key, dict(peer), self._versions[key]) for key, peer in self.peers.items()
                    if peer.get('presence') == 1][:128]

    def presence_result(self, key, version, responses):
        with self.lock:
            if self._versions.get(key) != version:
                return
            peer = self.peers[key]
            valid = [(address, reply) for address, reply in responses
                     if reply['device_id'] == peer.get('device_id') and reply['port'] == peer.get('port')]
            if valid:
                self._health[key] = dict(misses=0, addresses=list(dict.fromkeys(address for address, _ in valid)), name=valid[0][1]['name'])
            else:
                health = self._health.setdefault(key, dict(misses=0))
                health['misses'] += 1

    def clear_discovered(self):
        """Keep manual-address entries while restarting multicast discovery."""
        with self.lock:
            self._generation += 1
            self.peers = {key: value for key, value in self.peers.items() if key.startswith("manual:")}
            self._versions = {key: value for key, value in self._versions.items() if key in self.peers}
            self._health = {key: value for key, value in self._health.items() if key in self.peers}
