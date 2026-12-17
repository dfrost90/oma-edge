# Oma Edge 0.1.13

When an assigned app closes, its slot now reclaims only a window of that app
opened afterwards; windows already open elsewhere are no longer moved into the
strip. A profile that no longer fits one monitor no longer stops updates on the
others. Workspace moves/renames and, while a slot waits, window title changes
now trigger reconciliation.

The panel opens on the current workspace's profile and applies changes live with
Undo. All is a workspace chip, Customize creates a workspace override, No strip
here replaces the old enable toggle, Left/Right buttons replace the edge
dropdown, and the window picker hides windows already in a strip. A new
`backend.py toggle-active` command adds or removes the focused window. The bar
icon now shows two solid app tiles. The plugin ID is unchanged.

## Verification

- 62 Python tests, including an isolated daemon test for deferred saves and
  status requests, plus simulated multi-monitor acknowledgement and rollback.
- JavaScript checks for live apply, queued edits, undo, workspace chips,
  window picker filtering, stable slot IDs and private request transport; Lua bridge checks and syntax checks; Qt Quick keyboard-search tests.
- The 0.1.13 panel needs visual inspection on an installed desktop before
  marketplace promotion.
- Bounded private-Wayland clipboard regression: baseline one unsolicited read
  and a 4,071 ms heartbeat gap; patched zero reads and a 252 ms maximum gap.
  The test does not connect to the desktop clipboard.
- Desktop smoke checks for right/left reservations, workspace switching,
  full-width bar stability, disabling and restoration of configuration/focus.

Physical multi-monitor hotplug and a clean first installation in a separate
Omarchy session remain unverified. Individual compositor commands and incoming
request reads remain synchronous.

## Updating

Existing profiles require no migration. Include `ProfileModel.js` when updating
the plugin; it is included alongside `WindowPicker.qml` and `KeyboardSearch.qml`
in the release archive. Manual setup remains required:

```bash
python3 "${XDG_CONFIG_HOME:-$HOME/.config}/omarchy/plugins/io.github.dfrost90.edge-strip/install.py" --check
python3 "${XDG_CONFIG_HOME:-$HOME/.config}/omarchy/plugins/io.github.dfrost90.edge-strip/install.py"
```

The installer backs up changed user configuration and rolls it back on failure.
No root access, package downloads or network access are required by the installer.
Marketplace verification must target the final full commit SHA for this release;
it does not cover later upstream changes or replace a security audit.
