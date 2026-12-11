<p align="center">
  <img src="assets/filebridge_logo.png" alt="FileBridge logo" width="160">
</p>

<h1 align="center">FileBridge</h1>

<p align="center">
  <strong>Share files directly across your local network.</strong><br>
  A Windows desktop app for PC-to-PC transfers and browser-based downloads.
</p>

<p align="center">
  <img src="https://img.shields.io/badge/platform-Windows-0F766E?style=flat-square" alt="Platform: Windows">
  <img src="https://img.shields.io/badge/Python-3.11%2B-3776AB?style=flat-square" alt="Python 3.11 or newer">
</p>

FileBridge helps you move files and folders between computers on a reachable
local network, without a cloud account or hosted file relay. Choose Ethernet,
Wi-Fi, or a hotspot, then send to another FileBridge computer or prepare a
temporary download for a phone, tablet, or browser.

## What you can do

- **Send between Windows computers** over Ethernet, Wi-Fi, or a hotspot.
- **Transfer files and folders**, with progress, cancellation, and integrity
  checks before received content is published.
- **Share a browser download** using a temporary link or QR code. The recipient
  does not need FileBridge installed.
- **Connect a phone or tablet** as a browser recipient and download a ZIP.
- **Manage trusted devices and transfer history** from the desktop app.

## How to use it

### Send to another computer

1. Start FileBridge on both computers and connect them to a reachable local
   network.
2. On first pairing, compare the identity fingerprints shown by each computer
   before approving the connection.
3. In **Local sharing**, choose the network type and adapter, select the
   receiving computer, then add files or folders and send.
4. Approve the incoming transfer on the receiving computer.

### Share a browser download

1. Open **Browser sharing**, choose files or folders, and create a share.
2. Send the link or scan the QR code on a device on the same reachable network.
3. Keep FileBridge running until the recipient finishes downloading.

For a phone, use **Connect phone** in **Wi-Fi / Hotspot**, open the generated
link on the phone, then select the connected device in FileBridge and send.
Phone uploads to the desktop are not currently supported.

## Run from source

The desktop application requires Windows and Python 3.11 or newer. From the
project directory, open PowerShell and run:

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

## Build from dist

A pre-built Windows distribution is already available under `dist/FileBridge/`.
It contains `FileBridge.exe` and the required `_internal` runtime folder.

1. Extract the **entire** `dist/FileBridge` folder to any location.
2. Run `FileBridge.exe` inside it. Keep the adjacent `_internal` folder with
   the executable — do not separate them.
3. The receiving computer does not need Python installed.

> Do not distribute files from `build/`. That folder contains build intermediates,
> not the shippable distribution.

## Build the Windows distribution yourself

To rebuild from source, activate the virtual environment and run the project
build script. The script runs the tests before packaging:

```powershell
.\.venv\Scripts\Activate.ps1
.\packaging\build.ps1 -Mode Folder
```

The distributable ZIP is created at
`dist/FileBridge-Windows-Folder.zip`. Extract the **entire** `dist/FileBridge`
folder and run `FileBridge.exe` inside it; keep the adjacent `_internal` folder
with the executable. Do not distribute files from `build/`.

For a single-file executable, run `.\packaging\build.ps1 -Mode SingleFile`
instead. It starts more slowly than the folder build.

## Test and build

Run the test suite:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

## Screenshots

<p align="center">
  <img src="assets/screenshots/main-window.png" alt="FileBridge main window" width="600">
</p>

<p align="center">
  <em>FileBridge desktop application — Local sharing and Browser sharing panels.</em>
</p>

## Network and security

- Desktop-to-desktop transfers use TLS, verified device identities, and
  SHA-256 integrity checks. Review the displayed fingerprint before trusting a
  device for the first time.
- Browser and phone downloads use **unencrypted HTTP** on the local network.
  Use them only on a trusted network, and treat share links as access
  credentials.
- Shares expire after 15 minutes. Keep the sending app open while a recipient
  downloads.
- Desktop discovery and transfers use UDP **5353** and TCP **48732**.
  Browser/phone downloads use TCP **48733**. Windows may ask permission for
  local-network access.
- Both devices must be able to reach each other. Router/client isolation and
  organization network policies can prevent connections; FileBridge cannot
  bypass them. Manual IP entry can bypass discovery, but not network isolation.

## Project layout

| Path | Purpose |
| --- | --- |
| `main.py` | Desktop application entry point |
| `ui/` | PySide6 interface and sharing workflows |
| `core/` | Discovery, pairing, transfer protocol, and file integrity |
| `browser_share/` | Temporary browser/phone download server and pages |
| `storage/` | Local settings, trusted devices, and transfer history |
| `platform_windows/` | Windows networking, firewall, and runtime helpers |
| `assets/` | App icon, styling, and branding |
| `tests/` | Automated tests |
| `packaging/` | PyInstaller specs and Windows build script |

## License

This repository does not currently include a license file. Check with the
project owner before redistributing or reusing the code.
