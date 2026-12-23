# Edge Strip for Omarchy

Keep real app windows in a reserved strip at the left or right of a monitor,
while Hyprland's native scrolling, dwindle, or master layout uses the rest.
Configure it from a bar panel. No compiled compositor plugin is needed.

![Edge Strip: a native work area with notes and music in a reserved app strip](preview.png)

## See it in action

[![Edge Strip demo: configure a right-side strip, add apps, resize it, and switch workspaces](docs/media/edge-strip-demo.gif)](docs/media/edge-strip-how-to.mp4)

The demo is a simplified animation, not a screen capture: the desktop, apps and
panel are drawn to show the steps clearly.
[Watch or download it as a video](docs/media/edge-strip-how-to.mp4), or jump to
the [step-by-step instructions](#use). See
[how the preview was made](docs/promo/README.md).

## Features

- Per-monitor profiles for one or several workspaces (with shared settings).
- An optional **All workspaces** default, overridden by workspace profiles.
- Preferred width from 10–45%, left or right placement, up to six app slots.
- Pick running windows, reorder them, and adjust relative heights (1–10).
- Remember app classes and reclaim slots when apps reopen.
- Keep the horizontal bar full-width without resizing it on workspace switches.
- Disable the strip or remove assignments to restore the windows' recorded
  workspace, floating/pinned state, and floating geometry.
- Workspace changes and window openings are handled through Hyprland's event
  socket. Changing a profile does not reload the entire desktop.

The plugin does not replace or choose your tiling layout. It doesn't launch
apps automatically; open the apps you want, then assign them from the panel.

## Requirements

Omarchy Quattro (tested on 4.0.4), Hyprland's Lua configuration and typed dispatcher API (tested on
0.56.2), Python 3, Quickshell, and the standard Omarchy shell. Full-width bar
support works with the standard Omarchy bar without a clone.
Other horizontal bars on the normal Top layer also use this mechanism; bars
that reserve space on the Overlay layer may behave differently.

## Installation

```bash
omarchy plugin add https://github.com/dfrost90/oma-edge --enable
```

That is the whole installation. When the plugin's service starts, it sets up
the Hyprland bridge it needs (see [What setup changes](#what-setup-changes)) and
reloads Hyprland once. No separate setup command, root access, package
downloads, or network access are needed.

If setup can't complete, for example on Hyprland older than 0.56 or without
`~/.config/hypr/hyprland.lua`, nothing is changed and the panel shows the reason.

### What setup changes

Setup touches one file, and only when needed:

- **`~/.config/hypr/hyprland.lua`**: two lines are added at the top, a comment
  marker and a guarded loader for this plugin's `bridge.lua`:

  ```lua
  -- Edge Strip monitor bridge (must precede monitor configuration)
  do local f = io.open([[~/.config/omarchy/plugins/io.github.dfrost90.edge-strip/bridge.lua]], "r"); if f then f:close(); dofile([[…same path…]]) end end
  ```

  (written with your full home path). The file is backed up first to
  `~/.config/omarchy/edge-strip-backups/<timestamp>/hypr/hyprland.lua`, then
  Hyprland is reloaded. If Hyprland reports a config error, the original file is
  restored and reloaded. A loader that is already present is left where it is,
  so later starts change nothing.

The loader only runs `bridge.lua` if the file exists, so removing the plugin
folder can't break your Hyprland config. See
[Configuration and recovery](#configuration-and-recovery) for what the bridge
does at runtime. The setup code is `ensure_bridge()` in `install.py`, called by
`backend.py daemon` when the service starts.

### Disabling

The bridge only runs while Omarchy has the plugin enabled:

- `bridge.lua` first reads `~/.config/omarchy/shell.json`. The plugin counts
  as enabled only when its ID is an entry of the top-level `plugins` list or of
  a `bar.layout` section, the same rule the service uses
  (`backend.plugin_enabled`). Other mentions of the ID, such as saved plugin
  settings, don't count. If the plugin is disabled, the bridge returns without
  registering any hook, so the loader line in `hyprland.lua` does nothing.
- `omarchy plugin disable io.github.dfrost90.edge-strip` stops the service,
  which releases its windows and reloads Hyprland once. After that reload the
  bridge's layout hook and focus wrapper are gone from the running session.
- Enabling the plugin again starts the service, which reloads Hyprland once so
  the bridge is back. Neither step edits `hyprland.lua`.

While loaded, the bridge writes one runtime file,
`$XDG_RUNTIME_DIR/omarchy-edge-strip-bridge`, holding the Hyprland session ID.
It deletes it when it finds the plugin disabled, and the service uses it to
tell whether the bridge is loaded. To remove the loader line too, use
[the uninstall script](#configuration-and-recovery).

Monitor rules, keybindings, your selected bar and its files are not modified.
The plugin's own settings live in `~/.config/omarchy/edge-strip.json`.

### Install from a source checkout

```bash
python3 install.py --check
python3 install.py
```

This links the checkout into
`~/.config/omarchy/plugins/io.github.dfrost90.edge-strip`, adds the same bridge
loader, enables the plugin, and restarts the shell. Keep the checkout in place
while using it. Running it in a plugin already checked out at that destination
also works, but isn't required.

The plugin keeps your selected bar and does not clone or patch it. Edge Strip's
service owns transparent, input-transparent side surfaces that reserve space
for app windows after Hyprland places the normal top-layer bar. The bar retains
its full width and its normal service access, including for plugins like OmaChat.

## Upgrading from the bar adapter

Rerun `python3 install.py` to reload the reservation service and remove old Oma
Edge adapter blocks from local bar clones (with backups). Your selected bar is
preserved. To return to the standard bar, use `omarchy plugin enable omarchy.bar`.
The old `fullBar` profile setting is still ignored.

## Use

Click the Edge Strip icon in the bar, or run:

```bash
omarchy-shell edge-strip open
```

The panel opens on the profile in effect for the focused workspace. If there is
none, it shows a blank one for that workspace; it is saved as soon as you change
something. Use the profile menu to edit another profile.

1. Choose a connected monitor (shown when you have more than one), and the
   workspaces this profile covers. The row matches Omarchy’s bar: 1–5, plus
   existing workspaces up to 10. **All** covers every workspace, including future
   ones; clicking a number while All is selected switches to just that workspace.
   Selected workspaces share one profile. A workspace that already has a profile
   on that monitor can't be added until you remove it there.
   Profiles follow these numbers even if Omarchy gives the monitor another block
   of Hyprland workspaces.
2. Choose **L** or **R** for the left or right side (or click that side of the
   preview), then scroll over the preview to set the width: up widens the
   strip, 1% per notch, from 10% to 45% of the monitor. Some apps refuse to get
   narrower than their own minimum width. The strip then stays wide enough for
   them, the preview shows the width actually used, and the hint says so, for
   example "15%, apps need 23%".
3. Pick open windows with **Add an open window**. Windows that are already in a
   strip aren't listed. Reorder with the arrows and set height shares: a 1:2 pair
   gives the second app twice the height of the first.

Every change applies as you make it. **Undo** steps back through the changes
made in the panel, including removing a profile and the global switch. If the
service can't apply a change, the panel says why and shows the previous settings
again. The horizontal bar always spans the full screen.

When the focused workspace uses an **All workspaces** profile, **Customize**
gives that workspace its own profile, starting as a copy. On such a workspace
profile, turning the **Strip** switch off gives it the full desktop.

The header switch enables/disables Edge Strip. Escape or clicking outside closes
the panel.

The panel uses Omarchy’s shared UI controls and theme sizing. Tab/Shift+Tab
move between controls; arrow keys resize the strip when the preview has focus. The app
picker supports searching window titles and classes. Escape closes a picker
first, or the panel when no picker is open.

### Send the focused window to the strip

```bash
python3 "${XDG_CONFIG_HOME:-$HOME/.config}/omarchy/plugins/io.github.dfrost90.edge-strip/backend.py" toggle-active
```

This adds the focused window to the strip of the current workspace's profile
(creating a right-side 20% profile if there is none), or removes it if it is
already in a strip. Bind it to a key with an exec binding in your Hyprland
configuration.

A workspace-specific profile takes precedence over **All workspaces**.

Windows assigned to a specific workspace stay there and are not pinned across
workspaces. Windows in an all-workspaces profile are pinned while that profile
is active; an explicit workspace override parks unused global apps on the
private `special:edge-strip` workspace. Removing their assignment restores
their original workspace. A single live window shared by several profiles is
claimed by the active profile first; the other profiles don't take another
window of that app in its place.

The strip only takes space while at least one of its apps is open. When the last
one closes, or before you add any, other windows use the full width; the strip
comes back when one of its apps opens. This is checked for each monitor and the
workspace it shows. While some of the apps are open, the strip's height is
shared among them according to their height shares. Reopening a matching app
restores its position in the order and recalculates every tile.
After an assigned window closes, its slot only reclaims a window of that app
that opens later; windows that were already open elsewhere are left alone. Identification uses exact window class, preferring
the selected window within the current session. Terminal slots never fall back
to an arbitrary window of the same terminal class: after closing, they reclaim
a window only when its title exactly matches the saved title and is unique.
If that title changes across launches, remove and re-add the intended window. Use separate web-app
windows for sites such as YouTube.

## Configuration and recovery

- `~/.config/omarchy/edge-strip.json`: versioned profiles, source of truth.
- `edge-strip.json.previous`: configuration before the last successful save attempt.
- `$XDG_RUNTIME_DIR/omarchy-edge-strip/`: local control socket, controller state, and
  window recovery journal, limited to the current login/session. An unreadable journal is set
  aside as `journal.corrupt-*.json` and reported in the panel; the controller keeps running.
- `reservations.json` in the runtime directory: controller requests consumed by
  the service's side surfaces. Requests are scoped to the current compositor session.
- `bridge.lua`: notifies the controller when monitor geometry or layer reservations
  change. While a strip is active on a scrolling workspace, horizontal directional
  focus uses scrolling's column navigation for tiled windows. Existing keybindings
  are preserved; other layouts, floating windows, and monitors without a strip use
  ordinary focus. It does not wrap or modify monitor rules.

The controller waits for the compositor to apply side reservations before laying
out apps, while continuing to process workspace events and status requests.
Apply finishes after the reservations are acknowledged; failed applies restore
the previous settings. Surfaces disappear when the shell/service stops. Existing monitor
settings and reservations remain under your control.

```bash
python3 backend.py request '{"action":"status"}'
python3 backend.py request '{"action":"reapply"}'
```

Turning off **Enable Edge Strip** releases its reservations and restores managed
windows. For complete integration removal:

```bash
python3 uninstall.py
```

This disables the plugin, removes its two-line Lua loader from
`hyprland.lua` and any legacy bar adapters, and reloads Hyprland/the shell. It
keeps the checkout, profiles, backups, and your local bar clone. Afterwards,
`omarchy plugin remove io.github.dfrost90.edge-strip` is optional.

If you remove the plugin without running the uninstall script first, the loader
stays in `hyprland.lua` but does nothing because `bridge.lua` is gone. You can
delete the two lines marked `-- Edge Strip monitor bridge` by hand.

## Limits

- Strip margins follow Hyprland's `general:gaps_out` (around the strip) and
  `general:gaps_in` (twice that between apps), read again after a config reload.

- Full-width integration is verified with the standard horizontal Omarchy bar.
  No custom clone is required, so upstream bar updates remain available. Arbitrary
  third-party bars (especially Overlay-layer bars) are not guaranteed compatible.
- True fullscreen can cover the strip. Fullscreen and grouped windows aren't
  offered as new assignments. The controller doesn't close applications.
- Windows are floating. Apply, workspace switches, and relevant compositor
  events restore their slot geometry; this is not a hard compositor drag lock.
- App minimum heights are detected after resizing; other tiles share the remaining
  space while retaining gaps. If minimum heights cannot fit, use fewer slots or a
  taller monitor. Apps may also enforce a minimum width; the strip expands automatically after
  the app acknowledges its requested size, and the panel shows the width the apps
  need. The saved percentage stays unchanged.
  Width constraints are remembered for the lifetime of that window; reopening
  the app lets the controller detect a changed minimum.
- Geometry covers scale, rotation and monitor offsets in tests. Physical
  multi-monitor hotplug has not yet been verified on hardware.

Window search supports direct typing, selection, cursor movement, and deletion.
Clipboard paste and IME composition are unavailable in this search field.
Height shares are selected from 1–10.

## Development and verification

```bash
scripts/check.sh
```

In an explicitly authorized desktop session:

```bash
python3 tests/live_verify.py
```

The live test temporarily changes workspace and strip settings, checks actual
monitor/window/bar geometry, and restores the initial settings in `finally`.
It targets the focused monitor, adapts to its size, and tests a temporary empty
workspace. Run it only when temporary layout changes are acceptable. Physical
multi-monitor behavior still needs hardware verification.

For QML changes in a symlinked checkout, rescan the plugin and restart the shell
when necessary; the shell's file watcher may not follow changes under symlinks.

`ProfileModel.js` contains the panel's profile grouping and serialization logic.
The controller separates snapshot indexing, assignment and geometry planning,
window updates, and recovery. Reservation acknowledgements run through the daemon
event loop; a no-change pass reads one compositor snapshot and leaves the recovery
journal untouched. The test suite includes an isolated daemon with a fake
compositor to exercise deferred saves without changing the desktop.

License: MIT.

## Release status

This checkout is version 0.1.16, a preview with bar-independent reservations. See [CHANGELOG.md](CHANGELOG.md)
and [release/RELEASE.md](release/RELEASE.md) for verification and publication steps.
The plugin ID is `io.github.dfrost90.edge-strip`; it is permanent and matches
the display name, Edge Strip (previously Oma Edge). Node.js and Lua are development
test dependencies, not additional runtime services.
