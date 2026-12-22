"""Profiles follow their monitor when Omarchy gives it another block of workspaces."""
from pathlib import Path
import unittest
from unittest.mock import patch

import test_controller as fixtures
from test_controller import client
from test_model import e, profile

SLOTS = [{'id': 'chat', 'class': 'chat', 'weight': 1}]


def config(*workspaces, **kw):
    return e.validate({'version': 1, 'enabled': True, 'profiles': [
        profile(workspace=w, slots=[dict(SLOTS[0], id=f'chat{n}')], **kw) for n, w in enumerate(workspaces)]})


def workspaces(c):
    return [p['workspace'] for p in c['profiles']]


class FollowBlocksTests(unittest.TestCase):
    def test_moves_to_the_same_position_in_the_current_block(self):
        self.assertEqual(workspaces(e.follow_blocks(config('21', '22', '30'), {'DP-1': 0})), ['1', '2', '10'])
        self.assertEqual(workspaces(e.follow_blocks(config('1', '10'), {'DP-1': 2})), ['21', '30'])

    def test_leaves_all_named_and_unknown_monitors_alone(self):
        self.assertEqual(workspaces(e.follow_blocks(config('*', 'name:mail'), {'DP-1': 2})), ['*', 'name:mail'])
        self.assertEqual(workspaces(e.follow_blocks(config('21'), {'DP-9': 0})), ['21'])

    def test_never_creates_two_profiles_for_one_workspace(self):
        moved = e.follow_blocks(config('21', '1', '12', '22'), {'DP-1': 0})
        self.assertEqual(workspaces(moved), ['21', '1', '2', '22'])
        e.validate(moved)


class ControllerBlockTests(unittest.TestCase):
    def setUp(self):
        fixtures.ControllerTests.setUp(self)
        blocks = patch.object(e, 'BLOCKS', Path(self.tmp.name)/'workspaces')
        blocks.start()
        self.addCleanup(blocks.stop)
        self.hypr.clients = [client('chat', 1)]

    def block(self, n):
        # The unplugged monitor's row has an empty connector.
        e.BLOCKS.write_text(f'1\t\tFALLBACK\n{n}\tDP-1\tLG 34GP950G #1\n')

    def test_saved_profile_from_another_block_applies_after_login(self):
        self.block(0)
        e.atomic_json(e.CONFIG, config('21'))
        self.controller.load()
        self.controller.reconcile()
        self.assertEqual(self.controller.error, '')
        self.assertEqual(self.hypr.monitors[0]['reserved'], [0, 30, 688, 0])
        self.assertNotIn('movetoworkspacesilent', [a[0] for a in self.hypr.actions])

    def test_block_change_while_running_moves_strip_and_restore_target(self):
        self.block(2)
        self.hypr.monitors[0]['activeWorkspace'] = {'id': 21, 'name': '21'}
        self.hypr.clients[0]['workspace'] = {'id': 23, 'name': '23'}
        self.controller.set_config(config('21'))
        self.controller.reconcile()
        self.assertEqual(self.controller.managed['0x1']['workspace'], '23')
        self.block(0)
        self.hypr.monitors[0]['activeWorkspace'] = {'id': 1, 'name': '1'}
        self.hypr.actions.clear()
        self.controller.reconcile()
        self.assertIn(('movetoworkspacesilent', '1,address:0x1'), self.hypr.actions)
        self.assertEqual(self.controller.managed['0x1']['workspace'], '3')
        self.assertEqual(self.hypr.monitors[0]['reserved'], [0, 30, 688, 0])


if __name__ == '__main__':
    unittest.main()
