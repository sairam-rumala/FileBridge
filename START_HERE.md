# LANShare corrected source — 2026.11.03-lan-fix1

This is a complete source project corrected from your uploaded Transfer.zip.
It contains no old EXEs, build outputs, virtual environment or runtime identity data.
Browser sharing, its network selector, blue tree, file picker and browser firewall
helper are unchanged from the upload.

## Problems found

1. `ui/transfer_notifications.py` existed but `ui/main_window.py` never imported it
   or connected it to transfer events. Both uploaded EXEs omit the module from
   their embedded Python archives. The saved-path reporting in your uploaded
   transfer manager was already correct. The completion connection is now fixed.
2. `core/discovery.py` advertised only the first hostname IP and chose the first
   advertised address for each peer. That can pick the WSL/virtual address rather
   than the shared LAN. It now advertises connected LAN IPv4 addresses, explicitly
   listens on those interfaces and prefers peer addresses on a shared subnet.
3. The uploaded folder-mode EXE was under `build/LANShare_onedir`, without its
   accompanying runtime. That is a build intermediate, not the folder to send
   to another computer. The final folder distribution must come from `dist`.

Missing firewall permission or router isolation may also explain one-way device
visibility; the upload alone cannot establish the Windows network-policy cause.

## Build on your Windows development computer

Open PowerShell in this project folder. Install dependencies if necessary:

```powershell
python -m pip install -r requirements.txt
python -m pytest -q
python -m PyInstaller --clean --noconfirm packaging/LANShare_onedir.spec
```

The executable is `dist/LANShare/LANShare.exe`. Its `_internal` folder must stay
beside it. Copy or ZIP the ENTIRE `dist/LANShare` folder, extract it completely
on the receiving computer, and run its LANShare.exe. Python/pip are not required
on the receiving computer.

Alternatively, `./packaging/build.ps1` runs tests, builds folder mode and creates
`dist/LANShare-Windows-Folder.zip`. Use it only if script execution is permitted
by your Windows policy. `./packaging/build.ps1 -Mode SingleFile` builds the
single-file EXE, which has slower extraction startup.

Never distribute the EXE under `build/`. Use the same fresh build on both PCs.
The title bar should show `LANShare — 2026.11.03-lan-fix1`.
Keep each computer's own AppData identity/settings; do not copy them between PCs.

## Test device discovery

1. Start the new build on both computers on the same trusted Private LAN.
2. In Send files, click Refresh devices on both computers. Use it again after
   changing Wi-Fi/Ethernet or the device name. Discovered entries are refreshed;
   manually entered IP entries are retained.
3. If a computer is still missing, click Fix LAN access on EACH computer.
   The check runs only when clicked. If needed, Windows requests administrator
   approval to configure program-specific inbound TCP 48732 and UDP 5353 rules
   on Private networks for local-subnet devices. Browser TCP 48733 is untouched.
4. Click Refresh devices again. If multicast is blocked by the router/company,
   Connect by IP remains available. These firewall rules do not bypass isolation
   or organizational policy, and the app does not change Public profiles.
5. Overview now includes the IPs used by discovery; discovery errors and resolved
   peer IPs are recorded in `%LOCALAPPDATA%/LANShare/logs/lanshare.log`.

## Test completion notification

Send a small file. On the RECEIVING computer, after successful verification:
- A Files received popup shows the exact saved folder.
- Open folder opens that folder.
- Save elsewhere copies and verifies the received folder before removing the
  original, preserving existing destination folders and updating history.
- Failed or rejected transfers do not show a success popup.

## Validation and limits

42 automated tests passed in the review environment. This includes the original
31 tests, real TLS transfers, a real receiver MainWindow completion popup and
save-location/copy-failure tests. Multi-interface discovery and restart behavior
were tested with controlled interface/service data. LAN firewall command scope
and decision paths were checked without executing Windows firewall changes.
One upstream FastAPI/Starlette deprecation warning was emitted; no tests failed.

A Windows EXE was NOT rebuilt here. Native Windows UAC/firewall behavior,
physical two-computer multicast discovery, Explorer opening and Windows EXE
packaging still require validation on your Windows computers.
