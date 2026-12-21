# Capabilities and reporting

Edge Strip runs as the logged-in user. It reads window classes, titles, geometry,
and workspace/monitor state through local Hyprland IPC. It moves/resizes/pins
assigned windows and reserves side space using transparent, input-transparent
Wayland layer surfaces owned by the service. The Lua bridge emits layout
notifications and wraps horizontal directional focus for tiled scrolling windows
on monitors with an active strip reservation. It uses native column navigation
in that case and ordinary focus elsewhere; monitor configuration is not modified.
The panel and controller communicate through a private Unix socket; runtime
state and configuration files are written with user-only permissions. Panel
requests pass to the helper over stdin, never as command-line arguments; this
keeps saved window titles out of process listings. The legacy CLI JSON argument
form remains available for non-sensitive requests such as status; use
`python3 backend.py request-stdin` for payloads containing private data.

When its service starts, the plugin adds a two-line guarded loader for
`bridge.lua` to `~/.config/hypr/hyprland.lua` if it isn't there yet, after
backing the file up, and reloads Hyprland; a config error restores the original.
`install.py` (source checkouts) makes the same change and links the checkout into
the plugins folder. The bridge loads only while the plugin is enabled in
`shell.json`; disabling the plugin reloads Hyprland so its hooks are dropped,
without editing `hyprland.lua`. The bridge's only write is the runtime marker
`$XDG_RUNTIME_DIR/omarchy-edge-strip-bridge`. See README "What setup changes"
and "Disabling" for the exact scope. Upgrades remove legacy Edge Strip adapter blocks from user bar clones;
new installs do not clone or patch bars. Uninstall reverses those integrations.
The plugin does not make network requests, download code, install packages,
request root access, collect analytics, or read application contents.

Report reproducible bugs through the repository's issue tracker after it is
published. Avoid attaching unredacted state.json or status output: they include
window titles and application identifiers. Use GitHub private vulnerability
reporting if enabled; do not post sensitive exploit details publicly.

## Clipboard isolation

The weight selector and window picker must not instantiate editable native Qt
text controls. On the tested Qt 6.11.2 build, `q_canPasteChanged()` eagerly calls
`QMimeData::text()` on clipboard changes. A streaming Wayland provider can block
the shell before validation. The search field stays native-read-only and updates
a 256-code-unit query from keyboard events; native paste, cut, and IME composition
are intentionally unavailable. Cursor navigation and selection remain supported.
This mitigation covers Edge Strip's controls, not unrelated shell components.
See [local verification](docs/clipboard-verification.md).
