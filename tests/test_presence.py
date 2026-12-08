"""Live disconnect/reconnect, stale discovery, browser expiry and UI refresh."""
import ipaddress
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from PySide6.QtTest import QTest

from app.events import Events
from app import lifecycle
from browser_share.nearby import NearbyBrowsers, JoinBody
from core.peer_manager import PeerManager
from core.presence import PresenceMonitor, probe, routes
from core.security import Identity
from core.transfer_manager import TransferManager
from storage.settings_manager import SettingsManager
from storage.device_manager import DeviceManager
from storage.history_manager import HistoryManager
from ui.main_window import MainWindow
from ui import devices_panel


def wait(condition, qapp=None, timeout=8):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if qapp:
            qapp.processEvents()
        if condition():
            return
        time.sleep(.02)
    raise AssertionError('Timed out waiting for device availability')


def manager(root, port=0):
    settings = SettingsManager(root)
    settings.update(lambda values: values.update(name='Laptop A'))
    history, emitted = HistoryManager(root), []
    value = TransferManager(Identity(root, settings.read()['device_id']), settings,
        DeviceManager(root), history,
        lambda *_: pytest.fail('Presence must not ask to pair'),
        lambda *_: pytest.fail('Presence must not offer files'), emitted.append, port=port)
    return value, emitted


def remote(value):
    return dict(device_id=value.settings.read()['device_id'], name='Laptop A',
                ip='192.168.0.25', addresses=['192.168.0.25'], port=value.port, presence=1)


def reply(peer, name='Laptop A'):
    return dict(device_id=peer['device_id'], port=peer['port'], name=name)


def test_presence_works_with_four_busy_transfer_slots_and_creates_no_activity(tmp_path):
    server, emitted = manager(tmp_path)
    try:
        for _ in range(4):
            assert server.slots.acquire(False)
        result = probe(dict(ip='127.0.0.1', port=server.port))
        assert result['device_id'] == server.settings.read()['device_id']
        assert result['name'] == 'Laptop A'
        server.settings.update(lambda values: values.update(name='Renamed laptop'))
        assert probe(dict(ip='127.0.0.1', port=server.port))['name'] == 'Renamed laptop'
        assert not emitted and not server.history.read() and not server.active
    finally:
        server.close()


def test_live_monitor_hides_disconnected_pc_and_restores_it_without_restart(tmp_path):
    server, emitted = manager(tmp_path)
    port = server.port
    peers = PeerManager()
    peers.update('laptop', remote(server))
    monitor = PresenceMonitor(peers, interval=.05, interfaces=lambda: [],
        routing=lambda peer, _: [dict(peer)],
        check=lambda peer: probe(dict(peer, ip='127.0.0.1'), timeout=.2))
    try:
        monitor.start()
        wait(lambda: peers._health.get('laptop', {}).get('misses') == 0)
        server.close()
        wait(lambda: peers.snapshot() == [])
        assert not server.history.read() and not emitted
        server, emitted = manager(tmp_path, port=port)
        server.settings.update(lambda values: values.update(name='Reconnected laptop'))
        wait(lambda: bool(peers.snapshot()) and peers.snapshot()[0]['name'] == 'Reconnected laptop')
        assert not server.history.read() and not emitted
    finally:
        monitor.close()
        server.close()


def test_transient_failure_stale_results_and_reused_ip_do_not_resurrect_old_device():
    peers = PeerManager()
    peer = dict(device_id='first', name='First', ip='192.168.0.25', addresses=['192.168.0.25'], port=48732, presence=1)
    peers.update('same-service', peer)
    key, _, version = peers.presence_candidates()[0]
    peers.presence_result(key, version, [])
    assert peers.snapshot()
    peers.presence_result(key, version, [])
    assert not peers.snapshot()
    replacement = dict(peer, device_id='second', name='Second')
    peers.update(key, replacement)
    peers.presence_result(key, version, [(peer['ip'], reply(peer))])
    assert peers.snapshot()[0]['device_id'] == 'second'
    current = peers.presence_candidates()[0][2]
    peers.presence_result(key, current, [(peer['ip'], reply(peer))])
    peers.presence_result(key, current, [(peer['ip'], reply(peer))])
    assert not peers.snapshot()
    peers.presence_result(key, current, [(replacement['ip'], reply(replacement, 'New name'))])
    assert peers.snapshot()[0]['name'] == 'New name'


def test_old_discovery_generation_cannot_remove_or_reinsert_new_list():
    peers = PeerManager()
    generation = peers.generation()
    peers.update('service', dict(name='Old'), generation=generation)
    peers.update('manual:ethernet:192.168.0.8', dict(name='Manual'))
    peers.clear_discovered()
    peers.update('service', dict(name='New'), generation=peers.generation())
    peers.remove('service', generation=generation)
    peers.update('service', dict(name='Old callback'), generation=generation)
    assert {peer['name'] for peer in peers.snapshot()} == {'New', 'Manual'}


def test_only_responsive_addresses_are_shown_without_losing_recovery_candidates():
    peers = PeerManager()
    peer = dict(name='Laptop', device_id='laptop', ip='192.168.0.25',
                addresses=['192.168.0.25', '192.168.43.25'], port=48732, presence=1)
    peers.update('laptop', peer)
    key, _, version = peers.presence_candidates()[0]
    peers.presence_result(key, version, [('192.168.43.25', reply(peer))])
    assert peers.snapshot()[0]['addresses'] == ['192.168.43.25']
    assert peers.presence_candidates()[0][1]['addresses'] == peer['addresses']


def test_presence_routes_are_bound_to_each_available_local_adapter():
    rows = [dict(ip=ip, kind=kind, network=ipaddress.ip_network(ip+'/24', strict=False))
            for ip, kind in [('192.168.0.54', 'ethernet'), ('192.168.43.105', 'wifi')]]
    peer = dict(port=48732, addresses=['192.168.0.25', '192.168.43.25', '127.0.0.1'], ip='192.168.0.25')
    assert {(route['ip'], route['source_ip']) for route in routes(peer, rows)} == {
        ('192.168.0.25', '192.168.0.54'), ('192.168.43.25', '192.168.43.105')}


def browser_request(key='secret'):
    return SimpleNamespace(client=SimpleNamespace(host='192.168.0.25'),
        url=SimpleNamespace(hostname='192.168.0.54'), headers={'authorization':'Bearer '+key})


def test_browser_receiver_expires_and_reappears_without_restarting(monkeypatch):
    now = [100.]
    monkeypatch.setattr('browser_share.nearby.time.monotonic', lambda: now[0])
    running = [True]
    routes_app = SimpleNamespace(get=lambda _: lambda value: value, post=lambda _: lambda value: value)
    server = SimpleNamespace(app=routes_app, port=48733, is_running=lambda: running[0])
    nearby = NearbyBrowsers(server)
    nearby.clients['phone'] = dict(key='secret', name='Phone', ip='192.168.0.25',
        source_ip='192.168.0.54', seen=100., expires=1000., offer=None, busy=False)
    assert nearby.snapshot()
    now[0] = 113.
    assert nearby.snapshot() == []
    nearby.poll('phone', browser_request())
    assert nearby.snapshot()
    running[0] = False
    assert nearby.snapshot() == []
    running[0] = True
    with pytest.raises(HTTPException):
        nearby.leave('phone', browser_request('wrong'))
    assert nearby.snapshot()
    nearby.leave('phone', browser_request())
    assert nearby.snapshot() == []


def test_real_window_timer_removes_stale_selected_device_and_updates_name(qapp, tmp_path, monkeypatch):
    rows = [dict(ip='192.168.0.54', name='Ethernet', kind='ethernet', network=ipaddress.ip_network('192.168.0.0/24'))]
    monkeypatch.setattr(devices_panel, 'lan_interfaces', lambda: rows)
    peers = PeerManager()
    peer = dict(name='Laptop A', device_id='laptop', ip='192.168.0.25', addresses=['192.168.0.25'], port=48732, presence=1)
    peers.update('laptop', peer)
    browser = SimpleNamespace(port=48733, sessions={}, snapshot=lambda:dict(state='stopped',running=False,message='Test'), download_completed=lambda _:False,share_active=lambda _:False)
    app = SimpleNamespace(events=Events(), settings=SettingsManager(tmp_path), history=HistoryManager(tmp_path),
        identity=SimpleNamespace(fingerprint='a'*64), peers=peers, status='Test', transfers=None, browser=browser,
        start=lambda:None,close=lambda:None)
    window = MainWindow(app)
    window.timer.setInterval(20)
    window.share._health_timer.stop()
    try:
        window.devices.list.setCurrentRow(0)
        key, _, version = peers.presence_candidates()[0]
        peers.presence_result(key, version, [])
        peers.presence_result(key, version, [])
        wait(lambda: window.devices.list.count() == 0, qapp)
        with pytest.raises(ValueError, match='Select a receiving'):
            window.devices.selected()
        peers.presence_result(key, version, [(peer['ip'], reply(peer, 'Renamed laptop'))])
        wait(lambda: window.devices.list.count() == 1, qapp)
        assert 'Renamed laptop' in window.devices.list.item(0).text()
        assert window.devices.list.currentRow() == -1
    finally:
        window.close(); window.deleteLater(); qapp.processEvents()


@pytest.mark.parametrize('change', ['name', 'adapter'])
def test_automatic_discovery_detects_adapter_and_name_changes_without_ui_error(monkeypatch, change):
    app = lifecycle.Application.__new__(lifecycle.Application)
    settings = dict(name='New name',device_id='local')
    rows = [dict(ip='192.168.1.3',network=ipaddress.ip_network('192.168.1.0/24'))]
    app.settings = SimpleNamespace(read=lambda:settings)
    old_rows = [dict(ip='192.168.0.3',network=ipaddress.ip_network('192.168.0.0/24'))] if change == 'adapter' else rows
    app.discovery = SimpleNamespace(closed=False,settings=dict(name='Old name' if change == 'name' else 'New name'),interfaces=old_rows)
    app._last_discovery_attempt = None;app._last_discovery_at=0
    ticks = iter([False, True])
    app._maintenance_stop = SimpleNamespace(wait=lambda _:next(ticks))
    calls=[]
    app.refresh_discovery=lambda **kwargs:calls.append(kwargs)
    monkeypatch.setattr(lifecycle,'lan_interfaces',lambda:rows)
    app._maintain_discovery()
    assert calls == [dict(automatic=True)]


def test_late_hotspot_result_cannot_replace_a_new_adapters_devices(qapp, monkeypatch):
    rows = [dict(ip='192.168.43.1', name='Wi-Fi', kind='wifi', network=ipaddress.ip_network('192.168.43.0/24'))]
    monkeypatch.setattr(devices_panel, 'lan_interfaces', lambda: rows)
    monkeypatch.setattr(devices_panel.DevicesPanel, '_check_hotspot', lambda *args, **kwargs:None)
    panel = devices_panel.DevicesPanel(SimpleNamespace(peers=PeerManager()))
    try:
        panel._hotspot_finished(dict(source='192.168.43.1', clients=[dict(name='Old phone',device_id='old',ip='192.168.43.25',addresses=['192.168.43.25'],port=0,receiver_kind='hotspot')],message='Old network'))
        assert len(panel.peers) == 1
        rows[:] = [dict(ip='192.168.44.1', name='Wi-Fi', kind='wifi', network=ipaddress.ip_network('192.168.44.0/24'))]
        panel.refresh()
        assert panel.peers == []
        panel._hotspot_finished(dict(source='192.168.43.1',clients=[dict(name='Old phone')],message='Late result'))
        assert panel.peers == [] and panel._hotspot_clients == []
    finally:
        panel.close(); panel.deleteLater(); qapp.processEvents()
