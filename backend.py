#!/usr/bin/env python3
"""Edge Strip: event-driven Hyprland controller and local panel RPC."""
import copy
import fcntl
import json
import math
import os
from pathlib import Path
import re
import select
import signal
import socket
import subprocess
import sys
import tempfile
import time

CONFIG = Path(os.environ.get('XDG_CONFIG_HOME', str(Path.home() / '.config'))) / 'omarchy/edge-strip.json'
RUNTIME = Path(os.environ.get('XDG_RUNTIME_DIR', f'/run/user/{os.getuid()}')) / 'omarchy-edge-strip'
# Omarchy's workspace block for each monitor, as its bar and our panel read it.
BLOCKS = Path(os.environ.get('XDG_STATE_HOME') or Path.home() / '.local/state') / 'omarchy/monitors/workspaces'
BLOCK_SLOTS = 10
DEFAULT = {'version': 1, 'enabled': True, 'profiles': []}

def atomic_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    # A unique, private sibling avoids collisions between recovery and daemon writes.
    fd, name = tempfile.mkstemp(prefix=path.name + '.', suffix='.tmp', dir=path.parent)
    tmp = Path(name)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.write('\n')
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)

def lua_string(value):
    # Byte escapes are unambiguous in Lua, including quotes/newlines/Unicode.
    return '"' + ''.join('\\%03d' % b for b in str(value).encode()) + '"'

def validate(data):
    if not isinstance(data, dict) or data.get('version') != 1:
        raise ValueError('Unsupported configuration version')
    if type(data.get('enabled')) is not bool or not isinstance(data.get('profiles'), list):
        raise ValueError('Expected enabled flag and profiles list')
    if len(data['profiles']) > 100:
        raise ValueError('Too many profiles')
    result = {'version': 1, 'enabled': data['enabled'], 'profiles': []}
    seen = set()
    ids = set()
    groups = {}
    for p in data['profiles']:
        if not isinstance(p, dict):
            raise ValueError('Each profile must be an object')
        monitor, workspace = p.get('monitor', ''), p.get('workspace', '')
        for value in (monitor, workspace):
            if not isinstance(value, str) or not value or len(value) > 200 or any(c in value for c in ',\n\r\x00'):
                raise ValueError('Choose a valid monitor and workspace')
        if workspace != '*' and not (re.fullmatch(r'[1-9][0-9]*', workspace) or (workspace.startswith('name:') and len(workspace) > 5)):
            raise ValueError('Workspace must be a positive number, name:NAME, or *')
        key = (monitor, workspace)
        if key in seen:
            raise ValueError('Only one profile per monitor/workspace is allowed')
        seen.add(key)
        width = p.get('width', 20)
        if type(width) not in (int, float) or not math.isfinite(width) or not 10 <= width <= 45:
            raise ValueError('Strip width must be between 10% and 45%')
        if p.get('side') not in ('left', 'right'):
            raise ValueError('Choose left or right')
        if type(p.get('enabled')) is not bool:
            raise ValueError('Expected enabled flag')
        slots = p.get('slots', [])
        if not isinstance(slots, list) or len(slots) > 6:
            raise ValueError('A strip supports up to six app slots')
        clean_slots = []
        for s in slots:
            if not isinstance(s, dict):
                raise ValueError('Each app slot must be an object')
            ident, cls = s.get('id', ''), s.get('class', '')
            if not isinstance(ident, str) or not re.fullmatch('[A-Za-z0-9_-]{1,80}', ident) or ident in ids:
                raise ValueError('App slot IDs must be unique')
            ids.add(ident)
            if not isinstance(cls, str) or not cls or len(cls) > 512:
                raise ValueError('Choose an app window')
            weight = s.get('weight', 1)
            if type(weight) not in (int, float) or not math.isfinite(weight) or not 1 <= weight <= 10:
                raise ValueError('App height weight must be between 1 and 10')
            clean_slots.append({'id': ident, 'class': cls, 'label': str(s.get('label', cls))[:200],
                                'weight': weight, 'preferred': str(s.get('preferred', ''))[:100],
                                'windowTitle': str(s.get('windowTitle', ''))[:4096]})
        result['profiles'].append({'monitor': monitor, 'workspace': workspace, 'enabled': p['enabled'],
                                   'width': width, 'side': p['side'], 'slots': clean_slots})
        if 'group' in p:
            group = p['group']
            if not isinstance(group, str) or not re.fullmatch('[A-Za-z0-9_-]{1,80}', group):
                raise ValueError('Invalid workspace group')
            clean = result['profiles'][-1]
            signature = {k: v for k, v in clean.items() if k not in ('workspace', 'slots')}
            signature['slots'] = [{k: v for k, v in slot.items() if k != 'id'} for slot in clean['slots']]
            if group in groups and groups[group] != signature:
                raise ValueError('Grouped workspaces must share monitor, layout and apps')
            groups[group] = signature
            clean['group'] = group

    return result

STRIP_TAG = 'oma-edge'
# Omarchy's hyprbars checks window rules when a window opens, on config reload
# and when a rule is added, but not when a window's tags change. Adding the
# no_bar rule again after tagging or untagging makes it re-check open windows.
# Guarded: the hyprbars: field is only valid while that plugin is loaded.
TITLEBAR_RULE = ('if hl.plugin and hl.plugin.hyprbars then hl.window_rule({ match = { tag = '
                 + '"' + STRIP_TAG + '"' + ' }, ["hyprbars:no_bar"] = true }) end')

def workspace_key(ws):
    # Hyprland 0.57 omits 'id' on special workspaces.
    return str(ws['id']) if ws.get('id', 0) > 0 else (ws['name'] if ws['name'].startswith('special:') else 'name:' + ws['name'])

def read_blocks():
    """Connector -> block, from "block<TAB>connector<TAB>identity" lines."""
    try:
        lines = BLOCKS.read_text().splitlines()
    except (OSError, UnicodeDecodeError):
        return {}  # Omarchy versions without per-monitor workspaces.
    rows = [line.split('\t') for line in lines]
    return {r[1]: int(r[0]) for r in rows if len(r) >= 3 and r[1] and re.fullmatch('[0-9]+', r[0])}

def in_block(workspace, block):
    return str(block * BLOCK_SLOTS + (int(workspace) - 1) % BLOCK_SLOTS + 1)

def follow_blocks(config, blocks):
    """Keep each profile on its position (1-10) in its monitor's block. Omarchy
    can give a monitor another block, which changes its real workspace IDs."""
    config = copy.deepcopy(config)
    taken = {(p['monitor'], p['workspace']) for p in config['profiles']}
    for p in config['profiles']:
        if p['monitor'] not in blocks or not p['workspace'].isdigit():
            continue
        key = (p['monitor'], in_block(p['workspace'], blocks[p['monitor']]))
        # A profile already on that workspace keeps it.
        if key not in taken:
            taken.add(key)
            p['workspace'] = key[1]
    return config

def active_profile(config, monitor):
    if not config['enabled']:
        return None
    ws = workspace_key(monitor['activeWorkspace'])
    matches = [p for p in config['profiles'] if p['monitor'] == monitor['name']]
    p = next((p for p in matches if p['workspace'] == ws), None)
    if p is None:
        p = next((p for p in matches if p['workspace'] == '*'), None)
    return p if p and p['enabled'] else None

def logical_size(m):
    w, h = m['width'], m['height']
    if m.get('transform', 0) % 2:
        w, h = h, w
    return round(w / m['scale']), round(h / m['scale'])

DEFAULT_GAPS = (12, 14)  # Outer margin, space between tiles (logical pixels).

def parse_gap(option, default):
    """Largest side of a Hyprland gap option from `hyprctl getoption -j`."""
    if not isinstance(option, dict):
        return default
    value = option.get('custom', option.get('int'))
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return max(0, int(value))
    if isinstance(value, str):
        numbers = [int(n) for n in re.findall(r'-?\d+', value)]
        if numbers:
            return max(0, max(numbers))
    return default

def geometry(m, p, current=(0, 0), minimums=None, minimum_width=0, gaps=DEFAULT_GAPS):
    outer, between = gaps
    w, h = logical_size(m)
    strip = max(round(w * p['width'] / 100), minimum_width + 2*outer if minimum_width else 0)
    left, top, right, bottom = m.get('reserved', [0, 0, 0, 0])
    left, right = max(0, left-current[0]), max(0, right-current[1])
    if strip > w-left-right:
        raise ValueError('App minimum width does not fit this monitor. Use a wider monitor or reduce app scaling.')
    x = m['x'] + (left if p['side'] == 'left' else w-right-strip)
    y = m['y'] + top + outer
    available = h-top-bottom-2*outer - max(0, len(p['slots'])-1)*between
    if available < len(p['slots'])*100 or strip < 100:
        raise ValueError('Not enough screen space for this many slots')
    floors = minimums or [0] * len(p['slots'])
    if sum(floors) > available:
        raise ValueError('App minimum heights do not fit this strip. Remove an app or use a taller monitor.')
    # Weighted water-filling: fix apps at their minimum, then divide the rest.
    heights = [0] * len(p['slots'])
    remaining = set(range(len(heights)))
    budget = available
    while remaining:
        total = sum(p['slots'][i]['weight'] for i in remaining)
        constrained = [i for i in remaining if budget * p['slots'][i]['weight'] / total < floors[i]]
        if not constrained:
            accumulated = 0
            consumed = 0
            for i in sorted(remaining):
                accumulated += p['slots'][i]['weight']
                end = round(budget * accumulated / total)
                heights[i] = end - consumed
                consumed = end
            break
        for i in constrained:
            heights[i] = floors[i]
            budget -= floors[i]
            remaining.remove(i)
    boxes = []
    for height in heights:
        boxes.append((x+outer, y, strip-2*outer, height))
        y += height + between
    return strip, boxes

def slot_siblings(config):
    """Group slots of different profiles that stand for one window: the same
    slot in each workspace of a shared profile, and slots that picked the same
    window (an All workspaces profile and a workspace customized from it).
    Maps each slot ID to the sorted IDs of its group, itself included."""
    parent = {}
    def find(x):
        while parent.setdefault(x, x) != x:
            x = parent[x]
        return x
    owners = {}
    for n, p in enumerate(config['profiles']):
        for index, s in enumerate(p['slots']):
            find(s['id'])
            keys = [('window', s['class'], s['preferred'])] if s.get('preferred') else []
            if p.get('group'):
                keys.append(('group', p['monitor'], p['group'], index))
            for key in keys:
                other = owners.setdefault(key, (n, s['id']))
                if other[0] != n:
                    parent[find(s['id'])] = find(other[1])
    members = {}
    for x in list(parent):
        members.setdefault(find(x), []).append(x)
    return {x: tuple(sorted(members[find(x)])) for x in parent}

class Hypr:
    def run(self, *args):
        p = subprocess.run(['hyprctl', *args], capture_output=True, text=True, timeout=5)
        output = p.stdout.strip()
        if p.returncode or 'error' in output.lower() or 'not found' in output.lower() or "can't" in output.lower():
            raise RuntimeError(output or p.stderr.strip() or 'Hyprland command failed')
        return output

    def read(self, name):
        # Window titles may contain the word "error": don't interpret JSON as status.
        p = subprocess.run(['hyprctl', '-j', name], capture_output=True, text=True, timeout=5, check=True)
        return json.loads(p.stdout)

    def gaps(self):
        """Strip margins that match the user's Hyprland gaps."""
        options = {}
        for name in ('general:gaps_out', 'general:gaps_in'):
            try:
                p = subprocess.run(['hyprctl', '-j', 'getoption', name], capture_output=True,
                                   text=True, timeout=5, check=True)
                options[name] = json.loads(p.stdout)
            except (OSError, subprocess.SubprocessError, ValueError):
                options[name] = None
        outer = parse_gap(options['general:gaps_out'], DEFAULT_GAPS[0])
        # Hyprland puts gaps_in on both sides of a shared edge.
        between = 2 * parse_gap(options['general:gaps_in'], DEFAULT_GAPS[1] / 2)
        return outer, round(between)

    def reserve(self, desired):
        """Publish all outputs together; the controller observes acknowledgements."""
        atomic_json(RUNTIME/'reservations.json', {
            'session': os.environ.get('HYPRLAND_INSTANCE_SIGNATURE', ''),
            'monitors': desired,
        })

    def reservations(self):
        result = {}
        for name, output in self.read('layers').items():
            widths = [0, 0]
            for group in output.get('levels', {}).values():
                for layer in group:
                    namespace = layer.get('namespace')
                    if namespace in ('omarchy-edge-reserve-left', 'omarchy-edge-reserve-right'):
                        widths[namespace.endswith('right')] += int(layer['w'])
            result[name] = tuple(widths)
        return result

    def dispatch(self, name, value):
        # Lua-configured Hyprland requires typed dispatchers, including over IPC.
        if name == 'pin':
            method, fields = 'pin', 'action="toggle", window='+lua_string(value)
        elif name in ('setfloating', 'settiled'):
            method, fields = 'float', 'action='+lua_string('set' if name == 'setfloating' else 'unset')+', window='+lua_string(value)
        elif name == 'tagwindow':
            tag, window = value.rsplit(',', 1)
            method, fields = 'tag', 'tag='+lua_string(tag)+', window='+lua_string(window)
        elif name == 'movetoworkspacesilent':
            ws, window = value.rsplit(',', 1)
            method, fields = 'move', 'workspace='+lua_string(ws)+', follow=false, window='+lua_string(window)
        elif name == 'moveworkspacetomonitor':
            ws, monitor = value.rsplit(',', 1)
            self.run('eval', 'hl.dispatch(hl.dsp.workspace.move({workspace='+lua_string(ws)+', monitor='+lua_string(monitor)+'}))')
            return
        elif name in ('resizewindowpixel', 'movewindowpixel'):
            coords, window = value.rsplit(',', 1)
            _, x, y = coords.split()
            method = 'resize' if name == 'resizewindowpixel' else 'move'
            fields = f'x={int(x)}, y={int(y)}, relative=false, window='+lua_string(window)
        elif name == 'titlebarrule':
            self.run('eval', TITLEBAR_RULE)
            return
        else:
            raise ValueError('Unsupported window action')
        self.run('eval', 'hl.dispatch(hl.dsp.window.'+method+'({'+fields+'}))')

class Controller:
    def __init__(self, hypr=None):
        self.hypr = hypr or Hypr()
        self.config = copy.deepcopy(DEFAULT)
        self.reservations = {}
        self.managed = {}
        self.bindings = {}
        self.saved_bindings = {}
        # Same-class windows that already existed when a slot's window closed.
        # A slot only reclaims a window that opened afterwards.
        self.exclusions = {}
        # Slot ID -> every slot ID that stands for the same window (see slot_siblings).
        self.siblings = {}
        self.blocks = {}
        # (monitor, workspace) of strips whose workspace was last seen on another
        # monitor (see workspace_ready).
        self.elsewhere = set()
        self.monitor_errors = {}
        self.minimum_heights = {}
        self.minimum_widths = {}
        self.size_requests = {}
        self.gaps = None  # Read from Hyprland on first use and after config reloads.
        self.settle_at = None
        self.error = ''
        self.config_error = ''
        self.notice = ''
        self.last_state = None
        self.last_journal = None
        self.pending_reservation = None
        # Whether this run has published its reservations. The file may still hold
        # widths from a previous run that the shell has yet to load and show.
        self.reservations_published = False
        self.pending_save = None
        self.save_result = None
        self.waiting = False
        self.mutations = 0
        self.titlebars_stale = False
        self.titlebars_checked = False
        self.monitors = []
        self.clients = []
        self.workspaces = []
        self.by_workspace = {}
        self.journal_path = RUNTIME/'journal.json'
        if self.journal_path.exists():
            try:
                self.recover(json.loads(self.journal_path.read_text()))
            except (OSError, ValueError, TypeError, AttributeError) as exc:
                # A damaged journal must not stop the controller from starting.
                # Keep it for inspection and continue without recovery data.
                self.managed, self.saved_bindings, self.exclusions, self.reservations = {}, {}, {}, {}
                kept = self.journal_path.with_name(f'journal.corrupt-{time.time_ns()}.json')
                try:
                    self.journal_path.replace(kept)
                except OSError:
                    kept = self.journal_path
                self.notice = f'Recovery journal was unreadable and was set aside ({kept.name}): {exc}'
                print(self.notice, file=sys.stderr)

    def recover(self, saved):
        if saved.get('session') != os.environ.get('HYPRLAND_INSTANCE_SIGNATURE'):
            return
        managed = saved.get('managed', {})
        if not isinstance(managed, dict) or not all(
                isinstance(v, dict) and 'identity' in v for v in managed.values()):
            raise ValueError('managed windows are malformed')
        self.managed = managed
        self.saved_bindings = dict(saved.get('slot_bindings', {}))
        self.exclusions = {k: set(v) for k, v in saved.get('slot_exclusions', {}).items()}
        self.reservations = {k: tuple(v) for k, v in saved.get('reservations', {}).items()}

    def load(self):
        config = validate(json.loads(CONFIG.read_text())) if CONFIG.exists() else copy.deepcopy(DEFAULT)
        config = follow_blocks(config, read_blocks())
        changed = config != self.config
        if changed:
            self.set_config(config)
        self.config_error = ''
        return changed

    @staticmethod
    def slot_key(profile, slot):
        # Selection-based fallback preserves bindings from older panels that
        # regenerated slot IDs. Stable IDs alone must not retain a replaced app.
        return json.dumps([profile['monitor'], profile['workspace'], slot['class'],
                           slot['preferred'], slot.get('windowTitle', '')])

    def binding_selections(self):
        return {self.slot_key(p, s): self.bindings[s['id']]
                for p in self.config['profiles'] for s in p['slots']
                if s['id'] in self.bindings}

    def set_config(self, config):
        previous = {**self.saved_bindings, **self.binding_selections()}
        self.saved_bindings = {}
        self.bindings = {s['id']: previous[self.slot_key(p, s)]
                         for p in config['profiles'] for s in p['slots']
                         if self.slot_key(p, s) in previous}
        ids = {s['id'] for p in config['profiles'] for s in p['slots']}
        self.exclusions = {k: v for k, v in self.exclusions.items() if k in ids}
        self.siblings = slot_siblings(config)
        self.elsewhere.clear()  # Changed settings apply right away.
        self.config = config

    def journal(self, reservations=None):
        data = {'session': os.environ.get('HYPRLAND_INSTANCE_SIGNATURE'),
                'managed': self.managed,
                'reservations': self.reservations if reservations is None else reservations,
                'slot_bindings': self.binding_selections(),
                'slot_exclusions': {k: sorted(v) for k, v in self.exclusions.items()}}
        if data != self.last_journal:
            atomic_json(self.journal_path, data)
            self.last_journal = copy.deepcopy(data)

    def dispatch(self, name, value):
        self.hypr.dispatch(name, value)
        self.mutations += 1
        if name == 'tagwindow':
            self.titlebars_stale = True

    def identity(self, c):
        return str(c.get('stableId', '')) + ':' + str(c['pid']) + ':' + c['class']

    def slot_candidates(self, slot, candidates, workspace):
        # An explicit selection beats a stale binding after slots are reordered
        # or replaced (the panel reuses positional slot IDs on save).
        preferred = [c for c in candidates if slot['preferred'] and
                     str(c.get('stableId', '')) == slot['preferred']]
        bound_addresses = self.sibling_bindings(slot['id'])
        bound = [c for c in candidates if c['address'] in bound_addresses and
                 self.managed.get(c['address'], {}).get('identity') == self.identity(c)]
        terminal = slot['class'].lower() in {
            'kitty', 'alacritty', 'foot', 'footclient', 'ghostty',
            'com.mitchellh.ghostty', 'wezterm', 'org.wezfurlong.wezterm',
            'org.gnome.terminal', 'gnome-terminal', 'konsole', 'xterm', 'urxvt'}
        if terminal:
            if preferred:
                return preferred
            if bound:
                return bound
            # A closed terminal must not hand its slot to an unrelated shell.
            title = slot.get('windowTitle', '')
            matching = [c for c in candidates if title and c.get('title') == title]
            return matching if len(matching) == 1 else []
        if not preferred and not bound:
            # Never take over an unrelated window that was already open.
            excluded = self.exclusions.get(slot['id'], ())
            candidates = [c for c in candidates if c['address'] not in excluded]
        return sorted(candidates, key=lambda c: (
            c not in preferred, c not in bound,
            workspace_key(c['workspace']) != workspace, c['address']))

    def sibling_bindings(self, slot_id):
        """Windows bound to this slot or to a slot that stands for the same window."""
        return {self.bindings[s] for s in self.siblings.get(slot_id, (slot_id,)) if s in self.bindings}

    def move_to_workspace(self, target, workspace, monitor):
        """Move a window, keeping a workspace that doesn't exist yet on its monitor.
        Hyprland doesn't necessarily create it there when another one is focused."""
        self.dispatch('movetoworkspacesilent', workspace+','+target)
        if workspace.startswith('special:') or workspace in self.by_workspace:
            return
        if len(self.monitors) > 1 and any(m['name'] == monitor for m in self.monitors):
            self.dispatch('moveworkspacetomonitor', workspace+','+monitor)
            self.by_workspace[workspace] = {'monitor': monitor}

    def workspace_ready(self, name, workspace):
        """Whether a monitor's strip may place windows on this workspace."""
        key, existing = (name, workspace), self.by_workspace.get(workspace)
        if existing is None:
            # A workspace on another monitor disappears once the strip's window
            # leaves it. Creating it here again would undo the user's move, or
            # loop if Hyprland keeps putting it there. Wait until it is opened here.
            return key not in self.elsewhere
        if existing.get('monitor') == name:
            self.elsewhere.discard(key)
            return True
        # Do not pull a workspace back from another display.
        self.elsewhere.add(key)
        return False

    def restore(self, address, c):
        original = self.managed.get(address)
        if not original:
            return
        if c and self.identity(c) == original['identity']:
            target = 'address:' + address
            if c['pinned']:
                self.dispatch('pin', target)
            if STRIP_TAG in c.get('tags', ()):
                self.dispatch('tagwindow', '-'+STRIP_TAG+','+target)
            self.move_to_workspace(target, original['workspace'], original.get('monitor'))
            if original['floating']:
                self.dispatch('setfloating', target)
                self.dispatch('resizewindowpixel', f"exact {original['size'][0]} {original['size'][1]},{target}")
                self.dispatch('movewindowpixel', f"exact {original['at'][0]} {original['at'][1]},{target}")
                if original['pinned']:
                    self.dispatch('pin', target)
            else:
                self.dispatch('settiled', target)
        self.managed.pop(address, None)
        self.journal()

    def refresh(self):
        if self.gaps is None:
            reader = getattr(self.hypr, 'gaps', None)
            self.gaps = reader() if reader else DEFAULT_GAPS
        self.monitors = self.hypr.read('monitors')
        self.clients = self.hypr.read('clients')
        self.workspaces = self.hypr.read('workspaces')
        self.reservations = self.hypr.reservations()

    def profile_minimum_width(self, profile):
        return max((self.minimum_widths.get((address, self.identity(self.by_address[address])), 0)
                    for slot in profile['slots']
                    if (address := self.bindings.get(slot['id'])) in self.by_address), default=0)

    def update_blocks(self):
        blocks = read_blocks()
        moved = {old: blocks[name] for name, old in self.blocks.items() if blocks.get(name, old) != old}
        for original in self.managed.values():
            # Restoring a window must not send it to a workspace left behind.
            workspace = original.get('workspace', '')
            block = (int(workspace) - 1) // BLOCK_SLOTS if workspace.isdigit() else None
            if block in moved:
                original['workspace'] = in_block(workspace, moved[block])
        # An empty read can be a file being rewritten: keep what was known.
        self.blocks = blocks or self.blocks
        self.config = follow_blocks(self.config, blocks)

    def index_snapshot(self):
        self.by_address = {c['address']: c for c in self.clients}
        self.by_class = {}
        for client in self.clients:
            if client['mapped'] and (client['address'] in self.managed or
                    not (client.get('fullscreen') or client.get('grouped'))):
                self.by_class.setdefault(client['class'], []).append(client)
        self.by_workspace = {workspace_key(w): w for w in self.workspaces}

    def update_constraints(self, now):
        def alive(key):
            client = self.by_address.get(key[0])
            return client and self.identity(client) == key[1]
        self.minimum_widths = {key: width for key, width in self.minimum_widths.items() if alive(key)}
        self.minimum_heights = {key: height for key, height in self.minimum_heights.items() if alive(key)}
        self.size_requests = {key: value for key, value in self.size_requests.items() if alive(key)}
        # Infer constraints only from a recent resize, not a window's initial size.
        for (address, identity, requested_width), (_, requested_at) in self.size_requests.items():
            client = self.by_address[address]
            if (not client.get('fullscreen') and .12 <= now - requested_at <= 2
                    and client['size'][0] > requested_width + 1):
                key = (address, identity)
                self.minimum_widths[key] = max(self.minimum_widths.get(key, 0), client['size'][0])

    def plan_profiles(self):
        active = {m['name']: active_profile(self.config, m) for m in self.monitors}
        # A reconnected monitor starts over.
        self.elsewhere = {key for key in self.elsewhere if key[0] in active}
        contexts, desired = {}, {}
        for monitor in self.monitors:
            name = monitor['name']
            profile = active[name]
            current = self.reservations.get(name, (0, 0))
            try:
                width = geometry(monitor, profile, current, minimum_width=self.profile_minimum_width(profile),
                                 gaps=self.gaps)[0] if profile else 0
            except ValueError as exc:
                # Leave this monitor as it is; other monitors keep working.
                self.monitor_errors[name] = str(exc)
                desired[name] = current
                continue
            desired[name] = (width, 0) if profile and profile['side'] == 'left' else (0, width)
            for p in self.config['profiles']:
                if not (self.config['enabled'] and p['enabled'] and p['monitor'] == name):
                    continue
                if not self.workspace_ready(name, p['workspace']):
                    continue
                contexts[id(p)] = (monitor, current)
        profiles = [p for p in self.config['profiles'] if id(p) in contexts]
        profiles.sort(key=lambda p: active.get(p['monitor']) is not p)
        for name in self.unoccupied_monitors(profiles, active):
            desired[name] = (0, 0)
        return active, contexts, profiles, desired

    def unoccupied_monitors(self, profiles, active):
        """Monitors whose active profile has no window to show, so its strip
        would only hold empty space. Tries the assignment in the order reconcile
        uses, without keeping its bookkeeping: windows are assigned for real
        only after the reservation is in place."""
        bindings, exclusions = dict(self.bindings), dict(self.exclusions)
        used, claimed = self.held_windows(), set()
        try:
            return [p['monitor'] for p in profiles if active[p['monitor']] is p
                    and not self.match_slots(p, used, claimed)]
        finally:
            self.bindings, self.exclusions = bindings, exclusions

    def ensure_reservations(self, desired, now):
        pending = self.pending_reservation
        if self.reservations_published and desired == self.reservations and (pending is None or pending['desired'] == desired):
            self.pending_reservation = None
            return True
        if pending is None or pending['desired'] != desired:
            before = dict(self.reservations)
            self.journal(reservations=desired)  # Recovery record precedes mutation.
            try:
                self.hypr.reserve(desired)
                self.reservations_published = True
            except Exception:
                self.journal()
                self.settle_at = now + 2
                raise
            self.pending_reservation = {'desired': desired, 'before': before, 'deadline': now + 2}
            self.mutations += 1
            # One immediate observation also handles already-acknowledged surfaces.
            self.reservations = self.hypr.reservations()
            if self.reservations == desired:
                self.pending_reservation = None
                return True
        elif now >= pending['deadline']:
            self.pending_reservation = None
            self.hypr.reserve(pending['before'])
            self.settle_at = now + 2
            raise RuntimeError('Edge Strip reservation surface did not become ready; retrying automatically')
        self.settle_at = now + .05
        return False

    def note_closed_windows(self):
        """Unbind closed windows and remember which windows of their app were open.
        Runs before the strip's space is released: a window that opens while that
        is pending is a reopened app, not one that was already there."""
        for p in self.config['profiles']:
            for slot in p['slots']:
                if all(bound in self.by_address for bound in self.sibling_bindings(slot['id'])):
                    continue
                existing = {c['address'] for c in self.clients if c['class'] == slot['class']}
                for sibling in self.siblings.get(slot['id'], (slot['id'],)):
                    self.exclusions[sibling] = set(existing)
                    if self.bindings.get(sibling) not in self.by_address:
                        self.bindings.pop(sibling, None)

    def match_slots(self, profile, used, claimed):
        matched = []
        for slot in profile['slots']:
            siblings = self.siblings.get(slot['id'], (slot['id'],))
            # A window shared by several profiles goes to the first one (the
            # active profile). The others must not take a different window of
            # the same app in its place.
            if siblings[0] in claimed:
                self.bindings.pop(slot['id'], None)
                continue
            candidates = [c for c in self.by_class.get(slot['class'], []) if c['address'] not in used]
            candidates = self.slot_candidates(slot, candidates, profile['workspace'])
            if not candidates:
                continue
            client = candidates[0]
            address = client['address']
            known = self.managed.get(address, {}).get('identity') == self.identity(client)
            if not known and (client.get('fullscreen') or client.get('grouped')):
                continue
            self.bindings[slot['id']] = address
            for sibling in siblings:
                self.exclusions.pop(sibling, None)
            claimed.add(siblings[0])
            used.add(address)
            matched.append((slot, client))
        return matched

    def plan_geometry(self, profile, matched, monitor, current, now):
        occupied = dict(profile, slots=[slot for slot, _ in matched])
        minimum_width = self.profile_minimum_width(profile)
        target_width = geometry(monitor, occupied, current, minimum_width=minimum_width, gaps=self.gaps)[0] - 2*self.gaps[0]
        keys = [(c['address'], self.identity(c), target_width) for _, c in matched]
        for key, (_, client) in zip(keys, matched):
            request = self.size_requests.get(key)
            if request and .12 <= now - request[1] <= 2 and not client.get('fullscreen'):
                if client['size'][1] > request[0] + 1:
                    self.minimum_heights[key] = client['size'][1]
        floors = [self.minimum_heights.get(key, 0) for key in keys]
        return geometry(monitor, occupied, current, floors, minimum_width, self.gaps)[1]

    def apply_window(self, profile, client, box, monitor, visible):
        address = client['address']
        identity = self.identity(client)
        if self.managed.get(address, {}).get('identity') != identity:
            self.managed[address] = {'identity': identity, 'at': client['at'], 'size': client['size'],
                                     'floating': client['floating'], 'pinned': client['pinned'],
                                     'workspace': workspace_key(client['workspace']),
                                     'monitor': next((m['name'] for m in self.monitors
                                                      if m.get('id') == client.get('monitor')), None)}
            self.journal()
        target_ws = profile['workspace']
        if target_ws == '*':
            target_ws = workspace_key(monitor['activeWorkspace']) if visible else 'special:edge-strip'
        pin = visible and profile['workspace'] == '*'
        target = 'address:' + address
        moving = workspace_key(client['workspace']) != target_ws
        if client['pinned'] and (not pin or moving):
            self.dispatch('pin', target)
            client['pinned'] = False
        if moving:
            self.move_to_workspace(target, target_ws, monitor['name'])
        if not client['floating']:
            self.dispatch('setfloating', target)
        if STRIP_TAG not in client.get('tags', ()):
            # bridge.lua keeps Omarchy's floating-window titlebar off tagged windows.
            self.dispatch('tagwindow', '+'+STRIP_TAG+','+target)
            client.setdefault('tags', []).append(STRIP_TAG)
        if pin and not client['pinned']:
            self.dispatch('pin', target)
        if client.get('fullscreen'):
            return  # Don't fight user-requested fullscreen.
        x, y, width, height = box
        if client['size'] != [width, height]:
            key = (address, identity, width)
            previous = self.size_requests.get(key)
            if previous is None or previous[0] != height:
                # A newer size replaces older requests: a window that grew to the
                # new width is not refusing the old, narrower one.
                self.size_requests = {k: v for k, v in self.size_requests.items() if k[0] != address}
                self.size_requests[key] = (height, time.monotonic())
                self.settle_at = time.monotonic() + .2
            self.dispatch('resizewindowpixel', f'exact {width} {height},{target}')
        if client['at'] != [x, y]:
            self.dispatch('movewindowpixel', f'exact {x} {y},{target}')

    def held_windows(self):
        """Windows of monitors in error stay where they are until it clears."""
        held = set()
        for p in self.config['profiles']:
            if p['monitor'] in self.monitor_errors:
                for s in p['slots']:
                    address = self.bindings.get(s['id'])
                    if address in self.managed and address in self.by_address:
                        held.add(address)
        return held

    def release_unused(self, used):
        self.size_requests = {key: value for key, value in self.size_requests.items() if key[0] in used}
        self.minimum_heights = {key: value for key, value in self.minimum_heights.items() if key[0] in used}
        for address in list(self.managed):
            if address not in used:
                self.restore(address, self.by_address.get(address))
        self.bindings = {key: address for key, address in self.bindings.items() if address in used}

    def reconcile(self):
        self.waiting = False
        before = self.mutations
        try:
            self.refresh()
            self.update_blocks()
            self.index_snapshot()
            # The configuration may also change without set_config (rollback).
            self.siblings = slot_siblings(self.config)
            self.monitor_errors = {}
            now = time.monotonic()
            if self.settle_at is not None and now >= self.settle_at:
                self.settle_at = None
            self.update_constraints(now)
            self.note_closed_windows()
            active, contexts, profiles, desired = self.plan_profiles()
            if not self.ensure_reservations(desired, now):
                self.waiting = True
            else:
                used = self.held_windows()
                claimed = set()
                for profile in profiles:
                    matched = self.match_slots(profile, used, claimed)
                    monitor, current = contexts[id(profile)]
                    try:
                        boxes = self.plan_geometry(profile, matched, monitor, current, now)
                    except ValueError as exc:
                        self.monitor_errors[monitor['name']] = str(exc)
                        continue
                    for (_, client), box in zip(matched, boxes):
                        self.apply_window(profile, client, box, monitor, active[profile['monitor']] is profile)
                self.release_unused(used)
                if not self.titlebars_checked:
                    # Windows tagged by a previous service run may still show a
                    # titlebar that hyprbars never re-checked.
                    self.titlebars_checked = True
                    if any(STRIP_TAG in c.get('tags', ()) for c in self.clients):
                        self.titlebars_stale = True
                if self.titlebars_stale:
                    self.titlebars_stale = False
                    self.dispatch('titlebarrule', '')
                self.journal()
                self.error = ''
                if self.mutations != before:
                    self.refresh()
        except Exception as exc:
            self.error = str(exc)
            if self.settle_at is None:
                # No event may follow a failed read or window action.
                self.settle_at = time.monotonic() + 2
        if not self.waiting:
            self.finish_save()
        self.publish()

    def finish_save(self):
        transaction = self.pending_save
        if transaction is None:
            return
        if self.error and 'failure' not in transaction:
            transaction['failure'] = self.error
            self.config = transaction['config']
            self.bindings = transaction['bindings']
            atomic_json(CONFIG, self.config)
            self.reconcile()
            return
        if 'failure' in transaction:
            recovery = ('; recovery failed: ' + self.error) if self.error else ' (previous settings restored)'
            self.save_result = {'ok': False, 'error': transaction['failure'] + recovery}
        else:
            self.config_error = ''
            self.save_result = {'ok': True}
        self.pending_save = None

    def minimum_percents(self):
        """Smallest strip width, in whole percent of the monitor, that each slot's
        window accepts, for slots whose app refused a narrower strip."""
        monitors = {m['name']: m for m in self.monitors}
        clients = {c['address']: c for c in self.clients}
        outer = (self.gaps or DEFAULT_GAPS)[0]
        result = {}
        for p in self.config['profiles']:
            monitor = monitors.get(p['monitor'])
            if not monitor:
                continue
            for slot in p['slots']:
                client = clients.get(self.bindings.get(slot['id']))
                pixels = client and self.minimum_widths.get((client['address'], self.identity(client)))
                if pixels:
                    result[slot['id']] = math.ceil((pixels + 2*outer) * 100 / logical_size(monitor)[0])
        return result

    def publish(self):
        bars = {}
        for m in self.monitors:
            left, right = self.reservations.get(m['name'], (0, 0))
            bars[m['name']] = {'left': left, 'right': right}
        state = {'config': self.config, 'monitors': self.monitors, 'clients': self.clients,
                 'workspaces': self.workspaces, 'bars': bars, 'error': self.config_error or self.error or self.monitor_message() or self.notice,
                 'bindings': self.bindings, 'minimums': self.minimum_percents()}
        if state != self.last_state:
            atomic_json(RUNTIME/'state.json', state)
            self.last_state = copy.deepcopy(state)
        return state

    def monitor_message(self):
        return '; '.join(f'{name}: {error}' for name, error in sorted(self.monitor_errors.items()))

    def wants_title_events(self):
        """Title changes matter only while an assigned app has no window."""
        return self.config['enabled'] and any(
            not self.sibling_bindings(s['id']) for p in self.config['profiles'] if p['enabled'] for s in p['slots'])

    def cleanup(self):
        if self.pending_save is not None:
            self.config = self.pending_save['config']
            atomic_json(CONFIG, self.config)
        self.pending_save = None
        self.config['enabled'] = False
        self.reconcile()
        # Shutdown has no event loop left; allow bounded reservation release.
        deadline = time.monotonic() + 2.5
        while self.waiting and time.monotonic() < deadline:
            time.sleep(.05)
            self.reconcile()

    def request(self, req):
        action = req.get('action')
        if action == 'status':
            self.refresh()
            return self.publish()
        if action == 'save':
            return self.save(req['config'])
        if action == 'toggle_active':
            self.refresh()
            return self.save(self.toggle_active())
        if action == 'reapply':
            self.reconcile()
            return {'ok': not self.error, 'error': self.error, 'pending': self.waiting}
        raise ValueError('Unknown action')

    def toggle_active(self):
        """A configuration with the focused window added to, or removed from, its strip."""
        if not self.config['enabled']:
            raise ValueError('Edge Strip is turned off')
        if self.pending_save is not None:
            raise ValueError('Another configuration is still being applied')
        window = self.hypr.read('activewindow')
        if not isinstance(window, dict) or not window.get('address'):
            raise ValueError('No focused window')
        config = copy.deepcopy(self.config)
        def siblings(profile):
            return [p for p in config['profiles'] if p is profile or
                    (profile.get('group') and p.get('group') == profile['group'])]
        for profile in config['profiles']:
            for index, slot in enumerate(profile['slots']):
                if self.bindings.get(slot['id']) == window['address']:
                    for p in siblings(profile):
                        p['slots'].pop(index)
                    return config
        if window.get('fullscreen') or window.get('grouped'):
            raise ValueError('Fullscreen and grouped windows cannot join the strip')
        monitor = next((m for m in self.monitors if m.get('focused')), None)
        if monitor is None:
            raise ValueError('No focused monitor')
        workspace = workspace_key(monitor['activeWorkspace'])
        own = [p for p in config['profiles'] if p['monitor'] == monitor['name']]
        profile = (next((p for p in own if p['workspace'] == workspace), None) or
                   next((p for p in own if p['workspace'] == '*'), None))
        if profile is None:
            if workspace.startswith('special:'):
                raise ValueError('Switch to a regular workspace first')
            profile = {'monitor': monitor['name'], 'workspace': workspace, 'enabled': True,
                       'width': 20, 'side': 'right', 'slots': [],
                       'group': 'group_' + str(time.time_ns())}
            config['profiles'].append(profile)
        if not profile['enabled']:
            raise ValueError('The strip is off on this workspace')
        if len(profile['slots']) >= 6:
            raise ValueError('A strip supports up to six app slots')
        title = window.get('title') or ''
        for n, p in enumerate(siblings(profile)):
            p['slots'].append({'id': f'slot_{time.time_ns()}_{n}', 'class': window['class'],
                               'label': title or window['class'], 'weight': 1,
                               'preferred': str(window.get('stableId', '')), 'windowTitle': title})
        return config

    def save(self, config):
        if self.pending_save is not None:
            return {'ok': False, 'error': 'Another configuration is still being applied'}
        config = validate(config)
        self.refresh()
        # Reject impossible geometry before writing or moving anything. A saved
        # profile that no longer fits its monitor must not block other changes.
        for p in config['profiles']:
            m = next((m for m in self.monitors if m['name'] == p['monitor']), None)
            if config['enabled'] and p['enabled'] and m and p not in self.config['profiles']:
                geometry(m, p, self.reservations.get(m['name'], (0, 0)), gaps=self.gaps)
        previous = copy.deepcopy(self.config)
        previous_bindings = dict(self.bindings)
        if CONFIG.exists():
            atomic_json(CONFIG.with_suffix('.json.previous'), self.config)
        atomic_json(CONFIG, config)
        self.pending_save = {'config': previous, 'bindings': previous_bindings}
        self.save_result = None
        self.set_config(config)
        self.reconcile()
        # None defers the RPC reply until surface acknowledgement or rollback.
        return self.save_result

EVENTS = {'workspace', 'workspacev2', 'focusedmon', 'openwindow', 'closewindow',
          'movewindow', 'movewindowv2', 'monitoradded', 'monitoraddedv2', 'monitorremoved',
          'monitorremovedv2', 'moveworkspace', 'moveworkspacev2', 'renameworkspace',
          'createworkspace', 'createworkspacev2', 'destroyworkspace', 'destroyworkspacev2',
          'togglegroup', 'moveintogroup', 'moveoutofgroup',
          'configreloaded', 'changefloatingmode', 'pin', 'fullscreen'}
TITLE_EVENTS = {'windowtitle', 'windowtitlev2'}

def relevant_events(lines, titles=False):
    """Whether compositor event lines can change what the strip should show."""
    wanted = EVENTS | TITLE_EVENTS if titles else EVENTS
    return b'custom>>edge-strip-layout' in lines or any(
        line.decode(errors='replace').split('>>', 1)[0] in wanted for line in lines)

def modified(path):
    try:
        return path.stat().st_mtime_ns
    except OSError:
        return None

def reply(conn, response):
    with conn:
        try:
            conn.sendall(json.dumps(response).encode()+b'\n')
        except (BrokenPipeError, ConnectionResetError, socket.timeout):
            pass  # A panel reload must not take down the controller.


def daemon():
    RUNTIME.mkdir(mode=0o700, parents=True, exist_ok=True)
    lock = open(RUNTIME/'lock', 'w')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return
    path = RUNTIME/'control.sock'
    path.unlink(missing_ok=True)
    server = socket.socket(socket.AF_UNIX)
    server.bind(str(path))
    os.chmod(path, 0o600)
    server.listen(4)
    stop = False
    def stopping(*_):
        nonlocal stop
        stop = True
    signal.signal(signal.SIGTERM, stopping)
    signal.signal(signal.SIGINT, stopping)
    controller = Controller()
    # The standard `omarchy plugin add --enable` path runs only this service, so
    # set up the Hyprland bridge here instead of requiring a separate install step.
    try:
        import install
        bridge_problem = install.ensure_bridge()
    except Exception as exc:
        bridge_problem = f'Could not set up the Edge Strip Hyprland bridge: {exc}'
    if bridge_problem:
        print(bridge_problem, file=sys.stderr)
        controller.notice = controller.notice or bridge_problem
    events = None
    pending = time.monotonic()
    deferred = None
    event_buffer = b''
    last_signature = None
    last_blocks = modified(BLOCKS)
    last_poll = 0
    try:
        try:
            controller.load()
        except Exception as exc:
            controller.config_error = str(exc)
        while not stop:
            now = time.monotonic()
            if events is None:
                try:
                    events = socket.socket(socket.AF_UNIX)
                    events.connect(str(Path(os.environ['XDG_RUNTIME_DIR'])/'hypr'/os.environ['HYPRLAND_INSTANCE_SIGNATURE']/'.socket2.sock'))
                    events.setblocking(False)
                    pending = now
                except OSError:
                    if events:
                        events.close()
                    events = None
            if now-last_poll > 1 and controller.pending_save is None:
                last_poll = now
                # Omarchy may write new blocks after the monitor events.
                blocks = modified(BLOCKS)
                if blocks != last_blocks:
                    last_blocks = blocks
                    pending = now
                signature = modified(CONFIG)
                if signature != last_signature:
                    last_signature = signature
                    try:
                        had_error = bool(controller.config_error)
                        if controller.load():
                            pending = now
                        elif had_error:
                            controller.publish()
                    except Exception as exc:
                        controller.config_error = str(exc)
                        controller.publish()
            if pending is not None and now >= pending:
                controller.reconcile()
                pending = controller.settle_at
            if pending is None and controller.settle_at is not None:
                pending = controller.settle_at
            if deferred is not None and controller.save_result is not None:
                reply(deferred, controller.save_result)
                deferred = None
            timeout = min(.15, max(0, pending - time.monotonic())) if pending is not None else .15
            readers, _, _ = select.select([server] + ([events] if events else []), [], [], timeout)
            if events in readers:
                chunk = events.recv(65536)
                if not chunk:
                    events.close()
                    events = None
                    event_buffer = b''
                else:
                    event_buffer += chunk
                    lines = event_buffer.split(b'\n')
                    event_buffer = lines.pop()
                    if any(line.startswith(b'configreloaded') for line in lines):
                        controller.gaps = None  # Gap settings may have changed.
                    if relevant_events(lines, controller.wants_title_events()):
                        event_at = time.monotonic() + .06
                        pending = min(pending, event_at) if pending is not None else event_at
            if server in readers:
                conn, _ = server.accept()
                conn.settimeout(2)
                try:
                    buf = b''
                    while b'\n' not in buf:
                        part = conn.recv(65536)
                        if not part:
                            break
                        buf += part
                        if len(buf) > 1000000:
                            raise ValueError('Request too large')
                    response = controller.request(json.loads(buf.split(b'\n')[0]))
                except Exception as exc:
                    response = {'ok': False, 'error': str(exc)}
                if response is None:
                    deferred = conn
                else:
                    reply(conn, response)
                if controller.settle_at is not None:
                    pending = min(pending, controller.settle_at) if pending is not None else controller.settle_at
    finally:
        if deferred is not None:
            reply(deferred, {'ok': False, 'error': 'Service stopped before apply completed'})
        controller.cleanup()
        server.close()
        path.unlink(missing_ok=True)
        if events:
            events.close()

def request(req):
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(15)
        sock.connect(str(RUNTIME/'control.sock'))
        sock.sendall(json.dumps(req).encode()+b'\n')
        data = b''
        while not data.endswith(b'\n'):
            chunk = sock.recv(65536)
            if not chunk:
                break
            data += chunk
        return json.loads(data)

PLUGIN_ID = 'io.github.dfrost90.edge-strip'

def plugin_enabled(shell):
    """Whether Omarchy's shell.json enables this plugin. bridge.lua uses the same rule.

    Enabled means the ID is an entry (a string, or an object's "id") of the
    top-level "plugins" list or of a section list under "bar.layout". Other
    mentions of the ID, such as plugin settings, don't count. A file that isn't
    a JSON object can't be judged, so it counts as enabled.
    """
    if not isinstance(shell, dict):
        return True
    def listed(entries):
        return isinstance(entries, list) and any(
            entry == PLUGIN_ID or (isinstance(entry, dict) and entry.get('id') == PLUGIN_ID)
            for entry in entries)
    if listed(shell.get('plugins')):
        return True
    bar = shell.get('bar')
    layout = bar.get('layout') if isinstance(bar, dict) else None
    return isinstance(layout, dict) and any(listed(section) for section in layout.values())

def release_if_disabled():
    def enabled():
        try:
            shell = json.loads((CONFIG.parent/'shell.json').read_text())
        except (OSError, ValueError):
            return True  # Don't tear down a live strip during a partial write.
        return plugin_enabled(shell)

    if enabled():
        return
    RUNTIME.mkdir(mode=0o700, parents=True, exist_ok=True)
    with open(RUNTIME/'lock', 'w') as lock:
        # Wait briefly for Quickshell to finish terminating its owned worker.
        for _ in range(40):
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                time.sleep(.05)
        else:
            return
        if not enabled():
            controller = Controller()
            controller.cleanup()
            # Drop bridge.lua's hooks from the running session as well.
            try:
                import install
                install.unload_bridge()
            except Exception as exc:
                print(f'Could not unload the Edge Strip Hyprland bridge: {exc}', file=sys.stderr)

if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == 'daemon':
        daemon()
    elif len(sys.argv) > 1 and sys.argv[1] == 'release-if-disabled':
        release_if_disabled()
    else:
        try:
            if len(sys.argv) > 1 and sys.argv[1] == 'toggle-active':
                req = {'action': 'toggle_active'}
            elif len(sys.argv) > 1 and sys.argv[1] == 'request-stdin':
                payload = sys.stdin.buffer.readline(1000001)
                if len(payload) > 1000000:
                    raise ValueError('Request too large')
                try:
                    req = json.loads(payload)
                except (ValueError, UnicodeError):
                    raise ValueError('Invalid request JSON') from None
            else:
                req = json.loads(sys.argv[2]) if len(sys.argv) > 2 else {'action': 'status'}
            print(json.dumps(request(req)))
        except Exception as exc:
            print(json.dumps({'ok': False, 'error': str(exc)}))
            sys.exit(1)
