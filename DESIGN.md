---
version: alpha
name: FileBridge
description: A local file-sharing desktop workspace with teal controls, gold actions and an animated tree-to-QR signature.
colors:
  primary: "#185753"
  accent: "#FFD23F"
  background: "#EFF8F7"
  surface: "#FFFFFF"
  muted: "#537774"
  border: "#D3ECE8"
typography:
  sans:
    fontFamily: "Segoe UI, DejaVu Sans, sans-serif"
  utility:
    fontFamily: "Segoe UI, system-ui, sans-serif"
rounded:
  DEFAULT: "18px"
  button: "21px"
spacing:
  card-x: "22px"
  card-y: "20px"
omitted:
  - section: components
    reason: Existing Qt primitives and stylesheet own component values.
---

# FileBridge Design System

## Overview

The existing product is the reference: a friendly desktop sharing workspace,
white cards on pale teal, gold primary actions, and the animated blue tree that
reveals a QR code. This recovery change preserves that identity. Users share
files between Windows computers and local browser devices; the interface is
English, with no Japan-specific market or locale requirements in this task.

This file records existing values; it does not generate runtime tokens.
`assets/styles.qss`, `ui/components.py` and `ui/animated_qr.py` remain the runtime
owners. The browser download page owns its established matching HTML palette.
Avoid marketing layouts, new fonts, new palettes or extra sidebar pages.

## Colors

Teal provides text and controls; gold identifies primary actions. White cards,
pale teal backgrounds and muted helper text follow the runtime stylesheet.
Recovery and firewall states always include explanatory text rather than relying
on colour. The new expiry page follows the existing browser download palette.

## Typography

Retain Segoe UI with DejaVu Sans/system fallbacks. Existing desktop body text is
14px and helper text 13px; headings use the established roles. Technical status
text wraps and remains available through a tooltip and accessibility description.

## Layout

Preserve the six-page shell and Browser sharing's two cards. Desktop minimum
window size is 1080 by 700; the owning page can scroll. Recovery status reserves
space below existing actions. Keep Retry present, disabling it while connected.
The narrow browser expiry page remains a single readable card.

## Elevation & Depth

Reuse the existing card border and subtle Qt shadow. Do not add overlays for
background checks or routine reconnect attempts.

## Shapes

Reuse rounded cards and pill buttons from the runtime stylesheet. The expiry
page follows the download page's 22px card radius.

## Components

Buttons and labels use `ui/components.py`; network selection uses
`ui/smooth_network_combo.py`. Busy, focus, hover and disabled states inherit
the application stylesheet. Retry and Fix network access are distinct actions.
Persistent status explains failures without repeated background dialogs.
The tree/QR animation remains the visual signature; recovery does not redesign it.

## Do's and Don'ts

- Do preserve files, selection and unexpired shares through transient failures.
- Do explain whether a check is local or actually confirmed by a receiver.
- Don't claim that local HTTP/firewall checks prove end-to-end reachability.
- Don't remove block rules, broaden profiles or change network settings silently.
