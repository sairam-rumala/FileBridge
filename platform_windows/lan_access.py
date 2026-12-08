"""On-demand, app-scoped access rules for direct transfers and mDNS only."""

import hashlib
import json
from pathlib import Path
import sys
from platform_windows.network_access import _encoded, _powershell, _quote, _run


def _configuration(port):
    port = int(port)
    if not 1 <= port <= 65535:
        raise ValueError("Invalid app-transfer port")
    program = str(Path(sys.executable).resolve())
    digest = hashlib.sha256(program.casefold().encode()).hexdigest()[:12]
    prefix = f"LANShare-Direct-{digest}"
    return program, [(f"{prefix}-TCP-{port}", "TCP", port), (f"{prefix}-UDP-5353", "UDP", 5353)]


def _configured(program, rules):
    checks = []
    for name, protocol, port in rules:
        checks.append(f"""
$r = Get-NetFirewallRule -PolicyStore PersistentStore -Name {_quote(name)} -ErrorAction SilentlyContinue
if (-not $r) {{ $ready = $false }} else {{
    $app = $r | Get-NetFirewallApplicationFilter
    $p = $r | Get-NetFirewallPortFilter
    $a = $r | Get-NetFirewallAddressFilter
    $i = $r | Get-NetFirewallInterfaceFilter
    $t = $r | Get-NetFirewallInterfaceTypeFilter
    if (-not (([string]$r.Enabled -eq 'True') -and ([string]$r.Direction -eq 'Inbound') -and
        ([string]$r.Action -eq 'Allow') -and ([string]$r.Profile -eq 'Private') -and
        ($app.Program -eq {_quote(program)}) -and ([string]$p.Protocol -in @('{protocol}','{'6' if protocol == 'TCP' else '17'}')) -and
        ([string]$p.LocalPort -eq '{port}') -and ((@($a.RemoteAddress) -join ',') -eq 'LocalSubnet') -and
        ((@($a.LocalAddress) -join ',') -eq 'Any') -and ((@($i.InterfaceAlias) -join ',') -eq 'Any') -and
        ([string]$t.InterfaceType -eq 'Any'))) {{ $ready = $false }}
}}
""")
    script = """
$ErrorActionPreference = 'Stop'
$private = @(Get-NetConnectionProfile | Where-Object { [string]$_.NetworkCategory -eq 'Private' }).Count -gt 0
$ready = $true
""" + "\n".join(checks) + "\n@{ private = [bool]$private; ready = [bool]$ready } | ConvertTo-Json -Compress"
    return json.loads(_run(script))


def fix_lan_access(port):
    """Only called by the user's Fix LAN access button; UAC is never bypassed."""
    powershell = _powershell()
    program, rules = _configuration(port)
    status = _configured(program, rules)
    if not status["private"]:
        return "No Private network was found. If your Ethernet/Wi-Fi is trusted, set that connection to Private in Windows Settings and retry. LANShare has not changed its profile."
    if status["ready"]:
        return "LANShare's direct-transfer and discovery rules are already configured. Click Refresh devices. These rules apply on Private networks; router isolation or a company blocking policy may still prevent access."
    commands = []
    for name, protocol, number in rules:
        commands.append(f"""
$options = @{{
    PolicyStore = 'PersistentStore'; Name = {_quote(name)}; Program = {_quote(program)};
    Direction = 'Inbound'; Action = 'Allow'; Enabled = 'True'; Profile = 'Private';
    Protocol = '{protocol}'; LocalPort = {number}; RemotePort = 'Any';
    LocalAddress = 'Any'; RemoteAddress = 'LocalSubnet';
    InterfaceAlias = 'Any'; InterfaceType = 'Any'; EdgeTraversalPolicy = 'Block'
}}
if (Get-NetFirewallRule -PolicyStore PersistentStore -Name {_quote(name)} -ErrorAction SilentlyContinue) {{
    Set-NetFirewallRule @options | Out-Null
}} else {{
    New-NetFirewallRule @options -DisplayName 'LANShare direct transfer / discovery (Private LAN)' | Out-Null
}}
""")
    elevated = "$ErrorActionPreference='Stop'\ntry {\n" + "\n".join(commands) + "\nexit 0\n} catch { exit 1 }"
    wrapper = f"""
$ErrorActionPreference = 'Stop'
try {{
    $p = Start-Process -FilePath {_quote(powershell)} -Verb RunAs -Wait -PassThru -ArgumentList '-NoProfile','-NonInteractive','-EncodedCommand','{_encoded(elevated)}'
    if ($p.ExitCode -ne 0) {{ throw 'Windows could not update the direct-transfer firewall rules.' }}
}} catch {{
    [Console]::Error.WriteLine('Administrator approval was cancelled/denied, or Windows blocked the update. ' + $_.Exception.Message)
    exit 1
}}
"""
    _run(wrapper, timeout=None)
    if not _configured(program, rules)["ready"]:
        raise RuntimeError("The expected LANShare rules could not be verified. Check with your administrator.")
    return "Direct-transfer TCP and discovery UDP rules are configured for LANShare on Private local networks. Click Refresh devices on both computers. This does not confirm end-to-end access through your router."
