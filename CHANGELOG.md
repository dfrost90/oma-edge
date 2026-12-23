# Changelog

## Unreleased

## 0.1.16 — No empty strips, steadier with several monitors

- With several monitors, a strip window no longer jumps back and forth when its
  workspace doesn't exist yet and another monitor is focused. The workspace is
  created on the strip's monitor. Released windows also get their workspace back
  on the monitor it was on.
- If you move a strip's workspace to another monitor, the strip leaves it there
  until you open that workspace on the strip's monitor again.
- Panel: when you edit a strip on another monitor, the workspace row shows that
  monitor's workspaces, and changing monitor keeps the selected numbers.
- A profile that no longer fits its monitor doesn't block changes to other
  profiles.
- The strip updates when a window joins or leaves a group, and when Omarchy's
  workspace blocks change after the monitor events. It also retries by itself
  after a failed Hyprland call.
- A strip no longer holds empty space: when none of its apps are open, other
  windows use the full width, and the strip comes back when one of them opens.

## 0.1.15 — Strips follow workspace block changes

- Strips stay on their workspaces when Omarchy gives a monitor another block of
  ten (for example 21-30 becoming 1-10). Profiles were tied to the old numbers,
  so their windows went to a hidden workspace. Existing profiles follow along
  without changes.

## 0.1.14 — Edge Strip name, new preview and shared-profile fix

- A profile shared by several workspaces, or an All workspaces profile with a
  customized workspace, no longer takes a second window of the same app (for
  example another Firefox window from a different workspace) for the
  workspaces that aren't showing. Their one window moves to the workspace in
  view, and a window that replaces it after it closes is shared the same way.
- The preview card and demo are now a simplified animation with the Edge Strip
  name, rendered from `docs/promo/animation.html` by `scripts/render-promo.js`.
  The screen-capture demo, its capture script and the generated-image prompt
  are gone, and the demo files are about 3.7 MB instead of 14 MB.
- The plugin is now called **Edge Strip** in the bar, panel, messages and
  docs, matching its permanent ID `io.github.dfrost90.edge-strip`. It was
  called Oma Edge. Nothing changes for installed copies: the ID, settings
  file and Hyprland bridge stay the same.
- App rows in the panel show just the app name (Telegram, Discord) instead of
  adding the window title, which changes with the chat or channel. The title is
  still shown when two slots hold the same app, such as two terminals.
- The panel shows the strip's width limits: the hint notes the smallest (10%)
  and largest (45%) setting, and when an app's own minimum width keeps the
  strip wider than the setting, it says how much the apps need (for example
  "15%, apps need 23%") and the preview is drawn at that width. The service
  publishes these per-slot minimums in its state file.
- The width slider is gone: scroll over the layout preview to resize the strip
  (1% per notch, 10–45%), or focus the preview and use the arrow keys. The
  hint "Scroll preview to resize" and the current width sit where the slider
  was, and the side buttons are now **L** and **R**.
- Widening the strip and then narrowing it again within two seconds no longer
  locks it at the wider size. The service mistook the window following the
  newer, wider resize for an app minimum width and kept it for the window's
  lifetime.
- Strip apps keep Omarchy's floating titlebar off again after a disable,
  enable or Hyprland reload. hyprbars only re-checks rules when a rule is
  added, so the controller re-adds its no-titlebar rule after tagging or
  untagging windows.
- `bridge.lua` and the service now use the same rule to decide whether the
  plugin is enabled: its ID must be an entry of `plugins` or a `bar.layout`
  section in `shell.json`. A mention elsewhere, such as saved plugin settings,
  no longer keeps the bridge loaded.
- Disabling the plugin now stops the Hyprland bridge too. `bridge.lua` loads
  only while the plugin is enabled, and disabling reloads Hyprland once so the
  layout hook and focus wrapper are gone from the running session. Enabling
  again brings them back. Neither edits `hyprland.lua`.
- No separate setup step: the standard `omarchy plugin add ... --enable`
  install now works on its own. The service adds the Hyprland bridge loader to
  `hyprland.lua` when it starts (backed up, rolled back on a config error) and
  the README documents exactly what that changes.
- Workspace chips follow Omarchy's per-monitor numbering: a monitor on
  workspaces 21-30 shows them as 1-10, like the bar, instead of offering 1-5
  and labeling the current workspace 21. Saved profiles are unchanged.
- The panel no longer fails with `'id'` on Hyprland 0.57, which leaves the id
  off special workspaces.
- The panel sizes to its content instead of a fixed width.
- Apps show their friendly name from the desktop entry (Telegram, not
  `org.telegram.desktop`), and the "Strip width" caption is gone.
- Strip apps no longer get the titlebar Omarchy 4.6 adds to floating windows.
- The **Here** row is now **Strip**, with an on/off switch in place of the
  **Strip** / **No strip here** buttons.
- Strip margins follow Hyprland's `gaps_out` and `gaps_in` settings instead of
  fixed 12/14 px, and update after a Hyprland config reload.
- The installer checks for Hyprland 0.56 or newer and stops with a clear message
  on older versions.
- An unreadable recovery journal no longer crashes the controller in a restart
  loop. It is set aside as `journal.corrupt-*.json` and the panel reports it.
- Release archives leave out the demo GIF, video and desktop capture (about 14 MB).

## 0.1.13 — Safer reclaiming and a simpler panel

- When an assigned app closes, reclaim only a window of that app opened afterwards,
  instead of moving another window that was already open (for example a second
  browser window on another workspace).
- A profile that no longer fits one monitor no longer stops updates on other
  monitors. Its windows stay in place and the panel names the affected monitor.
- React to workspace moves and renames between monitors, and to window title
  changes while an assigned app is waiting to reopen.
- Simpler panel: it opens on the current workspace's profile (no **New** button),
  changes apply live with **Undo** instead of Apply/Discard, **All** is a chip in
  the workspace row, **Customize** creates a workspace override from an All
  workspaces profile, and **No strip here** replaces "Use strip in this profile".
- Left/Right buttons (or click the preview) replace the edge dropdown.
- The window picker hides windows that are already in a strip; app rows show
  "app · title".
- Removing a profile is undoable.
- New `backend.py toggle-active` command adds or removes the focused window,
  for use from a keybinding.
- New bar icon: a frame with two solid app tiles on its edge.

## 0.1.12 — Restore theme colors and streamline reconciliation

- Preserve the selected profile and unsaved edits when applying settings fails.
- Extract profile transformations into a shared model and retain slot IDs across
  app reordering, weight changes and workspace edits.
- Split reconciliation into snapshot indexing, constraint tracking, profile and
  geometry planning, window updates, and recovery stages.
- Avoid the second compositor snapshot when nothing changes, and skip identical
  recovery journal writes while retaining records before window mutations.
- Apply monitor reservations together without blocking the event loop. Complete
  save replies after acknowledgement or rollback, while continuing to serve status.
- Qualify shell palette references so QML resolves Omarchy's Color singleton.
  Restore theme colors for custom labels, the header icon, layout preview and window picker.

## 0.1.11 — Avoid unsolicited clipboard reads

- Prevent Oma Edge controls from triggering native Qt clipboard reads on clipboard changes. Weight uses a 1–10 selector; window search accepts bounded keyboard input without paste or input-method composition.
- Add keyboard editing regression tests and an isolated, bounded Wayland clipboard reproducer.

## 0.1.10 — Navigate scrolling columns beside edge apps

- Replace the panel screenshot with a promotional preview built from a separate
  demo workspace containing only fictional content.
- Replace the grid glyph with a theme-aware work-area-and-edge-strip icon in
  both the bar and panel header.
- Fix horizontal focus getting stuck with a floating edge app beside scrolling
  columns. Preserve configured bindings and use column navigation only for tiled
  scrolling windows on monitors with an active strip reservation. Ordinary focus
  resumes automatically when the strip is disabled.

## 0.1.9 — Keep profile data out of process arguments

- Send panel requests through a private stdin pipe instead of command-line JSON,
  preventing saved window titles from appearing in process listings.
- Bound stdin requests to 1 MB and reject malformed JSON without echoing input.
- Cover private request transport and actual process arguments in regression tests.


## 0.1.8 — Fit apps on smaller screens

- Expand strip reservations to fit acknowledged app minimum widths, including
  scaled displays. Keep the saved width as the preferred minimum.
- Recalculate the strip when constrained apps close or assignments change.
- Show “No profiles” and “New profile” instead of the internal -1 index.
- Disable the profile selector when there are no saved profiles.

## 0.1.7 — Recover reservations after startup

- Retry loading reservation data when the runtime file is missing at login.
- Automatically retry failed reservations without requiring a shell restart.
- Reset the window picker after adding an app so the next selection works reliably.

- Preserve live window bindings for unchanged selections when adding, reordering,
  or resizing slots, even when the panel regenerates slot IDs.
- Retain identity-checked bindings across controller and compositor reloads.
- Keep terminal matching strict: a changed selection or reused window identity
  does not inherit the previous terminal binding.

## 0.1.6 — Bar-independent reservations

- Reserve strip space with the plugin's own input-transparent Overlay surfaces.
  The standard Top-layer bar stays full-width without a clone or bar patches.
- Keep the active bar selection during setup; remove legacy adapter blocks from
  saved user clones with backups. OmaChat can keep the standard bar's service access.
- Wait for actual compositor reservations before positioning apps, and recover
  current reservations from live surfaces after service/configuration reloads.
- Stop wrapping monitor rules; the Lua bridge only forwards layout-change events.

## 0.1.5 — Stable full-width bar

- Keep horizontal bars full-width and remove the full-width toggle.
- Separate bar drawing from its height reservation to eliminate the transient
  shrink when workspace strip reservations change. No state watcher or delayed
  margin compensation is needed.
- Upgrade older bar adapters reversibly when rerunning `python3 install.py`.
- Accept older profiles while dropping the obsolete `fullBar` setting.
- Live checks confirm stable bar geometry and surface identity through workspace
  switches, correct left/right reservations, and cleanup when disabled.

## 0.1.4 — Keep terminal window selections distinct

- Identify picker options by window identity instead of changing list positions.
- Prefer the explicitly selected window over stale slot bindings.
- Prevent terminal slots from claiming unrelated terminals when the selected app closes.
  Reopened terminals require a unique exact match to the saved window title.
- Clear stale bindings when saving or reloading profiles.

## 0.1.3 — Preserve selected window titles

- Preserve the selected window title in app slot labels, so terminal apps such
  as Cliamp and Nvim are not relabeled as their terminal class (for example, kitty).
- Existing slots retain their saved labels; remove and re-add them to capture the title.
  Class-based matching on reopen is unchanged.

## 0.1.2 — Preserve gaps around minimum-size apps

- Respect minimum app heights such as Telegram’s instead of overlapping the next tile.
- Recheck asynchronous resize acknowledgements and redistribute the remaining height.
- Verified kitty / Telegram / YouTube at 427 / 504 / 427 px with 14 px gaps.

## 0.1.1 — Dynamic tile heights

- Divide strip height among currently present apps instead of reserving empty slots.
- Reflow on app close/reopen and assignment removal; preserve configured order and height shares.
- Verify three equal tiles become two equal tiles and return to thirds on reopening.

## 0.1.0 — Initial preview

- Reserve a left/right monitor strip for up to six app windows while retaining native tiling.
- Share profiles across selected workspaces or use an all-workspaces fallback.
- Configure width, app order, height shares, and bar coverage in a native Omarchy panel.
- Restore managed windows and reservations when disabled or uninstalled.
- Validate grouped settings and reject conflicting profiles before applying.
- Index window candidates by app class; coalesce compositor events without indefinite debounce.
- Use private atomic state writes and safely decode installed paths containing spaces.
- Preflight installation before mutations; roll back changed configuration on setup failure.

Tested on Omarchy 4.0.4 / Hyprland 0.56.2. Physical multi-monitor hotplug remains unverified.
