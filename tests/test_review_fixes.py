"""Slot reclaiming, shared windows, per-monitor error isolation and compositor event filtering."""
import unittest

import test_controller
from test_controller import client
from test_model import e, monitor, profile


def window(number, cls='firefox', title='', workspace=1):
    c = client(cls, number)
    c.update(floating=False, title=title, workspace={'id': workspace, 'name': str(workspace)})
    return c


class ReclaimTests(unittest.TestCase):
    setUp = test_controller.ControllerTests.setUp

    def configure(self):
        slot = {'id': 'a', 'class': 'firefox', 'preferred': '1', 'windowTitle': 'Music', 'weight': 1}
        self.controller.set_config(e.validate({'version': 1, 'enabled': True,
                                               'profiles': [profile(slots=[slot])]}))
        self.hypr.clients = [window(1, title='Music'), window(2, title='Work', workspace=2)]
        self.controller.reconcile()
        self.assertEqual(self.controller.bindings, {'a': '0x1'})

    def touched(self, address):
        return [a for a in self.hypr.actions if a[1].endswith('address:' + address)]

    def test_closing_assigned_window_does_not_take_over_existing_window(self):
        self.configure()
        self.hypr.clients.pop(0)
        self.hypr.actions.clear()
        self.controller.reconcile()
        self.assertEqual(self.touched('0x2'), [])
        self.assertEqual(self.controller.bindings, {})
        # Still excluded on later passes and after a controller restart.
        self.controller.reconcile()
        self.assertEqual(self.touched('0x2'), [])
        restarted = e.Controller(self.hypr)
        restarted.set_config(self.controller.config)
        restarted.reconcile()
        self.assertEqual(self.touched('0x2'), [])

    def test_window_opened_after_close_is_reclaimed(self):
        self.configure()
        self.hypr.clients.pop(0)
        self.controller.reconcile()
        self.hypr.clients.append(window(3, title='Music'))
        self.controller.reconcile()
        self.assertEqual(self.controller.bindings, {'a': '0x3'})
        self.assertEqual(self.controller.exclusions, {})

    def test_removed_slot_drops_its_exclusion(self):
        self.configure()
        self.hypr.clients.pop(0)
        self.controller.reconcile()
        self.assertIn('a', self.controller.exclusions)
        self.controller.set_config(e.validate({'version': 1, 'enabled': True,
                                               'profiles': [profile(slots=[])]}))
        self.assertEqual(self.controller.exclusions, {})


class SharedWindowTests(unittest.TestCase):
    """A window shared by several profiles must not be replaced by another
    window of the same app in the profiles that are not active."""
    setUp = test_controller.ControllerTests.setUp

    @staticmethod
    def slot(ident, cls='firefox', preferred='1', title='Music'):
        return {'id': ident, 'class': cls, 'preferred': preferred, 'windowTitle': title, 'weight': 1}

    def touched(self, address):
        return [a for a in self.hypr.actions if a[1].endswith('address:' + address)]

    def moves(self):
        return [a for a in self.hypr.actions if a[0] == 'movetoworkspacesilent']

    def switch(self, workspace):
        self.hypr.monitors[0]['activeWorkspace'] = {'id': workspace, 'name': str(workspace)}
        self.hypr.actions.clear()
        self.controller.reconcile()

    def shared_profile(self, cls='firefox', title='Music'):
        self.controller.set_config(e.validate({'version': 1, 'enabled': True, 'profiles': [
            profile(workspace='1', group='g', slots=[self.slot('a1', cls, title=title)]),
            profile(workspace='2', group='g', slots=[self.slot('a2', cls, title=title)])]}))

    def test_other_workspaces_of_a_shared_profile_leave_other_windows_alone(self):
        self.shared_profile()
        self.hypr.clients = [window(1, title='Music'), window(2, title='Work', workspace=5)]
        self.controller.reconcile()
        self.assertEqual(self.controller.bindings, {'a1': '0x1'})
        self.assertEqual(self.touched('0x2'), [])
        # Switching workspaces moves the one window instead of swapping two.
        self.switch(2)
        self.assertEqual(self.controller.bindings, {'a2': '0x1'})
        self.assertEqual(self.moves(), [('movetoworkspacesilent', '2,address:0x1')])
        self.assertEqual(self.touched('0x2'), [])

    def test_all_workspaces_profile_does_not_park_another_window(self):
        # Customize copies the All workspaces profile, with the same picked window.
        self.controller.set_config(e.validate({'version': 1, 'enabled': True, 'profiles': [
            profile(workspace='*', slots=[self.slot('all')]),
            profile(workspace='1', slots=[self.slot('own')])]}))
        self.hypr.clients = [window(1, title='Music'), window(2, title='Work', workspace=5)]
        self.controller.reconcile()
        self.assertEqual(self.controller.bindings, {'own': '0x1'})
        self.assertEqual(self.touched('0x2'), [])
        self.switch(3)
        self.assertEqual(self.controller.bindings, {'all': '0x1'})
        self.assertEqual(self.touched('0x2'), [])

    def test_reopened_window_follows_to_the_other_workspaces(self):
        self.shared_profile()
        self.hypr.clients = [window(1, title='Music'), window(2, title='Work', workspace=5)]
        self.controller.reconcile()
        self.hypr.clients.pop(0)
        self.controller.reconcile()
        self.assertEqual(self.controller.exclusions, {'a1': {'0x2'}, 'a2': {'0x2'}})
        self.hypr.clients.append(window(3, title='Music'))
        self.controller.reconcile()
        self.assertEqual(self.controller.bindings, {'a1': '0x3'})
        self.assertEqual(self.controller.exclusions, {})
        self.switch(2)
        self.assertEqual(self.controller.bindings, {'a2': '0x3'})
        self.assertEqual(self.touched('0x2'), [])

    def test_shared_terminal_slot_does_not_take_a_terminal_with_the_same_title(self):
        self.shared_profile(cls='kitty', title='~')
        self.hypr.clients = [window(1, cls='kitty', title='~'), window(2, cls='kitty', title='~', workspace=5)]
        self.controller.reconcile()
        self.assertEqual(self.controller.bindings, {'a1': '0x1'})
        self.assertEqual(self.touched('0x2'), [])

    def test_shared_slots_still_wait_for_titles_only_while_unbound(self):
        self.shared_profile()
        self.hypr.clients = [window(1, title='Music')]
        self.controller.reconcile()
        self.assertFalse(self.controller.wants_title_events())
        self.hypr.clients = []
        self.controller.reconcile()
        self.assertTrue(self.controller.wants_title_events())

    def test_sibling_groups(self):
        config = e.validate({'version': 1, 'enabled': True, 'profiles': [
            profile(workspace='1', group='g', slots=[self.slot('a1'), self.slot('b1', 'chat', '')]),
            profile(workspace='2', group='g', slots=[self.slot('a2'), self.slot('b2', 'chat', '')]),
            profile(workspace='*', slots=[self.slot('all'), self.slot('c', 'chat', '')]),
            profile(workspace='3', slots=[self.slot('x', preferred='9'), self.slot('y', preferred='9')])]})
        siblings = e.slot_siblings(config)
        self.assertEqual(siblings['a2'], ('a1', 'a2', 'all'))
        self.assertEqual(siblings['b1'], ('b1', 'b2'))
        self.assertEqual(siblings['c'], ('c',))  # No picked window, no group.
        self.assertEqual(siblings['y'], ('y',))  # Same profile: two separate slots.


class MonitorIsolationTests(unittest.TestCase):
    setUp = test_controller.ControllerTests.setUp

    def test_profile_that_no_longer_fits_does_not_block_other_monitors(self):
        small = monitor(name='HDMI-A-1', x=3440, height=500, reserved=[0, 30, 0, 0])
        self.hypr.monitors.append(small)
        self.hypr.clients = [window(1, cls='app'), window(2, cls='x')]
        many = [{'id': f'b{i}', 'class': 'x', 'weight': 1} for i in range(6)]
        config = {'version': 1, 'enabled': True, 'profiles': [
            profile(slots=[{'id': 'a', 'class': 'app', 'weight': 1}]),
            profile(monitor='HDMI-A-1', workspace='*', slots=many)]}
        self.controller.set_config(e.validate(config))
        self.controller.reconcile()
        self.assertEqual(self.controller.error, '')
        self.assertIn('0x1', self.controller.managed)
        self.assertNotIn('0x2', self.controller.managed)
        state = self.controller.publish()
        self.assertTrue(state['error'].startswith('HDMI-A-1: Not enough screen space'))
        self.assertEqual(self.hypr.monitors[1]['reserved'][2], 0)

    def test_managed_windows_are_held_while_their_monitor_is_in_error(self):
        self.hypr.clients = [window(1, cls='app')]
        self.controller.set_config(e.validate({'version': 1, 'enabled': True, 'profiles': [
            profile(slots=[{'id': 'a', 'class': 'app', 'weight': 1}])]}))
        self.controller.reconcile()
        self.assertIn('0x1', self.controller.managed)
        self.hypr.monitors[0]['height'] = 150
        self.hypr.actions.clear()
        self.controller.reconcile()
        self.assertIn('0x1', self.controller.managed)
        self.assertEqual(self.hypr.actions, [])
        self.assertIn('DP-1:', self.controller.publish()['error'])
        self.hypr.monitors[0]['height'] = 1440
        self.controller.reconcile()
        self.assertEqual(self.controller.publish()['error'], '')


class EventFilterTests(unittest.TestCase):
    def test_workspace_moves_and_renames_trigger_reconcile(self):
        for name in (b'moveworkspacev2>>3,3,DP-2', b'renameworkspace>>3,code', b'monitorremovedv2>>1,DP-2,x'):
            self.assertTrue(e.relevant_events([name]))
        self.assertTrue(e.relevant_events([b'custom>>edge-strip-layout']))
        self.assertFalse(e.relevant_events([b'activewindow>>kitty,shell']))

    def test_title_changes_only_matter_while_a_slot_waits(self):
        line = [b'windowtitlev2>>abc,nvim']
        self.assertFalse(e.relevant_events(line))
        self.assertTrue(e.relevant_events(line, titles=True))

    def test_controller_waits_for_titles_only_with_unbound_slots(self):
        controller = e.Controller.__new__(e.Controller)
        controller.config = {'enabled': True, 'profiles': [profile()]}
        controller.bindings = {'a': '0x1', 'b': '0x2'}
        controller.siblings = {}
        self.assertFalse(controller.wants_title_events())
        del controller.bindings['b']
        self.assertTrue(controller.wants_title_events())
        controller.config['enabled'] = False
        self.assertFalse(controller.wants_title_events())


class ToggleActiveTests(unittest.TestCase):
    setUp = test_controller.ControllerTests.setUp

    def focus(self, c, workspace=1):
        self.hypr.monitors[0].update(focused=True, activeWorkspace={'id': workspace, 'name': str(workspace)})
        original = self.hypr.read
        self.hypr.read = lambda name: dict(c) if name == 'activewindow' else original(name)

    def test_adds_focused_window_to_a_new_profile_and_removes_it_again(self):
        c = window(1, cls='chat', title='Team chat', workspace=3)
        self.hypr.clients = [c]
        self.focus(c, workspace=3)
        self.assertEqual(self.controller.request({'action': 'toggle_active'}), {'ok': True})
        profile, = self.controller.config['profiles']
        self.assertEqual((profile['workspace'], profile['side'], profile['width']), ('3', 'right', 20))
        self.assertEqual(profile['slots'][0]['preferred'], '1')
        self.assertEqual(profile['slots'][0]['label'], 'Team chat')
        self.assertIn('0x1', self.controller.managed)
        self.assertEqual(self.controller.request({'action': 'toggle_active'}), {'ok': True})
        self.assertEqual(self.controller.config['profiles'][0]['slots'], [])
        self.assertNotIn('0x1', self.controller.managed)

    def test_adds_to_every_workspace_of_a_grouped_profile(self):
        grouped = [profile(workspace=w, group='g', slots=[]) for w in ('1', '2')]
        self.controller.set_config(e.validate({'version': 1, 'enabled': True, 'profiles': grouped}))
        c = window(5, cls='notes')
        self.hypr.clients = [c]
        self.focus(c)
        self.assertEqual(self.controller.request({'action': 'toggle_active'}), {'ok': True})
        self.assertEqual([len(p['slots']) for p in self.controller.config['profiles']], [1, 1])

    def test_refuses_when_strip_is_off_here_or_full(self):
        c = window(1, cls='chat')
        self.hypr.clients = [c]
        self.focus(c)
        self.controller.set_config(e.validate({'version': 1, 'enabled': True,
                                               'profiles': [profile(enabled=False, slots=[])]}))
        with self.assertRaisesRegex(ValueError, 'off on this workspace'):
            self.controller.request({'action': 'toggle_active'})
        full = [{'id': f's{i}', 'class': 'x', 'weight': 1} for i in range(6)]
        self.controller.set_config(e.validate({'version': 1, 'enabled': True, 'profiles': [profile(slots=full)]}))
        with self.assertRaisesRegex(ValueError, 'six'):
            self.controller.request({'action': 'toggle_active'})


if __name__ == '__main__':
    unittest.main()
