"""Strip windows on workspaces that don't exist yet, with several monitors."""
import copy
import unittest

import test_controller as fixtures
from test_controller import FakeHypr, client
from test_model import e, monitor, profile


class LiveHypr(FakeHypr):
    """Applies window and workspace moves like Hyprland 0.57: a missing workspace is
    created on the focused monitor, and an empty one that isn't shown disappears."""
    can_move_workspaces = True

    def __init__(self):
        super().__init__()
        self.monitors = [monitor(id=0, focused=True, reserved=[0, 30, 0, 0]),
                         monitor(id=1, name='DP-2', x=3440, reserved=[0, 30, 0, 0],
                                 activeWorkspace={'id': 11, 'name': '11'})]
        self.places = {'1': 'DP-1', '11': 'DP-2'}

    def read(self, what):
        if what == 'workspaces':
            return [{'id': int(ws), 'name': ws, 'monitor': name} for ws, name in self.places.items()]
        return super().read(what)

    def add(self, cls, number, ws):
        self.clients.append(dict(client(cls, number), floating=False,
                                 workspace={'id': int(ws), 'name': ws}, monitor=self.monitor_id(ws)))

    def monitor_id(self, ws):
        return next(m['id'] for m in self.monitors if m['name'] == self.places[ws])

    def dispatch(self, name, value):
        super().dispatch(name, value)
        if name == 'moveworkspacetomonitor':
            ws, target = value.split(',')
            if self.can_move_workspaces:
                self.places[ws] = target
        window = next((c for c in self.clients if value.endswith('address:' + c['address'])), None)
        if name == 'movetoworkspacesilent':
            ws = value.split(',')[0]
            self.places.setdefault(ws, next(m['name'] for m in self.monitors if m.get('focused')))
            window['workspace'] = {'id': int(ws), 'name': ws}
        elif name in ('setfloating', 'settiled'):
            window['floating'] = name == 'setfloating'
        elif name == 'tagwindow':
            window['tags'] = ['oma-edge'] if value.startswith('+') else []
        elif name in ('resizewindowpixel', 'movewindowpixel'):
            _, x, y = value.split(',')[0].split()
            window['size' if name.startswith('resize') else 'at'] = [int(x), int(y)]
        shown = {str(m['activeWorkspace']['id']) for m in self.monitors}
        occupied = {c['workspace']['name'] for c in self.clients}
        self.places = {ws: m for ws, m in self.places.items() if ws in shown | occupied}
        for c in self.clients:
            c['monitor'] = self.monitor_id(c['workspace']['name'])


def slot(cls):
    return {'id': cls, 'class': cls, 'weight': 1}


class MissingWorkspaceTests(unittest.TestCase):
    def setUp(self):
        fixtures.ControllerTests.setUp(self)
        self.hypr = LiveHypr()
        self.controller = e.Controller(self.hypr)

    def apply(self, *profiles):
        self.controller.set_config(e.validate({'version': 1, 'enabled': True, 'profiles': list(profiles)}))
        self.passes()

    def passes(self, count=5):
        for _ in range(count):
            self.controller.reconcile()
            self.assertEqual(self.controller.error, '')

    def moves(self):
        return [value for name, value in self.hypr.actions if name == 'movetoworkspacesilent']

    def test_missing_workspace_is_created_on_the_strips_monitor(self):
        self.hypr.add('chat', 1, '1')
        self.hypr.add('mail', 2, '11')
        self.apply(profile(monitor='DP-2', workspace='13', slots=[slot('chat'), slot('mail')]))
        self.assertEqual(self.moves(), ['13,address:0x1', '13,address:0x2'])
        self.assertEqual(self.hypr.places['13'], 'DP-2')
        self.assertEqual([n for n, _ in self.hypr.actions].count('moveworkspacetomonitor'), 1)
        self.assertEqual(self.controller.elsewhere, set())
        for c in self.hypr.clients:
            self.assertGreaterEqual(c['at'][0], 3440)

    def test_released_window_gets_its_workspace_back_on_its_monitor(self):
        self.hypr.places['12'] = 'DP-2'
        self.hypr.add('chat', 1, '12')
        self.apply(profile(monitor='DP-2', workspace='13', slots=[slot('chat')]))
        self.assertNotIn('12', self.hypr.places)
        self.apply()
        self.assertEqual(self.hypr.clients[0]['workspace']['name'], '12')
        self.assertEqual(self.hypr.places['12'], 'DP-2')

    def test_workspace_that_stays_on_another_monitor_is_not_retried(self):
        self.hypr.can_move_workspaces = False
        self.hypr.add('chat', 1, '1')
        self.apply(profile(monitor='DP-2', workspace='13', slots=[slot('chat')]))
        self.assertEqual(self.moves(), ['13,address:0x1', '1,address:0x1'])
        # Once it is opened on the right monitor, the strip uses it.
        self.hypr.monitors[1]['activeWorkspace'] = {'id': 13, 'name': '13'}
        self.hypr.places['13'] = 'DP-2'
        self.passes()
        self.assertEqual(self.moves()[2:], ['13,address:0x1'])

    def test_workspace_the_user_moved_to_another_monitor_is_left_there(self):
        self.hypr.places['13'] = 'DP-1'
        self.hypr.add('editor', 5, '13')
        self.hypr.add('chat', 1, '1')
        self.apply(profile(monitor='DP-2', workspace='13', slots=[slot('chat')]))
        self.assertEqual(self.hypr.actions, [])

    def test_strip_workspace_moved_away_by_the_user_is_not_taken_back(self):
        for editor in (False, True):
            with self.subTest(editor=editor):
                self.setUp()
                self.hypr.add('chat', 1, '1')
                self.apply(profile(monitor='DP-2', workspace='13', slots=[slot('chat')]))
                if editor:
                    self.hypr.add('editor', 5, '13')
                self.hypr.places['13'] = 'DP-1'
                self.hypr.actions.clear()
                self.passes()
                self.assertEqual(self.moves(), ['1,address:0x1'])
                if editor:
                    self.assertEqual(self.hypr.places['13'], 'DP-1')
                    self.hypr.clients.pop()
                    del self.hypr.places['13']
                    self.passes()
                    self.assertEqual(self.moves(), ['1,address:0x1'])
                # Opening it on the strip's monitor brings the strip back.
                self.hypr.monitors[1]['activeWorkspace'] = {'id': 13, 'name': '13'}
                self.hypr.places['13'] = 'DP-2'
                self.passes()
                self.assertEqual(self.moves(), ['1,address:0x1', '13,address:0x1'])

    def test_reconnected_monitor_gets_its_strip_again(self):
        self.controller.elsewhere = {('DP-2', '13')}
        self.hypr.add('chat', 1, '1')
        self.controller.config = e.validate({'version': 1, 'enabled': True, 'profiles': [
            profile(monitor='DP-2', workspace='13', slots=[slot('chat')])]})
        self.passes()
        self.assertEqual(self.moves(), [])
        other = self.hypr.monitors.pop()
        del self.hypr.places['11']
        self.passes()
        self.hypr.monitors.append(other)
        self.hypr.places['11'] = 'DP-2'
        self.passes()
        self.assertEqual(self.moves(), ['13,address:0x1'])

    def test_one_monitor_needs_no_workspace_move(self):
        self.hypr.monitors.pop()
        del self.hypr.places['11']
        self.hypr.add('chat', 1, '1')
        self.apply(profile(workspace='3', slots=[slot('chat')]))
        self.assertEqual(self.moves(), ['3,address:0x1'])
        self.assertNotIn('moveworkspacetomonitor', [n for n, _ in self.hypr.actions])


class ControllerGapTests(unittest.TestCase):
    setUp = fixtures.ControllerTests.setUp

    def test_failed_read_is_retried_without_an_event(self):
        read = self.hypr.read
        self.hypr.read = lambda what: 1/0
        self.controller.reconcile()
        self.assertTrue(self.controller.error)
        self.assertIsNotNone(self.controller.settle_at)
        self.hypr.read = read
        self.controller.reconcile()
        self.assertEqual(self.controller.error, '')

    def test_profile_that_no_longer_fits_does_not_block_other_changes(self):
        self.hypr.monitors.append(monitor(name='DP-2', x=3440, reserved=[0, 30, 0, 0]))
        broken = profile(slots=[slot('chat')])
        config = e.validate({'version': 1, 'enabled': True, 'profiles': [broken]})
        self.controller.set_config(config)
        self.hypr.monitors[0]['height'] = 150
        changed = copy.deepcopy(config)
        changed['profiles'].append(profile(monitor='DP-2', slots=[slot('mail')]))
        self.assertEqual(self.controller.save(changed), {'ok': True})
        self.assertIn('DP-1', self.controller.monitor_message())
        changed['profiles'][0]['width'] = 25
        with self.assertRaises(ValueError):
            self.controller.save(changed)

    def test_group_and_workspace_events_are_noticed(self):
        for event in (b'moveoutofgroup>>1', b'togglegroup>>0,1', b'destroyworkspacev2>>3,3'):
            self.assertTrue(e.relevant_events([event]), event)
        self.assertFalse(e.relevant_events([b'activewindow>>a,b']))

    def test_empty_block_file_does_not_forget_blocks(self):
        self.controller.blocks = {'DP-1': 2}
        self.controller.update_blocks()
        self.assertEqual(self.controller.blocks, {'DP-1': 2})


class DispatchTests(unittest.TestCase):
    def test_workspace_move_names_workspace_and_monitor(self):
        hypr, sent = e.Hypr(), []
        hypr.run = lambda *args: sent.append(args)
        hypr.dispatch('moveworkspacetomonitor', '13,DP-2')
        self.assertEqual(sent, [('eval', 'hl.dispatch(hl.dsp.workspace.move({workspace='
                                 + e.lua_string('13') + ', monitor=' + e.lua_string('DP-2') + '}))')])


if __name__ == '__main__':
    unittest.main()
