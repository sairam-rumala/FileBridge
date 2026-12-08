import base64
import threading
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from core.peer_manager import PeerManager
from platform_windows import lan_access
from app import lifecycle


def test_existing_rules_do_not_elevate(monkeypatch):
    monkeypatch.setattr(lan_access,"_powershell",lambda:"powershell.exe")
    monkeypatch.setattr(lan_access,"_configured",lambda *args:{"private":True,"ready":True})
    run=MagicMock();monkeypatch.setattr(lan_access,"_run",run)
    assert "already configured" in lan_access.fix_lan_access(48732)
    run.assert_not_called()


def test_public_only_does_not_change_profile(monkeypatch):
    monkeypatch.setattr(lan_access,"_powershell",lambda:"powershell.exe")
    monkeypatch.setattr(lan_access,"_configured",lambda *args:{"private":False,"ready":False})
    run=MagicMock();monkeypatch.setattr(lan_access,"_run",run)
    assert "No Private network" in lan_access.fix_lan_access(48732)
    run.assert_not_called()


def test_rules_are_direct_only_and_scoped(monkeypatch):
    monkeypatch.setattr(lan_access,"_powershell",lambda:"powershell.exe")
    states=iter([{"private":True,"ready":False},{"private":True,"ready":True}])
    monkeypatch.setattr(lan_access,"_configured",lambda *args:next(states))
    run=MagicMock();monkeypatch.setattr(lan_access,"_run",run)
    lan_access.fix_lan_access(48732)
    wrapper=run.call_args.args[0]
    assert '-Verb RunAs' in wrapper
    payload=wrapper.split("'-EncodedCommand','")[1].split("'")[0]
    script=base64.b64decode(payload).decode('utf-16-le')
    assert "Protocol = 'TCP'; LocalPort = 48732" in script
    assert "Protocol = 'UDP'; LocalPort = 5353" in script
    assert "Profile = 'Private'" in script and "RemoteAddress = 'LocalSubnet'" in script
    assert "Program = '" in script and '48733' not in script
    assert 'Set-NetConnectionProfile' not in script


def test_discovery_restart_keeps_manual_peers_and_browser(monkeypatch):
    app=lifecycle.Application.__new__(lifecycle.Application)
    app._discovery_lock=threading.RLock();app._discovery_refreshing=False;app._closing=False
    app.transfers=SimpleNamespace(port=48732);app.settings=SimpleNamespace(read=lambda:{"name":"test","device_id":"id"})
    app.discovery=MagicMock();old=app.discovery
    app.browser=object();browser=app.browser
    app.peers=PeerManager();app.peers.update('manual:192.168.0.2',{'ip':'192.168.0.2'});app.peers.update('discovered',{'ip':'192.168.0.3'})
    app.status='App transfer service ready | Discovery unavailable: old | Browser service ready'
    app.background=lambda operation:operation()
    replacement=SimpleNamespace(addresses=['192.168.0.54'])
    monkeypatch.setattr(lifecycle,'Discovery',lambda *args:replacement)
    app.refresh_discovery()
    old.close.assert_called_once();assert app.discovery is replacement
    assert app.peers.snapshot()==[{'ip':'192.168.0.2'}]
    assert app.browser is browser and 'Browser service ready' in app.status
    assert not app._discovery_refreshing
