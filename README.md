# FileBridge

FileBridge is a Windows desktop app for sharing files and folders over a local network. It supports computer-to-computer transfers over Ethernet, Wi-Fi or a hotspot, plus downloads through a phone, tablet or computer browser. These flows use local connections without a cloud account or cloud file storage.

Updated **17 November 2026** from the source in this folder. This is a basic source overview, not a completed hardware or security audit. `START_HERE.md`, `AUDIT_REPORT.md`, `validation.json` and `UPDATE_NOTES/` contain historical setup/review information; some names, paths and feature descriptions there predate the current code. Use this README for the current overview and build paths.

## Current app

FileBridge now allows one instance per Windows user/runtime directory. Opening it
again signals the existing window to show or restore and exits before creating
another set of services. The startup lock is released on exit and supports
reopening after a terminated process.

The Python/PySide6 interface has six sidebar pages:

| Page | Purpose |
| --- | --- |
| Overview | Device information, nearby computers, activity, service status and network adapters. |
| Local sharing | Choose Ethernet or Wi-Fi / Hotspot, select an adapter and receiver, add files/folders, and send. |
| Transfers | Approve incoming pairing/transfer requests, follow desktop transfer progress, cancel transfers and access received files. |
| Browser sharing | Choose a network, prepare a temporary ZIP, and share a download link or animated QR code. |
| History | View and clear recorded sent/received activity. |
| Settings | Change the device name/download folder and view the pairing fingerprint. |

### Computer-to-computer sharing

1. Run FileBridge on both computers on a reachable local network.
2. In Local sharing, choose **Ethernet** or **Wi-Fi / Hotspot**, then the adapter.
3. Select the receiving computer; the list updates automatically. Refresh is available for a manual rescan. Manual private IPv4 entry is available through the device panel's additional options.
4. Use **Add files** or **Add folders**, or drag and drop, then send.
   **Add folders** opens the standard Windows picker with Desktop, Documents,
   This PC and the usual address/search controls. Hold Ctrl to select multiple
   folders or Shift for a range in the current location. Click **Add folders**
   to add those roots together. To add folders from another location, open the
   picker again; earlier selections remain. The same picker is used for browser
   sharing. Folder contents retain their structure and completeness checks;
   same-named roots receive separate destination names.
5. On first pairing, compare each displayed certificate fingerprint with Settings on the other computer before approving trust. The receiver also approves each transfer through the Transfers page.

Updated desktop peers are checked in the background every five seconds over the
existing transfer port. After two failed cycles they disappear from the list;
continued checks restore them on reconnection, including their current name.
For a typical small LAN this takes roughly 10–15 seconds after an abrupt loss,
not an instant cable-disconnect event. Graceful mDNS removal can be faster.
Install this build on both PCs; older peers retain mDNS-only discovery.
Manual entries remain saved addresses and do not claim to be online. Adapter/IP
and device-name changes restart discovery automatically without restarting the
app or interrupting file transfers/browser shares. Phone/browser entries disappear
after 12 seconds without polling, or on an authenticated page-close notification.

Discovery uses IPv4 mDNS across connected adapters. It retains peers' advertised addresses, selects an address on the chosen adapter's subnet, and binds outgoing desktop connections to the chosen local source IP. Manually entered private addresses can use an existing route outside that subnet; Windows still determines routing.

Desktop transfers use TLS, signed identity challenges, pinned certificates and SHA-256 file checks. A changed pinned certificate blocks the connection. Received content is staged on the destination volume and published in its final receiving folder only after verification. Blank names use a unique `LANShare-*` folder. The completion popup offers **Open folder** and **Save elsewhere**; relocation copies and verifies content before removing the original and updates the saved path in history.

Use **Received folder name (optional)** to name the outer folder on the receiving
PC, for example `Office Backup`. The original files/folders retain their names,
and nothing is renamed at the sender. Leave it blank for automatic naming.
Existing destination files/folders are preserved with numbered alternatives such
as `Office Backup (2)`; the actual published name is recorded in transfer history.
Both PCs need this updated build for custom names. An older receiver is detected
before file streaming and the sender gets an update instruction. Browser/phone
downloads use the custom name for the ZIP filename and its outer directory.
Names must be a single Windows-safe folder name, at most 100 characters.

After a successful send, the submitted files/folders are removed from the picker
so the next transfer starts with a clean selection. Failed, rejected or cancelled
transfers keep their selections. Files added or explicitly reselected while a
transfer is running remain for the next send. This clears picker entries only;
it never deletes the source files from disk.

Folder preparation uses a strict directory scan. Missing, unreadable, linked or
unsupported entries stop preparation with the offending path; they are never
silently skipped. Each selected root gets a separate Windows-safe destination
name. Same-named folders become, for example, `Reports` and `Reports (2)` instead
of merging their contents. Transfer cards and incoming approval show file counts
per folder from the prepared inventory.

Local folder transfers first package all selected folders into one temporary,
disk-backed ZIP, send it, then automatically unpack it on the receiving PC.
Each extracted file is checked against the original inventory and SHA-256 before
the receiving folder is published or Completed appears. Preparation and unpacking
have their own progress stages and support cancellation. Temporary ZIPs are
removed after success or failure. Install this build on **both PCs**; older
receivers show an update instruction before any folder payload is sent.

This applies only to folders in local app-to-app transfers. Individually selected
files, including loose files in mixed selections, retain their direct transfer
method. Browser sharing retains its existing ZIP download flow. ZIP64 supports
large archive sizes; existing file-count limits still apply. Packaging uses
ZIP_STORED (no compression) to avoid compression CPU work and replace per-file
network acknowledgements with one archive acknowledgement pair. This can help
many-file transfers; total elapsed time still depends on disk/network speed.
The sender needs temporary space for the ZIP, and the receiver needs room for
both the ZIP and unpacked files. See the
[Python ZIP documentation](https://docs.python.org/3.12/library/zipfile.html).

The inventory includes nested, hidden and zero-byte regular files. It is checked
after hashing, before offering/sending, after approval, and before the final file
acknowledgement allows the receiver to verify and publish its staging folder.
Adding, removing or changing source entries during preparation/transfer causes
a failure rather than a misleading partial completion. Browser ZIP creation uses
the same inventory and checks it again before publishing a link. Keep sources
unchanged until the transfer completes. Empty directories remain unsupported.

### Phone and tablet connection

In **Wi-Fi / Hotspot**, use **Connect phone** to display a connection QR code or copy its link. Join the same network on the phone, open the link, and connect from its browser. Keep that page open, select the connected device in FileBridge, then send files. The phone receives an offer and the user taps **Download files** to download a ZIP. This is a desktop-to-browser download flow; phone uploads are not implemented.

Connection invitations expire after 15 minutes and allow one browser to join. The app can also read Windows' hotspot-client list where available. A device listed by Windows still needs its browser connected before it can receive files. Hotspot setup buttons open Windows Settings; the user creates or joins the hotspot there. FileBridge does not create a Wi-Fi Direct connection or bridge isolated networks.

### Browser sharing

The separate Browser sharing page creates a temporary, uncompressed ZIP and exposes a download page through a link/QR code on the selected network address. The receiver does not need FileBridge installed. Keep the sender running.

Browser and phone send selections clear after the server finishes sending the
ZIP response, not when a link/offer is prepared. The link can remain active for
other receivers even after the picker clears. Browser saving is still unconfirmed.

Shares expire after 15 minutes and can be stopped manually. The server allows four share sessions, two active downloads per session and ten download attempts per session. Phone offers use this same ZIP/download service. Browser and phone flows use **unencrypted HTTP**, so use a trusted local network and treat links as access credentials. A completed server response does not prove that the browser saved the file; history records that limitation.

Browser sharing now checks the server's own HTTP health before creating shares.
An unexpected stop triggers at most three automatic recovery attempts, followed
by **Retry browser sharing** if recovery fails. Recovery retains unexpired ZIPs,
tokens and their original expiry on the same port. Interrupted downloads may
need to be started again. Closing/restarting the whole app still invalidates old
shares. Expired or stopped browser links display an explanatory HTML page.

The desktop share flow also checks the selected network and effective Windows
firewall rules before presenting an actionable QR/link. Block rules, public
profiles without an applicable allow rule, stale IPs and virtual-only adapters
are handled explicitly. Local checks cannot prove access through a router or
company policy: test the link on the receiving device. The app detects adapter
changes and updates the displayed link when the same adapter gets a new IP;
share the updated link or scan the QR again. Firewall repair remains an explicit
action, scoped to the current executable, Private networks and local-subnet
clients. It does not delete block rules or change network profiles.

## Run from source

Displayed file sizes and transfer speeds use decimal units: KB, MB, GB and TB
(1 MB = 1,000,000 bytes). Exact byte counts used for transfer/integrity checks
are unchanged. Folder-transfer History shows original content size rather than
the temporary ZIP's overhead.

Browser-page polling pauses when another page is open and refreshes immediately
on return. The browser server and share expiry continue independently, and
successful downloads still clear their submitted selections while hidden.
History reads run in the background; changed tables render in short batches.
Unchanged records retain their selection/scroll position, and per-file storage
locks prevent a History read from blocking unrelated Settings storage.

The shell also caches Windows adapters and Settings from a background worker;
page changes use that snapshot rather than scanning adapters synchronously.
Confirmed Clear history operations show Clearing… while the atomic update runs
in the background. Cancel immediately shows Cancelling… until the worker stops
and cleans up; repeat clicks are disabled. Progress notifications are throttled
to avoid flooding the interface. Cancellation is checked during file hashing,
folder scans, TLS I/O, local pairing/approval waits and before received content
is published. A blocked operating-system disk/network call may still take time
to return before final cleanup completes.

Use Python 3.11 or newer. From this project folder in Windows PowerShell:

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

The main dependencies are PySide6, Zeroconf, cryptography, FastAPI/Uvicorn and qrcode/Pillow. Pytest and PyInstaller are also listed in `requirements.txt`.

## Project structure

| Location | Responsibility |
| --- | --- |
| `main.py` | Starts Qt, loads styling/icons and creates application services/window. |
| `app/` | Service startup/shutdown, Qt signals and protocol/build constants. |
| `ui/` | Desktop pages, file selection, network/device controls, animated QR, phone dialogs, approvals, receipts and history/settings. |
| `core/` | Discovery, peer registry, TLS identity, framed protocol, manifests, hashing, sending/receiving and cancellation. |
| `browser_share/` | HTTP server, expiring ZIP sessions, phone/browser registration, QR generation and HTML templates. |
| `storage/` | Synchronized JSON persistence, settings, trusted certificates, history and reserved resume metadata. |
| `platform_windows/` | Runtime/resource paths, network/firewall diagnostics, hotspot-client lookup and notification helper. |
| `assets/` | Stylesheet, FileBridge branding, application icon and GIF assets. |
| `tests/` | Protocol, storage, security, transfers, discovery, adapter modes, firewall decisions, browser sharing and receipt tests. |
| `packaging/` | PyInstaller folder/single-file specs and PowerShell build script. |
| `build/`, `dist/` | Generated packaging artifacts; their presence does not establish that they match the current source. |
| `UPDATE_NOTES/` | Earlier implementation context and recorded review results. |

The product is branded **FileBridge**, while legacy internal names remain: package metadata is `lanshare`, discovery uses `_lanshare._tcp.local.`, browser downloads are named `LANShare.zip`, and runtime data stays under `%LOCALAPPDATA%\LANShare`. The current source build ID in `app/config.py` is `2026.11.03-lan-fix1`.

## Local data and network access

Settings, trusted-device fingerprints and transfer history are stored as JSON under `%LOCALAPPDATA%\LANShare\data`; identity and rotating logs have separate folders under that root. The default receive location is `%USERPROFILE%\Downloads\LANShare`. Windows protects the private identity key at rest with DPAPI. Keep each computer's identity/settings separate.

Desktop transfers use TCP **48732**, browser/phone sharing uses TCP **48733**, and mDNS discovery uses UDP **5353**. The direct **Fix LAN access** action and browser network-repair action are separate, user-triggered Windows helpers; they may request administrator approval for scoped Private-network firewall rules. They cannot bypass router/client isolation or organization policies. Manual IP entry bypasses discovery only.

## Test and build

With dependencies installed in the active Python environment:

```powershell
python -m pytest -q
.\packaging\build.ps1
```

The default build runs tests, produces `dist/FileBridge/FileBridge.exe` with its `_internal` runtime folder, and creates `dist/FileBridge-Windows-Folder.zip`. Distribute the entire extracted folder. The receiving PC does not need Python installed.

For a single-file build, use `.\packaging\build.ps1 -Mode SingleFile`; its output is `dist/FileBridge.exe`. Build on Windows and distribute outputs from `dist/`. Keep the same fresh build on both test computers.

## Current limits and verification status

- Button responsiveness update, 17 November 2026: Windows adapter enumeration
  and periodic Settings reads moved to a single-flight shell worker; Browser
  sharing and device panels consume cached adapter data. Clear history now
  writes asynchronously with immediate busy feedback. Cancellation registers
  before worker startup, acknowledges the click immediately, survives queued
  progress, interrupts hashing/local approval waits and checks again before
  publication. Progress updates are throttled to about ten per second. The
  focused regression run passed 94 tests. The full run reported 204 passed,
  1 skipped and two timeouts (browser recovery and eight simultaneous launches).
  Both timeout checks passed in the subsequent 10-test recheck, which also
  verified final receiver/cancellation changes. That process faulted during Qt
  teardown after its assertions passed; repeating the same 10 tests with native
  crash diagnostics completed cleanly (17.77 seconds). New blocked-scan,
  slow-clear, early-cancel, hashing and pairing tests passed in the full run.
  The strict UI audit passed, and native rendering verified Clearing… and
  Cancelling… feedback. The folder-mode EXE was rebuilt; 27 packaged modules,
  the stylesheet and browser templates matched source. Temporary-settings
  startup passed HTTP health in 20.5 seconds, expiry handling and duplicate
  launch protection. Actual latency on the user's workload still needs checking.
- Decimal sizes and navigation update, 16 November 2026: **200 tests passed,
  1 skipped** on native Windows. Sizes/rates now use decimal KB/MB/GB/TB in
  desktop components and the browser receiver. History reads are asynchronous
  and coalesced, changed rows render in short batches, and same-path storage
  locks no longer serialize unrelated JSON files. Browser polling pauses while
  hidden and resumes immediately on return. Tests confirm hidden-page downloads,
  successful-download cleanup, responsive Qt events during slow reads and
  1,000-row rendering, unchanged-row selection, retry and stale-clear protection.
  The strict UI audit passed; a native render verified decimal History sizes.
  The folder-mode EXE was rebuilt; twenty-six packaged modules, the stylesheet
  and updated browser templates matched source. Temporary-settings startup
  passed HTTP health in 14.5 seconds, expired-share handling and duplicate-launch
  protection. Actual navigation latency on the user's working dataset remains
  to be checked; automated tests validate the removed blocking paths.
- Folder-only ZIP transport, 16 November 2026: the full native Windows suite
  reported **190 passed, 1 skipped**. After adding disk-space and mid-packaging
  source-change checks, the focused folder/archive suite reported **43 passed**.
  Twenty consecutive archive transfers also passed. Coverage includes real TLS
  delivery of all 20 files from multiple folders, same-named roots, named outer
  folders, mixed loose files, unchanged file-only transfers, ZIP64 directory
  handling, corruption, unsafe archives, old receivers, cancellation and cleanup.
  The strict UI audit had no findings; native Windows rendering checked both
  folder preparation and unpacking states. The folder-mode EXE was rebuilt;
  twenty-four packaged modules, the stylesheet and browser heartbeat template
  matched the tested source. Temporary-settings startup passed HTTP health in
  24.8 seconds, expired-share handling and duplicate-launch protection. Copy the
  entire `dist/FileBridge` folder to both PCs. Physical two-PC and multi-gigabyte
  tests remain to be performed; ZIP64 behavior was exercised with a lowered test
  threshold rather than allocating a physical archive larger than 4 GiB.
- Browser-inspection timeout update, 16 November 2026: **169 tests passed,
  1 skipped** on native Windows. A Windows firewall-query timeout now produces
  an explicit unverified-access result instead of blocking a healthy server's
  link creation. The helper has an eight-second command deadline and controlled
  error text; encoded PowerShell commands are never shown in the panel. Recent
  results are reused, HTTP identity is still checked for every creation, and
  confirmed blocks/profile/rule problems remain blocking across failed rechecks.
  A successful explicit rule repair clears only that old missing-rule finding.
  No firewall rules or network profiles change automatically. A real read-only
  Windows inspection on this PC returned unverified in 9.4 seconds including
  process overhead. Reproducing the screenshot's timeout generated a working
  link/QR and downloaded both temporary test files. Native renders at 1280x820
  and 1080x700 had no horizontal overflow; the strict UI audit passed. Access
  from an actual second PC/phone still needs testing when Windows diagnosis is
  unavailable.
  The folder-mode EXE was rebuilt; twenty-three packaged modules, the stylesheet
  and browser heartbeat template matched the source. Its temporary-settings
  launch passed HTTP health in 24.5 seconds, expired-share handling and
  duplicate-launch protection.
- Native folder-picker update, 16 November 2026: **155 tests passed, 1 skipped**
  on native Windows. The custom Qt folder tree and its styles were removed;
  Windows IFileOpenDialog now owns navigation, multi-selection and cancellation.
  Tests verify actual Windows folder/multi-select options, extraction of multiple
  Unicode paths through native Shell arrays, all-or-error extraction cleanup,
  cancellation/errors preserving the existing list and destination name, and
  completeness of the selected folder contents. The actual native dialog layout
  and cancellation were checked; the strict UI audit passed. No additional
  package dependency is required; a ctypes bridge handles COM setup/results.
  The folder-mode EXE was rebuilt. Twenty-two packaged modules, the stylesheet
  and browser heartbeat template matched the tested source; the obsolete custom
  picker module was absent from the package. Temporary-settings startup passed
  HTTP health in 23.2 seconds, expired-share handling and duplicate-launch
  protection. Native selection settings follow the [Windows Common Item Dialog
  options](https://learn.microsoft.com/en-us/windows/win32/api/shobjidl_core/ne-shobjidl_core-_fileopendialogoptions).
- Device-presence update, 16 November 2026: **153 tests passed, 1 skipped** on
  native Windows. New tests exercise a real TCP presence server, disconnect and
  reconnect in the same monitor, renamed devices, all four transfer slots busy,
  no pairing/activity/history side effects, stale generations and reused IPs,
  per-adapter address filtering, the actual window refresh timer, automatic
  adapter/name reconciliation and stale hotspot results. Browser tests cover
  heartbeat expiry, restoration and authenticated leave. The Node harness
  `tests/nearby_browser_reconnect.mjs` also passed retry/recovery, page-close and
  expired-session checks against the actual browser script. The strict UI audit
  passed. This metadata-only presence protocol shares the existing TCP transfer
  port; it does not change pairing, file authentication or firewall rules.
  Native renders verified online, disconnected and renamed/reconnected list
  states. The folder-mode EXE was rebuilt; twenty-two packaged modules, the
  stylesheet and browser heartbeat template matched the source. Its temporary
  startup passed HTTP health in 16.5 seconds, the new presence response, expiry
  handling and duplicate-launch protection. Physical cable/Wi-Fi disconnects
  still need checking with the same new build installed on both PCs. Close any
  existing FileBridge copy before launching the rebuilt one.
- Browser-panel text cleanup, 16 November 2026: removed routine connected/ready
  footer text and the initial network-selection hint. Twelve browser-sharing UI
  tests passed on Windows, the strict UI audit passed, and a native render
  confirmed the text is absent while access errors remain visible. The
  folder-mode EXE was rebuilt for this change.
- Received-folder naming update, 16 November 2026: **142 tests passed, 1 skipped**
  on native Windows. Coverage includes named real TLS transfers with all 20
  files, a 100-character name with a numbered collision, preservation of existing
  files/folders, Unicode ZIP names, receiver-side path validation, detection of
  old receivers before streaming and name snapshots across async preflight.
  Native renders checked the local/browser name fields at 1280x820 and 1080x700
  plus the receiving approval; the strict UI audit reported no findings.
  The folder-mode EXE was rebuilt; sixteen packaged modules and the stylesheet
  matched the tested source. A temporary-settings launch passed HTTP health in
  23.4 seconds, expired-share handling and duplicate-launch protection. Physical
  sender/receiver testing still requires copying this entire build to both PCs.
- Multi-folder picker update, 16 November 2026: **118 tests passed, 1 skipped**
  with the native Windows Qt interface. The shared Add folders dialog supports
  Ctrl-click, Shift/keyboard ranges, selected-folder counts, cancellation and
  adding multiple roots without replacing earlier selections. Picker integration
  prepared all 20 folder files plus a previously selected file. Existing TLS and
  browser ZIP completeness checks also passed. Native renders verified the
  dialog at 700x520 and 440x340 and the populated picker; the strict UI audit
  reported no findings. A folder that becomes unavailable just after selection
  remains listed so strict preparation reports it rather than omitting it.
  The rebuilt folder-mode EXE contains matching tested code for eleven modules
  and the runtime stylesheet. Temporary-settings startup passed HTTP health in
  14.4 seconds, expired-share handling and duplicate-launch protection. Copy the
  whole `dist/FileBridge` folder to both PCs for a physical network transfer test.
  An earlier offscreen full-suite run timed out loading a
  directory; the passing native run uses standard directory icons rather than
  potentially slow custom folder icons.
- Folder-completeness update, 16 November 2026: **113 tests passed, 1 skipped**
  on native Windows. The regression for a denied subfolder now fails before
  hashing rather than silently preparing 16 of 20 files. Tests cover nested,
  hidden-name and zero-byte files, same-named folders, missing sources, source
  changes during preparation/approval/streaming and browser ZIP creation, and a
  real TLS transfer delivering all 20 files. Failed source checks do not publish
  the receiver's staged folder. Native Qt renders verified the per-folder counts
  in the transfer screen and approval window; the strict UI audit passed.
  The folder-mode EXE was rebuilt and ten packaged modules matched the tested
  source. Its temporary-settings startup passed HTTP health after 18.5 seconds,
  the expired-share page and duplicate-launch protection. A physical transfer
  between the user's two PCs remains to be checked with this build.
- Successful-send selection update, 14 November 2026: **96 tests passed,
  1 skipped** on native Windows. Coverage includes a real TLS send, browser ZIP
  downloads, failure/cancellation, concurrent sends, duplicate completion events,
  reselecting the same file and phone downloads that finish before the dialog
  closes. Completed selections clear without deleting source files.
  The folder-mode EXE was rebuilt; its selection-handling modules matched the
  tested source. A fresh temporary-data launch passed browser health and expiry
  page checks, with about 42 seconds of initialization in this run. Native Qt
  renders verified the empty picker and preservation of a newly added file.
- Browser-recovery update, 14 November 2026: **82 tests passed, 1 skipped** in a
  native Windows run. The skipped symlink test requires a Windows privilege
  unavailable to this account. Tests exercise real HTTP/ZIP recovery, retry
  exhaustion, shutdown races, health identity, stale network results, firewall
  block precedence, UI controls and the existing single-instance behavior.
  Native read-only checks detected the old EXE's Public-network block and the
  current EXE's applicable allow rule. Firewall mutation tests use mocks.
- The updated folder-mode EXE passed a native Windows live smoke check with
  temporary settings: its HTTP health endpoint responded, two duplicate launches
  exited while preserving the same server, and both expired page/download URLs
  returned explanatory HTML with HTTP 410. This run took about 30 seconds to
  initialize; earlier short-timeout attempts did not complete initialization.
  Packaged server/network/UI modules and all three HTML templates were compared
  with the current source and matched. Remote-PC/phone reachability still needs
  a physical network check.
- Desktop ready/outage states were rendered with the native Windows font engine
  at 1280x820 and 1080x700; network-popup Escape behavior was checked. The static
  UI audit and DESIGN.md lint passed. A live in-app browser preview could not
  attach; expiry-page HTTP status and HTML content are covered by integration
  tests. A physical second-PC/phone test is still required for end-to-end access.
- On 14 November 2026, four new single-instance regression tests passed on
  Windows, including eight simultaneous launches, window restoration, clean
  exit/forced-termination recovery and preventing duplicate service creation.
  The full native run reported 56 passed and one failure: the existing symlink
  test requires Windows privileges unavailable to the test account.
- The folder-mode Windows EXE was rebuilt and tested offscreen with temporary
  runtime data. Six duplicate EXE launches and one source launch exited while
  retaining the original owner; reopening after forced termination also passed.
  The single-file spec was updated but its EXE was not built/tested in this run.
  Packaging preserves a companion CA file when the build's managed Python
  runtime requires it. This build used a clean PATH to avoid collecting an
  unrelated PDF tool's ICU DLL in place of Windows' system ICU library.
- Pause/resume is deferred; `resume_state.json` is reserved metadata. Restart interrupted transfers from the beginning.
- Folder selections include regular files; empty folders are not preserved. Symlinks, unsafe Windows paths and overlapping manifest paths are rejected.
- Limits include 4096 files per manifest, 1 MiB control metadata, 256 KiB chunks and four simultaneous desktop transfers. Local file hashing, folder scanning/packaging, extraction and verification support cancellation. Keep source files unchanged while preparing and sending.
- Folder scans also stop with an error above 32768 total files/directories;
  inventories are never silently truncated to meet a limit.
- Discovery rebinds automatically after adapter/IP/name changes. Refresh remains available for a manual retry; old-version peers still depend on mDNS removal/expiry events.
- JSON synchronization is within one process; run one app per Windows user. An interrupted process can leave staging folders or temporary ZIP data.
- Historical review notes record 53 passing tests on Linux/Python 3.12 for an earlier snapshot. Tests, GUI launch and EXE rebuild were **not run as part of this README update**; that result is not current verification of this folder.
- Physical Windows testing remains necessary for Ethernet, shared Wi-Fi, hotspots, simultaneous adapters, mDNS/firewall behavior, phone downloads and clean-PC EXE launch. Large transfers, low disk space, disconnect/cancel timing and shutdown concurrency also need practical validation.
