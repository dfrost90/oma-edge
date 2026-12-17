"""Hyprland gap settings, journal recovery and the installer's version check."""
import importlib.util
import os
from pathlib import Path
import unittest
from unittest.mock import patch

import test_controller
from test_controller import client
from test_model import e, monitor, profile

spec = importlib.util.spec_from_file_location('installer_check', Path(__file__).parents[1] / 'install.py')
installer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer)


class GapTests(unittest.TestCase):
    setUp = test_controller.ControllerTests.setUp

    def test_gap_options_are_parsed_from_hyprctl_json(self):
        self.assertEqual(e.parse_gap({'option': 'general:gaps_out', 'custom': '10 10 10 10'}, 12), 10)
        self.assertEqual(e.parse_gap({'custom': '5 20 5 20'}, 12), 20)
        self.assertEqual(e.parse_gap({'int': 8}, 12), 8)
        self.assertEqual(e.parse_gap({'int': -3}, 12), 0)
        self.assertEqual(e.parse_gap(None, 12), 12)
        self.assertEqual(e.parse_gap({'custom': 'unset'}, 12), 12)

    def test_geometry_uses_configured_gaps(self):
        p = profile(slots=[{'id': 'a', 'class': 'a', 'weight': 1}, {'id': 'b', 'class': 'b', 'weight': 1}])
        m = monitor(reserved=[0, 30, 0, 0])
        strip, boxes = e.geometry(m, p, gaps=(20, 10))
        self.assertEqual(strip, 688)
        (x1, y1, w1, h1), (x2, y2, _, h2) = boxes
        self.assertEqual((x1, y1, w1), (3440 - 688 + 20, 50, 688 - 40))
        self.assertEqual(y2, y1 + h1 + 10)
        self.assertEqual(y2 + h2, 1440 - 20)

    def test_controller_reads_gaps_once_and_after_reload(self):
        calls = []
        self.hypr.gaps = lambda: calls.append(1) or (4, 8)
        self.hypr.clients = [client('a', 1)]
        self.controller.set_config(e.validate({'version': 1, 'enabled': True, 'profiles': [
            profile(slots=[{'id': 'a', 'class': 'a', 'weight': 1}])]}))
        self.controller.reconcile()
        self.controller.reconcile()
        self.assertEqual(len(calls), 1)
        moves = [v for a, v in self.hypr.actions if a == 'movewindowpixel']
        self.assertIn('exact 2756 34,address:0x1', moves)
        self.controller.gaps = None
        self.controller.reconcile()
        self.assertEqual(len(calls), 2)

    def test_hyprland_gap_reader_falls_back_when_hyprctl_fails(self):
        with patch.object(e.subprocess, 'run', side_effect=OSError('missing')):
            self.assertEqual(e.Hypr().gaps(), e.DEFAULT_GAPS)


class JournalTests(unittest.TestCase):
    setUp = test_controller.ControllerTests.setUp

    @patch.dict(os.environ, {'HYPRLAND_INSTANCE_SIGNATURE': 'test-session'})
    def test_corrupt_journal_is_set_aside_and_controller_starts(self):
        journal = e.RUNTIME/'journal.json'
        for damaged in ('{"session": "x", "managed": ', '[]',
                        '{"session": "test-session", "managed": {"0x1": 5}}'):
            journal.write_text(damaged)
            with patch('builtins.print'):
                controller = e.Controller(self.hypr)
            self.assertEqual(controller.managed, {})
            self.assertFalse(journal.exists())
            self.assertIn('journal.corrupt-', controller.publish()['error'])
            controller.reconcile()  # Still works afterwards.
            for kept in e.RUNTIME.glob('journal.corrupt-*.json'):
                self.assertEqual(kept.read_text(), damaged)
                kept.unlink()

    @patch.dict(os.environ, {'HYPRLAND_INSTANCE_SIGNATURE': 'test-session'})
    def test_valid_journal_still_recovers(self):
        session = 'test-session'
        e.atomic_json(e.RUNTIME/'journal.json', {'session': session, 'managed': {'0x1': {'identity': 'a'}},
                                                 'reservations': {'DP-1': [0, 100]}})
        controller = e.Controller(self.hypr)
        self.assertEqual(controller.managed, {'0x1': {'identity': 'a'}})
        self.assertEqual(controller.reservations, {'DP-1': (0, 100)})
        self.assertEqual(controller.notice, '')


class VersionCheckTests(unittest.TestCase):
    def check(self, output):
        with patch.object(installer, 'run', return_value=output), patch('builtins.print'):
            return installer.check_hyprland()

    def test_supported_and_unsupported_versions(self):
        self.assertEqual(self.check('{"tag": "v0.56.2-12-gabc"}'), (0, 56, 2))
        self.assertEqual(self.check('{"version": "0.57.0"}'), (0, 57, 0))
        with self.assertRaisesRegex(SystemExit, 'needs Hyprland 0.56'):
            self.check('{"tag": "v0.49.0"}')

    def test_unreadable_version_only_warns(self):
        self.assertIsNone(self.check('not json'))
        with patch.object(installer, 'run', side_effect=OSError('missing')), patch('builtins.print'):
            self.assertIsNone(installer.check_hyprland())


if __name__ == '__main__':
    unittest.main()
