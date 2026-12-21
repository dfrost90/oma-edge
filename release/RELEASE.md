# Edge Strip 0.1.14

The plugin is now called **Edge Strip** in the bar, panel, messages and docs,
matching its permanent ID `io.github.dfrost90.edge-strip`. Installed copies keep
their ID, settings file and Hyprland bridge.

A profile shared by several workspaces, or an All workspaces profile with a
customized workspace, no longer takes a second window of the same app from
another workspace for the workspaces that aren't showing. Its one window moves
to the workspace in view instead of two windows swapping.

The preview card and demo are now a short animation rendered from
`docs/promo/animation.html` by `scripts/render-promo.js` (about 3.7 MB instead
of 14 MB). App rows in the panel show just the app name.

## Verification

- 94 Python tests, including six shared-window tests that fail on 0.1.13, plus
  the panel tests (`scripts/check.sh`).
- Live desktop check on Omarchy with Hyprland 0.57.2: a profile shared by two
  workspaces with a second window of the same app on a third. On 0.1.13 that
  window was pulled in and swapped on every switch; on this version it stayed
  put.

Physical multi-monitor hotplug remains unverified.

## Updating

No migration. Rerun `install.py` in a source checkout, or update through the
marketplace. Marketplace verification must target the final full commit SHA
for this release; it does not cover later upstream changes or replace a
security audit.
