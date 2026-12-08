# Audit of uploaded Transfer.zip

## Confirmed source/build findings

- Working source: `Transfer/LANShare_V1_Source/LANShare`.
- A separate `LANShare_UI_Update (1)` directory is an older partial UI copy;
  it is not the project to rebuild.
- Uploaded `ui/main_window.py` has no import/instance/signal connection for
  TransferNotifications. The helper is present on disk but unused.
- Static inspection of BOTH uploaded EXEs found `ui.main_window` and
  `core.discovery` in their embedded archives, but no `ui.transfer_notifications`.
  No uploaded executable was executed during the audit.
- Uploaded `core/transfer_manager.py` already records the actual `saved_path`.
  It is preserved byte-for-byte in the corrected source.
- Uploaded discovery uses `gethostbyname_ex(...)[2]`, first non-loopback address,
  and first service address. This does not select the shared LAN reliably.
- The archive has a one-file `dist/LANShare.exe` and an intermediate
  `build/LANShare_onedir/LANShare.exe`; it has no complete folder distribution
  containing `dist/LANShare/_internal`.

## Changes

- `app/config.py`: visible build identifier; protocol version/ports unchanged.
- `app/lifecycle.py`: guarded discovery restart, interface status and error logs.
  Existing browser server implementation and startup calls are retained.
- `core/discovery.py`: connected-interface enumeration, physical-adapter
  preference with fallback, multi-address advertisement, explicit IPv4 mDNS
  interfaces, shared-subnet peer address choice and exception logging.
- `core/peer_manager.py`: clear discovered records while retaining manual IPs.
- `ui/devices_panel.py`: Refresh devices and on-demand Fix LAN access controls.
- `ui/main_window.py`: connect receive-completion notifications; show build ID.
- `platform_windows/lan_access.py`: separate on-demand app-to-app/mDNS firewall
  setup. It reuses PowerShell utility functions without changing the existing
  browser access helper. Windows approval is required; no silent elevation.
- Both packaging specs: explicit completion/helper imports.
- `packaging/build.ps1`: folder mode by default, tests before build, runtime
  presence checks and a complete folder ZIP; single-file mode remains optional.
- Added regression tests for discovery, firewall scope and actual TLS-to-UI
  completion delivery.

## Preserved

Browser-sharing UI/server/templates/tokens/QR generator, animated tree, smooth
combo, file picker, stylesheet, browser firewall helper, transport protocol,
TLS/certificate verification, receiving verification, transfer manager and
existing JSON data schema are retained. `browser_preservation.json` records
SHA-256 hashes of the protected files checked against the upload.

## Evidence boundaries

Source defects and missing embedded modules are confirmed. An inaccessible
multicast/firewall path on the receiving Windows PC cannot be proved from source
alone. The new code and explicit LAN setup address those likely contributors,
but company rules/router isolation may still block communication. No claim of
Windows hardware validation or a newly produced Windows EXE is made.
