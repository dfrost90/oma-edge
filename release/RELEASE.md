# Edge Strip 0.1.16

A strip no longer holds empty space. When none of its apps are open, other
windows use the full width, and the strip comes back when one of them opens.
This is the default and has no setting.

With several monitors, a strip window no longer jumps back and forth when its
workspace doesn't exist yet and another monitor is focused: the workspace is
created on the strip's monitor. If you move a strip's workspace to another
monitor, the strip leaves it there until you open that workspace on the strip's
monitor again, save strip settings or reconnect the monitor.

The panel shows the edited monitor's workspaces, a profile that no longer fits
its monitor doesn't block other changes, and the strip updates on more window
and workspace changes and retries failed Hyprland calls. See the changelog.

## Verification

- 118 Python tests, including simulated workspace creation that reproduces the
  jumping on 0.1.15, plus the panel and Lua bridge tests (`scripts/check.sh`).
- Live desktop checks on Hyprland 0.57.2: empty strips on a single-monitor
  laptop, and the jumping fix with a virtual second monitor.

A physical second monitor and hotplug remain unverified.

## Updating

No migration. Rerun `install.py` in a source checkout, or update through the
marketplace. Marketplace verification must target the final full commit SHA
for this release; it does not cover later upstream changes or replace a
security audit.
