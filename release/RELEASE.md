# Edge Strip 0.1.15

Strips now stay on their workspaces when Omarchy gives a monitor another block
of ten Hyprland workspaces, for example 21-30 becoming 1-10. Profiles were tied
to the old numbers, so the strip stayed behind and its windows went to a hidden
workspace. Each profile now keeps its position (1-10) within the monitor's
current block, both at start and while running, and windows released from a
strip return to the matching workspace.

All workspaces profiles, named workspaces and monitors without a known block
are unchanged. If two profiles would land on the same workspace, the one
already there keeps it and the other stays put.

## Verification

- 99 Python tests, including five workspace-block tests that fail on 0.1.14,
  plus the panel and Lua bridge tests (`scripts/check.sh`).

The block change is covered by simulated tests only; it has no recorded live
desktop check. Physical multi-monitor hotplug remains unverified.

## Updating

No migration. Rerun `install.py` in a source checkout, or update through the
marketplace. Marketplace verification must target the final full commit SHA
for this release; it does not cover later upstream changes or replace a
security audit.
