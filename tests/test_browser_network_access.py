"""Read-only firewall diagnosis and constrained repair command coverage."""
import json
import subprocess
from unittest.mock import MagicMock

import pytest

from platform_windows import network_access


def test_timeout_message_never_exposes_the_encoded_command(monkeypatch):
    monkeypatch.setattr(network_access, '_powershell', lambda:'powershell.exe')
    def timeout(command, **kwargs):
        assert kwargs['timeout'] == 8
        raise subprocess.TimeoutExpired(command, kwargs['timeout'])
    monkeypatch.setattr(network_access.subprocess, 'run', timeout)
    with pytest.raises(RuntimeError) as error:
        network_access._run('A' * 8000)
    assert 'too long' in str(error.value)
    assert 'EncodedCommand' not in str(error.value)
    assert len(str(error.value)) < 150


@pytest.mark.parametrize('failure', [
    subprocess.TimeoutExpired(['powershell.exe', '-EncodedCommand', 'A' * 8000], 8),
    RuntimeError('Windows management unavailable'),
])
def test_healthy_server_with_unavailable_diagnostics_is_unverified(monkeypatch, failure):
    monkeypatch.setattr(network_access, '_powershell', lambda:'powershell')
    monkeypatch.setattr(network_access.socket, 'create_connection', MagicMock())
    def fail(_):
        raise failure
    monkeypatch.setattr(network_access, '_run', fail)
    result = network_access.inspect_network('192.168.0.54', 48733)
    assert result['state'] == 'unverified'
    assert 'receiving device' in result['message']
    assert 'EncodedCommand' not in result['message']


@pytest.mark.parametrize('response', ['not JSON', '{}', '{"private":false,"configured":"false"}'])
def test_incomplete_firewall_output_does_not_claim_ready(monkeypatch, response):
    monkeypatch.setattr(network_access, '_powershell', lambda:'powershell')
    monkeypatch.setattr(network_access.socket, 'create_connection', MagicMock())
    monkeypatch.setattr(network_access, '_run', lambda _:response)
    assert network_access.inspect_network('192.168.0.54',48733)['state']=='unverified'


@pytest.mark.parametrize("status,expected", [
    ({"private": False, "configured": False, "profile": "Public", "blocked": ["FileBridge block"]}, "blocked"),
    ({"private": False, "configured": True, "profile": "Public", "blocked": []}, "ready"),
    ({"private": True, "configured": True, "profile": "Private", "blocked": ["Policy block"]}, "blocked"),
    ({"private": False, "configured": False, "blocked": []}, "profile"),
    ({"private": True, "configured": False, "blocked": []}, "needs_rule"),
])
def test_firewall_decisions_use_effective_profile_and_block_precedence(monkeypatch, status, expected):
    monkeypatch.setattr(network_access, "_powershell", lambda: "powershell")
    monkeypatch.setattr(network_access.socket, "create_connection", MagicMock())
    scripts = []
    def run(script):
        scripts.append(script)
        return json.dumps(status)
    monkeypatch.setattr(network_access, "_run", run)
    assert network_access.inspect_network("192.168.0.54", 48733)["state"] == expected
    script = scripts[0]
    assert "ActiveStore" in script
    assert "Get-NetFirewallApplicationFilter" in script
    assert "Get-NetFirewallServiceFilter" in script
    assert "Get-NetFirewallSecurityFilter" in script
    assert "Remove-NetFirewallRule" not in script
    assert "Set-NetConnectionProfile" not in script


def test_server_unreachable_does_not_claim_firewall_is_ready(monkeypatch):
    monkeypatch.setattr(network_access, "_powershell", lambda: "powershell")
    monkeypatch.setattr(network_access.socket, "create_connection", MagicMock(side_effect=OSError("offline")))
    run = MagicMock()
    monkeypatch.setattr(network_access, "_run", run)
    assert network_access.inspect_network("192.168.0.54", 48733)["state"] == "server"
    run.assert_not_called()


def test_repair_only_creates_private_scoped_rule_and_never_removes_blocks(monkeypatch):
    monkeypatch.setattr(network_access, "_powershell", lambda: "powershell")
    commands = []
    monkeypatch.setattr(network_access, "_run", lambda script, **kwargs: commands.append(script))
    network_access.repair_firewall(48733)
    import re, base64
    payload = re.search(r"-EncodedCommand','([^']+)'", commands[0]).group(1)
    elevated = base64.b64decode(payload).decode("utf-16-le")
    assert "Profile = 'Private'" in elevated
    assert "RemoteAddress = 'LocalSubnet'" in elevated
    assert "LocalPort = 48733" in elevated
    assert "Program = " in elevated
    assert "Remove-NetFirewallRule" not in elevated
    assert "Set-NetConnectionProfile" not in elevated
    assert "-WindowStyle Hidden" in commands[0]
