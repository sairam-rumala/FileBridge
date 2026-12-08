"""Actionable local-network troubleshooting."""

GUIDANCE = (
    "Allow LANShare on Private networks in Windows Firewall. TCP 48732 handles app transfers; "
    "TCP 48733 handles browser downloads; UDP 5353 handles discovery. "
    "If multicast is blocked, enter the peer IPv4 address manually. "
    "Guest Wi-Fi isolation and VLAN rules may prevent connections."
)
