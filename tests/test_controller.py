import copy
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

from test_model import e, monitor, profile


class FakeHypr:
    def __init__(self):
        self.monitors = [monitor(reserved=[0,30,0,0])]
        self.clients = []
        self.actions = []
        self.fail_reserve = False

    def read(self, what):
        return copy.deepcopy({'monitors': self.monitors, 'clients': self.clients, 'workspaces': []}[what])

    def reserve(self, desired):
        if self.fail_reserve:
            self.fail_reserve = False
            raise RuntimeError('reservation failed')
        for monitor in self.monitors:
            left, right = desired.get(monitor['name'], (0, 0))
            monitor['reserved'] = [left, 30, right, 0]

    def reservations(self):
        return {m['name']: (m['reserved'][0], m['reserved'][2]) for m in self.monitors}

    def dispatch(self, name, value):
        self.actions.append((name,value))


class ControllerTests(unittest.TestCase):
    def test_reservation_failure_retries_without_external_events(self):
        self.hypr.clients = [client('chat', 1)]
        # Already in its slot, so only the reservation can schedule another pass.
        self.hypr.clients[0].update(at=[2764, 42], size=[664, 1386])
        self.controller.config = e.validate({'version': 1, 'enabled': True, 'profiles': [profile()]})
        self.hypr.fail_reserve = True
        with patch.object(e.time, 'monotonic', return_value=10):
            self.controller.reconcile()
        self.assertEqual(self.controller.settle_at, 12)
        self.assertEqual(self.controller.error, 'reservation failed')
        self.assertEqual(self.hypr.monitors[0]['reserved'], [0, 30, 0, 0])
        with patch.object(e.time, 'monotonic', return_value=12):
            self.controller.reconcile()
        self.assertEqual(self.controller.error, '')
        self.assertIsNone(self.controller.settle_at)
        self.assertNotEqual(self.hypr.monitors[0]['reserved'], [0, 30, 0, 0])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.paths = patch.multiple(e, CONFIG=Path(self.tmp.name)/'config.json', RUNTIME=Path(self.tmp.name))
        self.paths.start()
        self.addCleanup(self.paths.stop)
        self.hypr = FakeHypr()
        self.controller = e.Controller(self.hypr)

    def test_failed_reservation_retries_without_corrupting_baseline(self):
        self.hypr.clients = [client('chat', 1)]
        self.controller.config = e.validate({'version':1,'enabled':True,'profiles':[profile()]})
        self.hypr.fail_reserve = True
        self.controller.reconcile()
        self.assertEqual(self.controller.reservations['DP-1'],(0,0))
        self.assertIn('reservation failed',self.controller.error)
        self.controller.reconcile()
        self.assertEqual(self.hypr.monitors[0]['reserved'],[0,30,688,0])
        self.assertEqual(self.controller.error,'')

    def test_failed_save_rolls_back_disk_and_runtime(self):
        self.hypr.clients = [client('chat', 1)]
        e.atomic_json(e.CONFIG,self.controller.config)
        before=copy.deepcopy(self.controller.config)
        self.hypr.fail_reserve=True
        result=self.controller.request({'action':'save','config':{'version':1,'enabled':True,'profiles':[profile()]}})
        self.assertFalse(result['ok'])
        self.assertEqual(self.controller.config,before)
        self.assertEqual(self.hypr.monitors[0]['reserved'],[0,30,0,0])
        self.assertEqual(__import__('json').loads(e.CONFIG.read_text()),before)

    def test_impossible_slot_geometry_rejected_before_mutation(self):
        self.hypr.monitors[0]['height']=150
        with self.assertRaises(ValueError):
            self.controller.request({'action':'save','config':{'version':1,'enabled':True,'profiles':[profile()]}})
        self.assertFalse(e.CONFIG.exists())
        self.assertEqual(self.hypr.monitors[0]['reserved'],[0,30,0,0])

    def test_reused_address_is_not_restored_to_old_window(self):
        c={'stableId':'new','pid':22,'class':'chat','pinned':False}
        self.controller.managed['0x123']={'identity':'old:21:chat'}
        self.controller.restore('0x123',c)
        self.assertEqual(self.hypr.actions,[])
        self.assertEqual(self.controller.managed,{})

    def test_strip_windows_are_tagged_once_and_untagged_on_restore(self):
        # The tag keeps Omarchy's floating-window titlebar off strip apps (bridge.lua).
        self.controller.config = e.validate({'version': 1, 'enabled': True,
            'profiles': [profile(slots=[{'id': 'chat', 'class': 'chat', 'weight': 1}])]})
        self.hypr.clients = [client('chat', 1)]
        self.controller.reconcile()
        self.assertEqual([a for a in self.hypr.actions if a[0] == 'tagwindow'], [('tagwindow', '+oma-edge,address:0x1')])
        self.hypr.actions.clear()
        self.hypr.clients[0]['tags'] = ['oma-edge']
        self.controller.reconcile()
        self.assertNotIn('tagwindow', [a[0] for a in self.hypr.actions])
        c = dict(self.hypr.clients[0], pinned=False)
        self.hypr.actions.clear()
        self.controller.restore('0x1', c)
        self.assertEqual(self.hypr.actions[0], ('tagwindow', '-oma-edge,address:0x1'))

    def test_titlebar_rule_is_refreshed_after_tag_changes(self):
        # hyprbars doesn't re-check rules on tag changes; re-adding the rule does.
        rule = ('titlebarrule', '')
        self.controller.config = e.validate({'version': 1, 'enabled': True,
            'profiles': [profile(slots=[{'id': 'chat', 'class': 'chat', 'weight': 1}])]})
        self.hypr.clients = [client('chat', 1)]
        self.controller.reconcile()
        actions = self.hypr.actions
        self.assertEqual(actions.count(rule), 1)
        self.assertGreater(actions.index(rule), actions.index(('tagwindow', '+oma-edge,address:0x1')))
        # No tag change, no refresh.
        self.hypr.actions.clear()
        self.hypr.clients[0].update(tags=['oma-edge'])
        self.controller.reconcile()
        self.assertNotIn(rule, self.hypr.actions)
        # Releasing the window untags it, and the refresh gives its titlebar back.
        self.controller.config = e.validate({'version': 1, 'enabled': False, 'profiles': []})
        self.hypr.actions.clear()
        self.controller.reconcile()
        self.assertIn(('tagwindow', '-oma-edge,address:0x1'), self.hypr.actions)
        self.assertIn(rule, self.hypr.actions)

    def test_titlebar_rule_is_refreshed_once_for_windows_tagged_before_start(self):
        rule = ('titlebarrule', '')
        self.hypr.clients = [dict(client('chat', 1), tags=['oma-edge'])]
        self.controller.reconcile()
        self.assertEqual(self.hypr.actions.count(rule), 1)
        self.hypr.actions.clear()
        self.controller.reconcile()
        self.assertNotIn(rule, self.hypr.actions)

    def test_hypr_titlebar_rule_is_guarded_lua(self):
        hypr = e.Hypr()
        with patch.object(hypr, 'run') as run:
            hypr.dispatch('titlebarrule', '')
        run.assert_called_once_with('eval', e.TITLEBAR_RULE)
        self.assertTrue(e.TITLEBAR_RULE.startswith('if hl.plugin and hl.plugin.hyprbars then'))
        self.assertIn('tag = "oma-edge"', e.TITLEBAR_RULE)

    def test_restoring_tiled_window_unpins_and_returns_original_workspace(self):
        c={'stableId':'a','pid':22,'class':'chat','pinned':True}
        self.controller.managed['0x123']={'identity':'a:22:chat','workspace':'3','floating':False,'pinned':False}
        self.controller.restore('0x123',c)
        self.assertEqual(self.hypr.actions,[('pin','address:0x123'),('movetoworkspacesilent','3,address:0x123'),('settiled','address:0x123')])

def client(cls, number):
    return {'address': '0x' + str(number), 'stableId': str(number), 'pid': number,
            'class': cls, 'mapped': True, 'fullscreen': 0, 'grouped': [],
            'pinned': False, 'floating': True, 'at': [0, 0], 'size': [100, 100],
            'workspace': {'id': 1, 'name': '1'}}


class DynamicHeightTests(unittest.TestCase):
    setUp = ControllerTests.setUp
    def configure_three(self, weights=(1, 1, 1)):
        slots = [{'id': str(i), 'class': cls, 'weight': weight}
                 for i, (cls, weight) in enumerate(zip(('first', 'middle', 'last'), weights))]
        self.controller.config = e.validate({'version':1, 'enabled':True,
                                            'profiles':[profile(slots=slots)]})
        self.hypr.clients = [client(cls, i + 1) for i, cls in enumerate(('first', 'middle', 'last'))]

    def resize_heights(self):
        self.hypr.actions.clear()
        self.controller.reconcile()
        self.assertEqual(self.controller.error, '')
        return {value.rsplit(',', 1)[1]: int(value.split(',')[0].split()[2])
                for action, value in self.hypr.actions if action == 'resizewindowpixel'}

    def test_closed_middle_app_reflows_and_reopened_app_returns_in_order(self):
        self.configure_three()
        heights = self.resize_heights()
        self.assertLessEqual(max(heights.values()) - min(heights.values()), 1)
        middle = self.hypr.clients.pop(1)
        heights = self.resize_heights()
        self.assertEqual(heights, {'address:0x1':686, 'address:0x3':686})
        moves = [v for a, v in self.hypr.actions if a == 'movewindowpixel']
        self.assertIn('exact 2764 742,address:0x3', moves)
        self.assertEqual(len(self.controller.config['profiles'][0]['slots']), 3)
        self.hypr.clients.append(middle)
        heights = self.resize_heights()
        self.assertEqual(len(heights), 3)
        self.assertLessEqual(max(heights.values()) - min(heights.values()), 1)

    def test_removed_assignment_reflows_and_remaining_weight_is_respected(self):
        self.configure_three((1, 1, 2))
        self.resize_heights()
        self.controller.config['profiles'][0]['slots'].pop(1)
        heights = self.resize_heights()
        # Restoration of the removed app emits its original 100px resize too.
        self.assertAlmostEqual(heights['address:0x3'] / heights['address:0x1'], 2, delta=.01)
        self.assertNotIn('0x2', self.controller.managed)

    def test_delayed_minimum_height_acknowledgement_reflows_with_gaps(self):
        self.configure_three()
        self.resize_heights()
        deadline = self.controller.settle_at
        self.assertIsNotNone(deadline)
        for c, height, y in zip(self.hypr.clients, (453,504,453), (42,509,975)):
            c['size'] = [664,height]
            c['at'] = [2764,y]
        with patch.object(e.time, 'monotonic', return_value=deadline + .01):
            heights = self.resize_heights()
        self.assertEqual(heights, {'address:0x1':427, 'address:0x3':427})
        moves = [v for a,v in self.hypr.actions if a == 'movewindowpixel']
        self.assertIn('exact 2764 483,address:0x2', moves)
        self.assertIn('exact 2764 1001,address:0x3', moves)

    def test_single_present_app_fills_height_and_no_apps_is_safe(self):
        self.configure_three()
        self.hypr.clients = self.hypr.clients[:1]
        self.assertEqual(self.resize_heights(), {'address:0x1':1386})
        self.hypr.clients = []
        self.assertEqual(self.resize_heights(), {})
        self.assertEqual(self.controller.managed, {})

if __name__=='__main__': unittest.main()


class TerminalSelectionTests(unittest.TestCase):
    setUp = ControllerTests.setUp

    def configure(self):
        self.cliamp = dict(client('kitty', 2), title='cliamp')
        self.nvim = dict(client('kitty', 1), title='tmux nvim')
        self.hypr.clients = [self.nvim, self.cliamp]
        self.controller.config = e.validate({'version': 1, 'enabled': True,
            'profiles': [profile(slots=[{'id': 'terminal', 'class': 'kitty',
                'preferred': '2', 'windowTitle': 'cliamp', 'weight': 1}])]})

    def test_explicit_selection_beats_old_binding_and_survives_title_change(self):
        self.configure()
        self.controller.bindings['terminal'] = self.nvim['address']
        self.controller.reconcile()
        self.assertEqual(self.controller.error, '')
        self.assertEqual(set(self.controller.managed), {self.cliamp['address']})
        self.cliamp['title'] = 'Playing a song'
        self.controller.reconcile()
        self.assertEqual(set(self.controller.managed), {self.cliamp['address']})

    def test_close_does_not_capture_nvim_and_reopen_reclaims_by_title(self):
        self.configure()
        self.controller.reconcile()
        self.hypr.clients = [self.nvim]
        self.controller.reconcile()
        self.assertEqual(self.controller.managed, {})
        reopened = dict(client('kitty', 3), title='cliamp')
        self.hypr.clients.append(reopened)
        self.controller.reconcile()
        self.assertEqual(set(self.controller.managed), {reopened['address']})
        reopened['title'] = 'Playing a song'
        self.controller.reconcile()
        self.assertEqual(set(self.controller.managed), {reopened['address']})

    def test_ambiguous_title_and_legacy_slots_do_not_capture_other_terminals(self):
        self.configure()
        slot = self.controller.config['profiles'][0]['slots'][0]
        slot['preferred'] = 'missing'
        self.nvim['title'] = 'cliamp'
        self.controller.reconcile()
        self.assertEqual(self.controller.managed, {})
        slot['windowTitle'] = ''
        self.controller.reconcile()
        self.assertEqual(self.controller.managed, {})

    def reopened_terminal_with_changed_title(self):
        self.configure()
        self.controller.config['profiles'][0]['slots'][0]['preferred'] = 'old-window'
        self.controller.reconcile()
        self.cliamp['title'] = 'Playing a different track | cliamp'

    def test_adding_and_reordering_slots_keeps_reopened_terminal(self):
        self.reopened_terminal_with_changed_title()
        other = dict(client('localsend', 3), title='LocalSend')
        self.hypr.clients.append(other)
        config = copy.deepcopy(self.controller.config)
        terminal = config['profiles'][0]['slots'][0]
        terminal['id'] = 'new_position_1'
        terminal['weight'] = 2
        config['profiles'][0]['slots'].insert(0, {
            'id': 'new_position_0', 'class': 'localsend', 'preferred': '3', 'weight': 1})
        result = self.controller.request({'action': 'save', 'config': config})
        self.assertTrue(result['ok'], result)
        self.assertEqual(set(self.controller.managed), {self.cliamp['address'], other['address']})
        self.assertEqual(self.controller.bindings['new_position_1'], self.cliamp['address'])
        self.controller.reconcile()
        self.assertEqual(set(self.controller.managed), {self.cliamp['address'], other['address']})

    def test_replacing_selection_does_not_retain_old_terminal(self):
        self.reopened_terminal_with_changed_title()
        config = copy.deepcopy(self.controller.config)
        slot = config['profiles'][0]['slots'][0]
        slot.update(preferred='1', windowTitle='tmux nvim')
        self.assertTrue(self.controller.request({'action': 'save', 'config': config})['ok'])
        self.assertEqual(set(self.controller.managed), {self.nvim['address']})

    def test_restart_preserves_identity_checked_terminal_binding(self):
        self.reopened_terminal_with_changed_title()
        e.atomic_json(e.CONFIG, self.controller.config)
        restarted = e.Controller(self.hypr)
        restarted.load()
        restarted.reconcile()
        self.assertEqual(set(restarted.managed), {self.cliamp['address']})
        self.cliamp['pid'] += 100
        restarted.reconcile()
        self.assertEqual(restarted.managed, {})


class MinimumWidthTests(unittest.TestCase):
    setUp = ControllerTests.setUp

    def configure(self, side='right'):
        self.hypr.monitors = [monitor(width=1920, height=1080, scale=1.25,
                                      reserved=[0,30,0,0])]
        self.hypr.clients = [client('chat', 1)]
        self.controller.config = e.validate({'version':1, 'enabled':True,
            'profiles':[profile(side=side, slots=[{'id':'chat','class':'chat','weight':1}])]})
        with patch.object(e.time, 'monotonic', return_value=10):
            self.controller.reconcile()
        self.assertEqual(self.controller.error, '')
        self.hypr.clients[0]['size'] = [323,810]

    def test_scaled_laptop_expands_both_sides_and_preserves_preference(self):
        for side in ('left', 'right'):
            with self.subTest(side=side):
                self.configure(side)
                self.hypr.actions.clear()
                with patch.object(e.time, 'monotonic', return_value=10.21):
                    self.controller.reconcile()
                self.assertEqual(self.controller.error, '')
                self.assertEqual(self.hypr.monitors[0]['reserved'],
                                 [347,30,0,0] if side == 'left' else [0,30,347,0])
                x = 12 if side == 'left' else 1201
                self.assertIn(('movewindowpixel', f'exact {x} 42,address:0x1'), self.hypr.actions)
                self.assertLessEqual(x + 323 + 12, 1536)
                self.assertEqual(self.controller.config['profiles'][0]['width'], 20)
                self.controller.minimum_widths.clear()
                self.controller.size_requests.clear()

    def test_state_reports_app_minimum_as_percent_for_the_panel(self):
        self.configure()
        self.assertEqual(self.controller.publish()['minimums'], {})
        with patch.object(e.time, 'monotonic', return_value=10.21):
            self.controller.reconcile()
        # 323px window + 12px margins on each side of a 1536px-wide logical monitor.
        self.assertEqual(self.controller.publish()['minimums'], {'chat': 23})

    def test_close_restores_preferred_width_and_reused_identity_is_not_constrained(self):
        self.configure()
        with patch.object(e.time, 'monotonic', return_value=10.21):
            self.controller.reconcile()
        self.hypr.clients = []
        self.controller.reconcile()
        self.assertEqual(self.hypr.monitors[0]['reserved'], [0,30,0,0])
        self.assertEqual(self.controller.minimum_widths, {})
        self.hypr.clients = [dict(client('chat',1), pid=99)]
        self.controller.reconcile()
        self.assertEqual(self.hypr.monitors[0]['reserved'], [0,30,307,0])

    def test_initial_large_window_is_not_a_minimum_and_early_ack_is_ignored(self):
        self.configure()
        with patch.object(e.time, 'monotonic', return_value=10.05):
            self.controller.reconcile()
        self.assertEqual(self.hypr.monitors[0]['reserved'], [0,30,307,0])
        self.assertEqual(self.controller.minimum_widths, {})

    def test_reused_address_cannot_inherit_a_live_constraint(self):
        self.configure()
        with patch.object(e.time, 'monotonic', return_value=10.21):
            self.controller.reconcile()
        self.hypr.clients[0]['pid'] = 99
        self.hypr.clients[0]['size'] = [283,810]
        with patch.object(e.time, 'monotonic', return_value=10.4):
            self.controller.reconcile()
        self.assertEqual(self.controller.minimum_widths, {})
        self.assertEqual(self.hypr.monitors[0]['reserved'], [0,30,307,0])

    def test_widening_quickly_does_not_lock_the_strip_wide(self):
        # Dragging or scrolling the width up resizes the window again within two
        # seconds. The window then matches the new width, which is larger than the
        # earlier request, but that is not an app minimum: the strip must shrink again.
        self.hypr.monitors = [monitor(width=1920, height=1080, scale=1, reserved=[0,30,0,0])]
        self.hypr.clients = [client('chat', 1)]
        config = {'version':1, 'enabled':True,
                  'profiles':[profile(slots=[{'id':'chat','class':'chat','weight':1}])]}
        def resize(width, at):
            config['profiles'][0]['width'] = width
            with patch.object(e.time, 'monotonic', return_value=at):
                self.controller.config = e.validate(copy.deepcopy(config))
                self.controller.reconcile()
            box = [a for a in self.hypr.actions if a[0] == 'resizewindowpixel'][-1][1]
            self.hypr.clients[0]['size'] = [int(n) for n in box.split(',')[0].split()[1:3]]
        resize(20, 10)
        resize(30, 10.4)
        with patch.object(e.time, 'monotonic', return_value=10.6):
            self.controller.reconcile()
        self.assertEqual(self.controller.minimum_widths, {})
        resize(20, 11)
        self.assertEqual(self.hypr.monitors[0]['reserved'], [0,30,384,0])

    def test_impossible_width_reports_error(self):
        with self.assertRaisesRegex(ValueError, 'minimum width'):
            e.geometry(monitor(width=1920, height=1080, scale=1.25), profile(),
                       minimum_width=1600)
