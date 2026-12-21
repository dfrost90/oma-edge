#!/usr/bin/env python3
"""Set up Edge Strip's Hyprland bridge without replacing or modifying the active bar.

The plugin's service runs ensure_bridge() itself when it starts, so the standard
`omarchy plugin add ... --enable` installation needs no extra step. Running this
script by hand is only needed for a source checkout outside the plugins folder.
Its scope is limited to the files listed in README.md under "What setup changes".
"""
import argparse
import datetime
import json
import os
import re
from pathlib import Path
import shutil
import subprocess

ID = 'io.github.dfrost90.edge-strip'
ROOT = Path(__file__).resolve().parent
CFG = Path(os.environ.get('XDG_CONFIG_HOME', str(Path.home()/'.config')))
STAMP = datetime.datetime.now().strftime('%Y%m%d-%H%M%S-%f')
BACKUP = CFG/'omarchy/edge-strip-backups'/STAMP
ORIGINALS = {}

def run(*args):
    return subprocess.run(args, check=True, text=True, capture_output=True, timeout=30).stdout

def backup(path):
    BACKUP.mkdir(parents=True, exist_ok=True)
    dest = BACKUP/path.relative_to(CFG)
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(path, dest)

def remember(path):
    if path not in ORIGINALS:
        ORIGINALS[path] = path.read_bytes() if path.exists() else None

def write(path, text):
    if path.exists() and path.read_text() == text:
        return
    remember(path)
    if path.exists(): backup(path)
    path.write_text(text)

def remove_bar_adapter(text):
    text = re.sub(r'\n  // EDGE STRIP BAR BEGIN.*?  // EDGE STRIP BAR END\n', '', text, flags=re.S)
    text = re.sub(r'\n    // EDGE STRIP RESERVATION BEGIN.*?    // EDGE STRIP RESERVATION END\n', '', text, flags=re.S)
    text = text.replace('    exclusionMode: root.barHidden || !root.vertical ? ExclusionMode.Ignore : ExclusionMode.Auto // EDGE STRIP EXCLUSION',
                        '    exclusionMode: root.barHidden ? ExclusionMode.Ignore : ExclusionMode.Auto')
    for side in ('left', 'right'):
        text = text.replace('root.edgeStripMargin(barWindow.screen, "'+side+'") // EDGE STRIP MARGIN', '0')
    return text

def remove_legacy_bar_adapters():
    # Upgrade only user-owned files carrying our exact integration markers.
    for path in (CFG/'omarchy/plugins').glob('*/Bar.qml'):
        text = path.read_text()
        clean = remove_bar_adapter(text)
        if clean != text:
            write(path, clean)

BRIDGE_MARKER = '-- Edge Strip monitor bridge (must precede monitor configuration)'
BRIDGE_BLOCK = re.compile(re.escape(BRIDGE_MARKER) + r'\n[^\n]*\n\n?')

def bridge_path():
    """bridge.lua through the plugins-folder path when that is where we live."""
    target = CFG/'omarchy/plugins'/ID
    try:
        linked = target.resolve() == ROOT
    except OSError:
        linked = False
    return (target if linked else ROOT)/'bridge.lua'

def bridge_loader(path):
    # Lua long strings avoid shell/string interpolation of the path. The loader
    # is guarded, so it does nothing if the plugin folder is later removed.
    bridge = str(path)
    if ']]' in bridge:
        raise SystemExit('Unsupported path')
    return (BRIDGE_MARKER + '\ndo local f = io.open([[' + bridge + ']], "r"); '
            'if f then f:close(); dofile([[' + bridge + ']]) end end\n\n')

def remove_bridge_loader(text):
    return BRIDGE_BLOCK.sub('', text)

def add_bridge_loader(hypr):
    """Put the bridge loader first in hyprland.lua. Returns True if the file changed.

    A current loader is left where it is, so a user who moved it keeps that order.
    """
    text = hypr.read_text()
    wanted = bridge_loader(bridge_path())
    if wanted.rstrip('\n') + '\n' in text:
        return False
    write(hypr, wanted + remove_bridge_loader(text))
    return True

def bridge_marker():
    runtime = os.environ.get('XDG_RUNTIME_DIR')
    return Path(runtime)/'omarchy-edge-strip-bridge' if runtime else None

def bridge_active():
    """Whether bridge.lua loaded (plugin enabled) in this Hyprland session."""
    marker = bridge_marker()
    try:
        return marker is not None and marker.read_text() == os.environ.get('HYPRLAND_INSTANCE_SIGNATURE', '')
    except OSError:
        return False

def reload_without_new_errors():
    # Only errors the reload introduced count; existing ones are the user's.
    before = run('hyprctl', 'configerrors').strip()
    run('hyprctl', 'reload')
    errors = run('hyprctl', 'configerrors').strip()
    if errors and errors != before:
        raise RuntimeError(errors)

def unload_bridge():
    """After the plugin is disabled, reload Hyprland so bridge.lua's gate drops its hooks."""
    marker = bridge_marker()
    if marker is None or not marker.exists():
        return False
    run('hyprctl', 'reload')
    return True

def restore_originals():
    for path, original in reversed(list(ORIGINALS.items())):
        if original is None:
            path.unlink(missing_ok=True)
        else:
            path.write_bytes(original)
    ORIGINALS.clear()

def ensure_bridge():
    """Load bridge.lua from the user's Hyprland config, as the service does on start.

    Changes only ~/.config/hypr/hyprland.lua (backed up first) and reloads Hyprland
    when the loader was added or moved, or when the bridge isn't loaded in this
    session yet (after re-enabling). A config error rolls the file back.
    Returns an empty string, or a message explaining why the bridge isn't active.
    """
    hypr = CFG/'hypr/hyprland.lua'
    if not hypr.is_file():
        return 'Edge Strip needs Hyprland Lua configuration (~/.config/hypr/hyprland.lua).'
    version = hyprland_version()
    if version is not None and version[:2] < MIN_HYPRLAND:
        return 'Edge Strip needs Hyprland 0.56 or newer; this session runs ' + '.'.join(map(str, version)) + '.'
    try:
        if not add_bridge_loader(hypr):
            if bridge_marker() is None or bridge_active():
                return ''
            # Loader present but the bridge was skipped while the plugin was
            # disabled: reload once so it loads now that the service runs.
        reload_without_new_errors()
    except (Exception, SystemExit) as exc:
        changed = bool(ORIGINALS)
        restore_originals()
        if changed:
            try:
                run('hyprctl', 'reload')
            except (OSError, subprocess.SubprocessError):
                pass
        return 'Could not set up the Edge Strip Hyprland bridge; hyprland.lua was left unchanged: ' + str(exc)
    if ORIGINALS:
        print('Added the Edge Strip bridge loader to', hypr, '- backup in', BACKUP)
    return ''

MIN_HYPRLAND = (0, 56)  # Lua configuration with typed dispatchers.

def hyprland_version():
    """The running Hyprland version as a tuple, or None if it can't be read."""
    try:
        info = json.loads(run('hyprctl', 'version', '-j'))
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    for key in ('tag', 'version'):
        match = re.search(r'(\d+)\.(\d+)(?:\.(\d+))?', str(info.get(key, '')) if isinstance(info, dict) else '')
        if match:
            return tuple(int(n or 0) for n in match.groups())
    return None

def check_hyprland():
    version = hyprland_version()
    if version is None:
        print('Warning: could not read the Hyprland version; Edge Strip needs 0.56 or newer.')
    elif version[:2] < MIN_HYPRLAND:
        raise SystemExit('Edge Strip needs Hyprland 0.56 or newer (Lua configuration with typed '
                         'dispatchers); this session runs ' + '.'.join(map(str, version)) + '.')
    return version

def preflight():
    for command in ('hyprctl', 'omarchy', 'omarchy-shell'):
        if not shutil.which(command):
            raise SystemExit(f'Required command not found: {command}')
    check_hyprland()
    target = CFG/'omarchy/plugins'/ID
    if (target.exists() or target.is_symlink()) and target.resolve() != ROOT:
        raise SystemExit(f'{target} already exists; refusing to overwrite another installation')
    if ']]' in str(target/'bridge.lua'):
        raise SystemExit('Unsupported path')
    hypr = CFG/'hypr/hyprland.lua'
    shell_file = CFG/'omarchy/shell.json'
    if not hypr.is_file() or not shell_file.is_file():
        raise SystemExit('Requires Omarchy 4 with Hyprland Lua configuration')
    return hypr, shell_file

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true', help='Check compatibility without changing files')
    args = parser.parse_args()
    hypr, shell_file = preflight()
    if args.check:
        print('Edge Strip installation preflight passed; no files changed.')
        return
    remember(shell_file)
    remove_legacy_bar_adapters()
    target = CFG/'omarchy/plugins'/ID
    if target.exists() and target.resolve() != ROOT:
        raise SystemExit(f'{target} already exists; refusing to overwrite another installation')
    if not target.exists():
        target.symlink_to(ROOT, target_is_directory=True)
    add_bridge_loader(hypr)
    run('hyprctl', 'reload')
    errors = run('hyprctl', 'configerrors').strip()
    if errors: raise SystemExit(errors)
    run('omarchy-shell', 'shell', 'rescanPlugins')
    run('omarchy', 'plugin', 'enable', ID)
    run('omarchy', 'restart', 'shell')
    print('Installed Edge Strip. Backups:', BACKUP)

def install_safely():
    target = CFG/'omarchy/plugins'/ID
    created_link = not (target.exists() or target.is_symlink())
    try:
        main()
    except (Exception, SystemExit) as exc:
        if isinstance(exc, SystemExit) and exc.code in (None, 0):
            raise
        restored = bool(ORIGINALS)
        restore_originals()
        if created_link and target.is_symlink() and target.resolve() == ROOT:
            target.unlink()
        if restored:
            # Reload restored integration files and the prior bar selection.
            for command in (('hyprctl', 'reload'), ('omarchy', 'restart', 'shell')):
                try:
                    run(*command)
                except (OSError, subprocess.SubprocessError):
                    pass
            print('Installation failed; prior configuration restored. Backups:', BACKUP)
        raise

if __name__ == '__main__': install_safely()
