# UX Contract

Scope: the browser-sharing recovery change; existing unrelated screens retain
their current behaviour. English native Qt desktop controls and semantic HTML
are the supported surfaces for this change.

## Business-context sources

| Concern | Source | UI consequence |
| --- | --- | --- |
| Sharing and expiry | README.md; browser_share/server.py | A stopped/expired share needs a new link; an interrupted download may need restarting. |
| Recovery | Approved recovery behaviour in this task; browser_share/server.py | Three bounded automatic restart attempts, then explicit Retry; preserve unexpired shares. |
| Permissions | platform_windows/network_access.py; README.md | Inspect effective executable/profile rules; repair only on explicit click and Windows approval. No automatic block removal or profile changes. |
| Identity and local data | README.md; storage/ | Keep user identity, settings and history separate from temporary share archives. |

## Canonical UI Map

| Capability | Canonical owner | Source of truth | Allowed variants | Verification |
| --- | --- | --- | --- | --- |
| Select/Listbox | ui/smooth_network_combo.py | Existing Qt network selection | Existing authored Qt popup | Qt selection, address-change tests and rendered panel |
| Scrollbar | assets/styles.qss; existing browser HTML | Runtime stylesheet | Native Qt and browser HTML | Desktop panel and narrow expiry page |
| Status/feedback | ui/share_link_dialog.py service_status | BrowserServer.snapshot and network diagnostics | Persistent inline status; Qt dialogs for user-triggered errors | tests/test_browser_sharing_ui.py |
| Share creation | ui/share_link_dialog.py | browser_share/server.py | Browser sharing and phone offers use the same server | tests/test_browser_recovery.py |
| Send selection | ui/file_picker.py | Selection revisions and completion IDs | Local transfer, browser ZIP and phone offer | tests/test_sent_selection.py; tests/test_browser_sharing_ui.py |
| Folder selection | platform_windows/folder_picker.py through ui/file_picker.py | Windows IFileOpenDialog results | OS-owned folder browser with native Ctrl/Shift multi-selection for every send method | tests/test_folder_picker.py |
| Received folder name | ui/file_picker.py destination_name; core/manifests.py folder_name | Optional sender-chosen outer folder, validated at both ends | Local folder, browser ZIP and nearby phone offer | tests/test_received_folder_name.py |

## Async and resilience

Available devices refresh automatically. Updated desktop peers answer bounded
presence checks over the existing transfer port, independently of transfer
slots and without creating approvals, activity rows or history records. Two
failed check cycles hide a discovered peer; continued checks restore it after
reconnection. Only responsive advertised addresses are projected into each
adapter's list. Presence updates display metadata only; TLS identity and pairing
remain mandatory for file transfers. Legacy peers retain mDNS-only discovery.
Manual addresses remain explicitly labelled Saved address rather than claiming
they are online. Discovery restarts in the background after adapter/IP/name
changes, preserving manual entries and browser shares. Generation/revision
checks discard callbacks and probe results belonging to an older registry.
Browser receivers disappear after 12 seconds without polling, or an authenticated
page-close notification; the list is empty while browser sharing is stopped.
Hotspot query results belong to the captured adapter and never replace a new
adapter's list. All worker activity stays off the GUI thread.

Share creation is pessimistic and single-flight. The desktop create flow waits
for current-network access checks unless a recent result for the same adapter is
available, then prepares the archive off the GUI thread. Each creation still
checks this server's HTTP identity on the selected IP before preparing files.
Windows firewall inspection has an eight-second command deadline. Unavailable
diagnostics yield an explicit unverified state, permitting a healthy local server
to create/copy/show a link while asking the sender to test it on the receiver.
Unverified is never described as remotely reachable. Confirmed blocks/profile or
rule problems remain blocking, including across an inconclusive retry. No
firewall setting changes automatically. Recent ready results last 30 seconds;
unverified results last 60 seconds and keep existing links usable during refresh.
User-facing failures contain plain, bounded explanations rather than raw shell
commands; status width cannot force the page to expand horizontally.
Stale results cannot create a share on a different selected address. User file
selection stays intact after a failed attempt. Periodic checks preserve a recent
verified link while refreshing; an actual failed result disables copy/QR.

One service owner serializes start, retry and shutdown. The watchdog checks its
own HTTP identity, attempts recovery at most three times, and never kills another
application or switches ports. Retry explicitly resets the attempt budget.
Reconnection preserves original share expiry and ZIPs; full app restart does not.

An IP change on the same named adapter updates the link and asks the user to
share it again. Losing that adapter does not silently switch to another network.
Physical adapters and recognised hotspots are offered; WSL/VM-only adapters are
excluded from browser sharing. Router isolation remains outside local proof.

## Controls and recovery

Browser sharing omits routine connected/ready status and the initial network
selection hint from the footer. The footer appears only for service outages,
active checks, access problems or a link notice requiring attention.

The optional Received folder name belongs to the shared picker. It names only
the receiver's outer folder. Its visual label is the input placeholder; a stable
accessible name remains available after typing. No separate helper line is shown.
Source names and subdirectories are preserved. Blank retains automatic naming.
Accept only a single Windows-safe name (100 characters
maximum); show validation before starting a send. Snapshot the name alongside
the paths so later edits cannot alter an active transfer or pending link.
Approval and activity show the requested name; completion/history use the actual
published name. Existing files, folders and links are never merged or replaced;
choose numbered suffixes on collision. A named local send requires the receiver
to acknowledge support before streaming; old builds get an update instruction.
Browser ZIPs use the name for both the archive and its outer directory.

Add folders opens the standard Windows Common Item Dialog with folder-only,
filesystem and multiple-selection options. Windows owns its sidebar, browsing,
Ctrl/Shift selection, keyboard behaviour, cancellation and visual styling. No
custom Qt selection tree is used. Cancel and Escape preserve the existing picker
selection. Accept adds every returned root together; sending remains a separate
explicit action. Additional batches from other locations append to the list.
Read every native result or report an error without adding a partial selection.
If a chosen root becomes unavailable before it is added, retain its picker entry
so preparation reports the missing source instead of silently dropping it.

Folder preparation must produce a complete validated inventory or fail with the
specific unreadable/missing path. Same-named selected roots get separate output
names; invalid Windows paths and links/junctions remain errors. Folder file-count
summaries are derived from the prepared manifest through
`ui/components.py:folder_inventory_lines`, reused by transfer cards and incoming
approval. Summaries show at most three folders inline and retain full details.
Source inventory changes abort before the receiver's final publish step; no
partial-success confirmation is shown. Empty directories remain unsupported.

Local app-to-app folder sends use one disk-backed ZIP with ZIP64 support and no
compression. Preparation shows Preparing folders; receiving and verifying the
archive shows Unpacking folders. These stages remain cancellable and never
claim completion. Only folder-derived entries use this transport; loose files
in mixed selections use the existing direct stream. File-only sends and browser
sharing retain their existing transports. Both desktop peers must acknowledge
folder-ZIP support before sending payload bytes; older receivers get an update
instruction. Approval/history retain original paths, file counts and content
sizes. Network progress counts actual transmitted bytes, including ZIP overhead.
The receiver verifies archive SHA-256, exact inventory and each extracted file's
size/SHA-256 in an isolated stage before publishing. Temporary archives are
removed on success, rejection, failure or cancellation. Disk-space preflight
covers the sender's ZIP and the receiver's ZIP plus unpacked content. Existing
manifest/scanning limits remain in force; archives are never loaded wholly into
memory. Preparation and extraction stay off the GUI thread.

Successful sends consume only the selections submitted for that transfer. Local
transfers wait for the sender's Completed result; browser/phone sends wait for
the ZIP response to finish (browser saving remains unconfirmed). Preparing a
link, rejection, cancellation, expiry or interruption never consumes selections.
New files and files explicitly reselected during a send remain for the next send.
Only picker entries are removed; the source files on disk are never deleted.

Create is disabled while the server is down or an operation is pending. Copy
and QR are disabled when service/access checks fail. Stop remains available for
an existing share. Retry is present but disabled while connected. All controls
reuse native Qt keyboard behaviour, focus/disabled styles and labelled actions.
Background checks never repeatedly open modal dialogs. Expired browser links
return an accessible HTML explanation with HTTP 410.

## Verification

Sizes and transfer rates use decimal B/KB/MB/GB/TB (1 MB = 1,000,000 bytes) in
desktop components and the browser receiver. Wire sizes and integrity checks
remain exact byte counts. History shows original content size for folder ZIPs.
Browser-page polling pauses while hidden and refreshes on return; the server,
share expiry and successful-download selection cleanup remain independent of
page visibility. History disk reads are single-flight background operations;
the Qt thread renders changed rows in short batches, preserves selection/scroll
for unchanged data, and rejects stale results after clearing. Hidden History
views pause row rendering. Storage locks serialize the same JSON path without
blocking unrelated Settings and History files.

Page changes use a shared cached adapter snapshot. Settings reads and Windows
adapter enumeration run in a single-flight shell worker; hidden Overview/device
panels do not rebuild on every timer tick. Browser actions still verify HTTP
identity/access before publishing a share. Clear history preserves confirmation,
then immediately shows Clearing… and disables repeat submissions while the
atomic update runs off-thread. Failed clears preserve rows and permit retry;
stale reads cannot repopulate cleared records. Cancel immediately shows
Cancelling… and disables repeat clicks; queued progress cannot replace that
state. It becomes Cancelled only after the transfer worker exits and cleans up.
Cancellation interrupts hashing, directory scans, TLS I/O and pending local
pairing/approval waits. Outgoing jobs register their cancellation token before
starting. Transfer progress is throttled to roughly ten updates per second,
with final-byte and terminal states retained, to avoid flooding the Qt queue.

Project-owned tests cover HTTP recovery, bounded retries, concurrency, stale
selection, expiry, block-rule precedence, scoped repair commands and unchanged
single-instance behaviour. Firewall mutation commands are tested with mocks;
actual Windows permissions/settings are not changed by automated checks.
