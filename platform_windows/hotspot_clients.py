"""Read Windows' own hotspot-client list; no port scans or system changes."""
import ipaddress
import json
import re
import sys
from platform_windows.network_access import _run


SCRIPT = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Networking.Connectivity.NetworkInformation,Windows.Networking.Connectivity,ContentType=WindowsRuntime]
$null = [Windows.Networking.NetworkOperators.NetworkOperatorTetheringManager,Windows.Networking.NetworkOperators,ContentType=WindowsRuntime]
$profiles = @([Windows.Networking.Connectivity.NetworkInformation]::GetConnectionProfiles())
$neighbors = @(Get-NetNeighbor -AddressFamily IPv4 -ErrorAction SilentlyContinue)
$rows = @()
$readable = $false
$active = $false
foreach ($profile in $profiles) {
    try {
        $manager = [Windows.Networking.NetworkOperators.NetworkOperatorTetheringManager]::CreateFromConnectionProfile($profile)
        if ([string]$manager.TetheringOperationalState -ne 'On') { continue }
        $active = $true
        $clients = @($manager.GetTetheringClients())
        $readable = $true
        foreach ($client in $clients) {
            $mac = ([string]$client.MacAddress).Replace(':','-').ToLowerInvariant()
            $hosts = @($client.HostNames | ForEach-Object { [string]$_.CanonicalName })
            $ips = @($hosts | Where-Object { $_ -match '^\d+\.\d+\.\d+\.\d+$' })
            if ($ips.Count -eq 0) {
                $ips = @($neighbors | Where-Object { ([string]$_.LinkLayerAddress).ToLowerInvariant() -eq $mac } | ForEach-Object { [string]$_.IPAddress })
            }
            $rows += @{mac=$mac; hosts=$hosts; ips=$ips}
        }
    } catch { }
}
@{active=$active; readable=$readable; clients=@($rows)} | ConvertTo-Json -Depth 5 -Compress
"""


def connected_hotspot_clients():
    if sys.platform != "win32":
        return {"clients": [], "message": "Automatic hotspot listing requires Windows. Use Connect phone / tablet."}
    result = json.loads(_run(SCRIPT, timeout=12))
    rows, seen = [], set()
    for item in result.get("clients", [])[:64]:
        mac = str(item.get("mac", "")).lower().replace(":", "-")
        if not re.fullmatch(r"(?:[0-9a-f]{2}-){5}[0-9a-f]{2}", mac) or mac in seen:
            continue
        seen.add(mac)
        addresses = []
        for value in item.get("ips", []):
            try:
                ip = ipaddress.IPv4Address(value)
                if not (ip.is_loopback or ip.is_link_local or ip.is_unspecified or ip.is_multicast):
                    addresses.append(str(ip))
            except (ValueError, TypeError):
                pass
        names = [" ".join(str(v).split())[:64] for v in item.get("hosts", [])
                 if str(v) not in addresses]
        rows.append(dict(name=names[0] if names else "Hotspot device " + mac[-5:].upper(),
                         device_id="hotspot:" + mac, addresses=addresses,
                         ip=addresses[0] if addresses else "", port=0,
                         receiver_kind="hotspot", mac=mac))
    if result.get("readable"):
        message = "Hotspot devices listed by Windows. Connect their browser to receive files."
    elif result.get("active"):
        message = "Windows could not read hotspot clients. Use Connect phone / tablet."
    else:
        message = "No readable PC-hosted hotspot. For shared Wi-Fi or a phone hotspot, use Connect phone / tablet."
    return {"clients": rows, "message": message}
