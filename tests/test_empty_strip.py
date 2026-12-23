"""A strip holds screen space only while one of its apps is open."""
import unittest
from unittest.mock import patch

import test_controller as fixtures
from test_controller import client
from test_model import e, monitor, profile
from test_reconcile import DelayedHypr


def slot(ident='chat', cls='chat', **kw):
    return dict({'id': ident, 'class': cls, 'weight': 1}, **kw)


def config(*profiles):
    return e.validate({'version': 1, 'enabled': True, 'profiles': list(profiles)})


class EmptyStripTests(unittest.TestCase):
    setUp = fixtures.ControllerTests.setUp

    def reserved(self, index=0):
        left, _, right, _ = self.hypr.monitors[index]['reserved']
        return left, right

    def apply(self, *profiles):
        self.controller.set_config(config(*profiles))
        self.controller.reconcile()
        self.assertEqual(self.controller.publish()['error'], '')

    def test_space_is_released_with_the_last_app_and_returns_with_the_first(self):
        self.hypr.clients = [client('chat', 1), client('mail', 2)]
        self.apply(profile(slots=[slot(), slot('mail', 'mail')]))
        self.assertEqual(self.reserved(), (0, 688))
        self.hypr.clients.pop(0)
        self.controller.reconcile()
        self.assertEqual(self.reserved(), (0, 688))
        self.hypr.clients.clear()
        self.controller.reconcile()
        self.assertEqual(self.reserved(), (0, 0))
        self.hypr.clients = [client('chat', 3)]
        self.controller.reconcile()
        self.assertEqual(self.reserved(), (0, 688))
        self.assertEqual(self.controller.bindings, {'chat': '0x3'})

    def test_strip_without_apps_or_with_only_other_windows_takes_no_space(self):
        self.hypr.clients = [client('editor', 1)]
        self.apply(profile(slots=[]))
        self.assertEqual(self.reserved(), (0, 0))
        self.apply(profile(slots=[slot()]))
        self.assertEqual(self.reserved(), (0, 0))
        self.assertEqual(self.hypr.actions, [])

    def test_another_window_of_the_app_does_not_hold_the_space(self):
        self.hypr.clients = [client('chat', 1), client('chat', 2)]
        self.apply(profile(slots=[slot(preferred='1')]))
        self.assertEqual(self.controller.bindings, {'chat': '0x1'})
        self.hypr.clients.pop(0)
        for _ in range(2):
            self.controller.reconcile()
            self.assertEqual(self.reserved(), (0, 0))

    def test_each_monitor_is_judged_on_its_own(self):
        self.hypr.monitors.append(monitor(name='DP-2', x=3440, reserved=[0, 30, 0, 0]))
        self.hypr.clients = [client('mail', 1)]
        self.apply(profile(slots=[slot()]),
                   profile(monitor='DP-2', side='left', slots=[slot('mail', 'mail')]))
        self.assertEqual(self.reserved(0), (0, 0))
        self.assertEqual(self.reserved(1), (688, 0))

    def test_only_the_workspace_in_view_counts(self):
        self.hypr.clients = [client('mail', 1)]
        self.apply(profile(slots=[slot()]), profile(workspace='2', slots=[slot('mail', 'mail')]))
        self.assertEqual(self.reserved(), (0, 0))
        self.hypr.monitors[0]['activeWorkspace'] = {'id': 2, 'name': '2'}
        self.controller.reconcile()
        self.assertEqual(self.reserved(), (0, 688))


class PendingReleaseTests(unittest.TestCase):
    def test_width_left_by_a_previous_run_is_cleared_before_the_shell_shows_it(self):
        fixtures.ControllerTests.setUp(self)
        self.hypr = DelayedHypr()  # The restarted shell shows no strip yet.
        self.controller = e.Controller(self.hypr)
        self.controller.set_config(config(profile(slots=[slot()])))
        self.controller.reconcile()
        self.assertEqual(self.hypr.requests, [{'DP-1': (0, 0)}])
        self.controller.reconcile()
        self.assertEqual(len(self.hypr.requests), 1)

    def test_app_reopened_while_space_is_being_released_gets_its_slot_back(self):
        fixtures.ControllerTests.setUp(self)
        self.hypr = DelayedHypr()
        self.controller = e.Controller(self.hypr)
        self.hypr.clients = [client('chat', 1)]
        self.controller.set_config(config(profile(slots=[slot()])))
        with patch.object(e.time, 'monotonic', return_value=10):
            self.controller.reconcile()
            self.hypr.acknowledge()
            self.controller.reconcile()
            self.assertEqual(self.controller.bindings, {'chat': '0x1'})
            self.hypr.clients = []
            self.controller.reconcile()
            self.assertTrue(self.controller.waiting)
            self.assertEqual(self.hypr.requests[-1], {'DP-1': (0, 0)})
            self.hypr.clients = [client('chat', 2)]
            self.controller.reconcile()
            self.hypr.acknowledge()
            self.controller.reconcile()
        self.assertFalse(self.controller.waiting)
        self.assertEqual(self.controller.bindings, {'chat': '0x2'})
        self.assertEqual(self.controller.reservations, {'DP-1': (0, 688)})


if __name__ == '__main__':
    unittest.main()
