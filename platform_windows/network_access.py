"""On-demand Windows firewall setup for browser sharing."""

import base64
import hashlib
import ipaddress
import json
import logging
import os
from pathlib import Path
import socket
import subprocess
import sys


def _quote(value):
    """Safely quote a PowerShell string."""
    return "'" + str(value).replace("'", "''") + "'"


def _encoded(script):
    return base64.b64encode(
        script.encode("utf-16-le")
    ).decode("ascii")


def _powershell():
    if sys.platform != "win32":
        raise RuntimeError(
            "Automatic firewall setup is available on Windows only."
        )

    path = (
        Path(os.environ["SystemRoot"])
        / "System32/WindowsPowerShell/v1.0/powershell.exe"
    )
    return str(path)


INSPECTION_TIMEOUT = 8


def unverified_access():
    return {
        "state": "unverified",
        "message": "Windows firewall access could not be checked. You can create a link; test it on the receiving device. Use Fix network access if it cannot connect.",
    }


def _run(script, timeout=INSPECTION_TIMEOUT):
    try:
        result = subprocess.run(
            [
                _powershell(),
                "-NoProfile",
                "-NonInteractive",
                "-EncodedCommand",
                _encoded(script),
            ],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        raise RuntimeError("Windows network inspection took too long. Please try again later.") from None

    if result.returncode:
        detail = (
            result.stderr.strip()
            or result.stdout.strip()
        )
        raise RuntimeError(
            detail
            or "Windows could not complete the network check."
        )

    return result.stdout.strip()


def _settings(port):
    port = int(port)

    if not 1 <= port <= 65535:
        raise ValueError("Invalid browser port.")

    program = str(Path(sys.executable).resolve())

    digest = hashlib.sha256(
        program.casefold().encode()
    ).hexdigest()[:12]

    name = f"LANShare-Browser-{port}-{digest}"

    return port, program, name


def inspect_network(address, port):
    """Read-only check; does not prove receiver connectivity."""
    _powershell()

    address = str(ipaddress.IPv4Address(address))
    port, program, name = _settings(port)

    try:
        with socket.create_connection(
            (address, port),
            timeout=2,
        ):
            pass
    except OSError:
        return {
            "state": "server",
            "message": (
                "The browser server is not reachable at the selected "
                "IP and port. Check the adapter selection and restart "
                "LANShare."
            ),
        }

    script = f"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)

$entry = Get-NetIPAddress -AddressFamily IPv4 -IPAddress {_quote(address)} -ErrorAction SilentlyContinue |
    Select-Object -First 1

if (-not $entry) {{
    throw 'The selected IP is no longer assigned to this computer. Refresh the adapter list.'
}}

$profile = Get-NetConnectionProfile -InterfaceIndex $entry.InterfaceIndex -ErrorAction SilentlyContinue |
    Select-Object -First 1

$private = $profile -and ([string]$profile.NetworkCategory -eq 'Private')

$category = if ($profile) {{ [string]$profile.NetworkCategory }} else {{ 'Unknown' }}
$profileName = if ($category -eq 'DomainAuthenticated') {{ 'Domain' }} else {{ $category }}
$profileMask = switch ($profileName) {{ 'Domain' {{1}} 'Private' {{2}} 'Public' {{4}} default {{0}} }}
$valid = $false
$blocked = @()

function Matches-Port($values) {{
    foreach ($value in @($values)) {{
        if ([string]$value -eq 'Any' -or [string]$value -eq '{port}') {{ return $true }}
        if ([string]$value -match '^([0-9]+)-([0-9]+)$') {{
            if ({port} -ge [int]$Matches[1] -and {port} -le [int]$Matches[2]) {{ return $true }}
        }}
    }}
    return $false
}}

# Examine effective rules for this executable, including explicit blocks.
$rules = @(Get-NetFirewallApplicationFilter -PolicyStore ActiveStore |
    Where-Object {{ $_.Program -eq {_quote(program)} -or $_.Program -eq 'Any' }} |
    Get-NetFirewallRule | Where-Object {{ [string]$_.Enabled -eq 'True' -and [string]$_.Direction -eq 'Inbound' }})
foreach ($rule in $rules) {{
    if (([int]$rule.Profile -band $profileMask) -eq 0) {{ continue }}
    $application = $rule | Get-NetFirewallApplicationFilter
    if ($application.Package -and [string]$application.Package -ne 'Any') {{ continue }}
    $ports = $rule | Get-NetFirewallPortFilter
    if ([string]$ports.Protocol -notin @('TCP','6','Any','256') -or -not (Matches-Port $ports.LocalPort)) {{ continue }}
    $service = $rule | Get-NetFirewallServiceFilter
    if ([string]$service.Service -ne 'Any') {{ continue }}
    $scope = $rule | Get-NetFirewallAddressFilter
    $interfaces = $rule | Get-NetFirewallInterfaceFilter
    $types = $rule | Get-NetFirewallInterfaceTypeFilter
    if (@($scope.LocalAddress) -notcontains 'Any' -and @($scope.LocalAddress) -notcontains {_quote(address)}) {{ continue }}
    if (@($interfaces.InterfaceAlias) -notcontains 'Any' -and @($interfaces.InterfaceAlias) -notcontains $entry.InterfaceAlias) {{ continue }}
    $security = $rule | Get-NetFirewallSecurityFilter
    if ([string]$rule.Action -eq 'Block') {{
        # Receiver IP is unknown: conservatively flag matching restricted blocks.
        $blocked += [string]$rule.DisplayName
    }} elseif ([string]$rule.Action -eq 'Allow' -and
        (@($scope.RemoteAddress) -contains 'Any' -or @($scope.RemoteAddress) -contains 'LocalSubnet') -and
        @($ports.RemotePort) -contains 'Any' -and
        [string]$types.InterfaceType -eq 'Any' -and
        [string]$security.Authentication -eq 'NotRequired' -and
        [string]$security.Encryption -eq 'NotRequired') {{
        $valid = $true
    }}
}}
$policy = if ($profileMask) {{ Get-NetFirewallProfile -PolicyStore ActiveStore -Name $profileName }} else {{ $null }}
if ($policy -and [string]$policy.Enabled -eq 'False') {{ $valid = $true; $blocked = @() }}
if ($policy -and [string]$policy.Enabled -ne 'False' -and [string]$policy.AllowInboundRules -eq 'False') {{
    $blocked += 'Windows policy blocks incoming connections even when allow rules exist'
}}

@{{
    private = [bool]$private
    configured = [bool]$valid
    profile = $profileName
    blocked = @($blocked)
}} | ConvertTo-Json -Compress
"""

    try:
        status = json.loads(_run(script))
        if not isinstance(status, dict) or not {"private", "configured"} <= status.keys():
            raise ValueError('Incomplete Windows network inspection')
        if type(status['private']) is not bool or type(status['configured']) is not bool:
            raise ValueError('Invalid Windows network inspection flags')
    except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as error:
        logging.warning('Windows firewall inspection unavailable: %s', type(error).__name__)
        return unverified_access()

    if status.get("blocked"):
        return {
            "state": "blocked",
            "message": (
                "Windows has an incoming block rule that may apply to this FileBridge executable "
                f"on the {status.get('profile', 'current')} network. An allow rule cannot override it. "
                "Review the blocking rule in Windows Firewall; FileBridge will not remove it automatically."
            ),
        }

    if status["configured"]:
        return {
            "state": "ready",
            "message": "Local server responds; Windows has an applicable allow rule. "
                       "Open the link on the receiving device to verify network access.",
        }

    if not status["private"]:
        return {
            "state": "profile",
            "message": (
                "The selected connection is not a Private network. "
                "If it is a trusted LAN, change its Windows network "
                "profile to Private, then retry. FileBridge will not "
                "change the profile automatically."
            ),
        }

    return {
        "state": "needs_rule",
        "message": (
            "This FileBridge executable needs a Private-network browser-sharing rule. "
            "Use Fix network access; Windows may request approval."
        ),
    }


def repair_firewall(port):
    """Request administrator approval and configure our own rule."""
    powershell = _powershell()
    port, program, name = _settings(port)

    elevated_script = f"""
$ErrorActionPreference = 'Stop'

try {{
    $options = @{{
        PolicyStore = 'PersistentStore'
        Name = {_quote(name)}
        Program = {_quote(program)}
        Direction = 'Inbound'
        Action = 'Allow'
        Enabled = 'True'
        Profile = 'Private'
        Protocol = 'TCP'
        LocalPort = {port}
        RemotePort = 'Any'
        LocalAddress = 'Any'
        RemoteAddress = 'LocalSubnet'
        InterfaceAlias = 'Any'
        InterfaceType = 'Any'
        EdgeTraversalPolicy = 'Block'
    }}

    $rule = Get-NetFirewallRule -PolicyStore PersistentStore -Name {_quote(name)} -ErrorAction SilentlyContinue

    if ($rule) {{
        Set-NetFirewallRule @options | Out-Null
    }} else {{
        New-NetFirewallRule @options -DisplayName 'LANShare browser sharing (Private LAN)' | Out-Null
    }}

    exit 0
}} catch {{
    exit 1
}}
"""

    payload = _encoded(elevated_script)

    wrapper = f"""
$ErrorActionPreference = 'Stop'

try {{
    $process = Start-Process -FilePath {_quote(powershell)} -Verb RunAs -WindowStyle Hidden -Wait -PassThru -ArgumentList '-NoProfile','-NonInteractive','-EncodedCommand','{payload}'

    if ($process.ExitCode -ne 0) {{
        throw 'Windows could not configure the LANShare rule. Contact your administrator if the computer is managed.'
    }}
}} catch {{
    [Console]::Error.WriteLine(
        'Administrator approval was cancelled, denied, or the firewall update failed. ' +
        $_.Exception.Message
    )
    exit 1
}}
"""

    _run(wrapper, timeout=None)
