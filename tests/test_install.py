import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('installer', Path(__file__).parents[1] / 'install.py')
installer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer)

BAR = '''Item {
  id: root
  component BarPanel: PanelWindow {
    id: barWindow
    exclusionMode: root.barHidden ? ExclusionMode.Ignore : ExclusionMode.Auto
    margins {
      left: root.barHidden && root.position === "left" ? -root.barSize : 0
      right: root.barHidden && root.position === "right" ? -root.barSize : 0
    }
  }
}
'''

class InstallTests(unittest.TestCase):
    def test_legacy_adapter_removal_is_exact_and_idempotent(self):
        legacy = (Path(__file__).parent/'fixtures/legacy_bar.qml').read_text()
        self.assertEqual(installer.remove_bar_adapter(legacy), BAR)
        self.assertEqual(installer.remove_bar_adapter(BAR), BAR)

    def test_setup_accepts_standard_or_unrelated_custom_bar(self):
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory)
            (config/'hypr').mkdir()
            (config/'omarchy').mkdir()
            (config/'hypr/hyprland.lua').write_text('-- config')
            for bar in ('omarchy.bar', 'unrelated.custom-bar'):
                (config/'omarchy/shell.json').write_text('{"bar":{"id":"'+bar+'"}}')
                with patch.object(installer, 'CFG', config), patch.object(installer.shutil, 'which', return_value='/bin/tool'):
                    installer.preflight()
                self.assertFalse((config/'omarchy/plugins').exists())

    def test_conflicting_installation_is_rejected_without_writes(self):
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory)
            target = config / 'omarchy/plugins' / installer.ID
            target.mkdir(parents=True)
            sentinel = target / 'keep.txt'
            sentinel.write_text('existing installation')
            with patch.object(installer, 'CFG', config), patch.object(installer.shutil, 'which', return_value='/bin/tool'):
                with self.assertRaisesRegex(SystemExit, 'refusing to overwrite'):
                    installer.preflight()
            self.assertEqual(sentinel.read_text(), 'existing installation')
            self.assertEqual(list(target.iterdir()), [sentinel])

    def test_failed_setup_restores_changed_files(self):
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory)
            file = config/'hyprland.lua'
            file.write_text('original')
            def failing_setup():
                installer.write(file, 'changed')
                raise RuntimeError('simulated failure')
            with patch.multiple(installer, CFG=config, BACKUP=config/'backups', ORIGINALS={}), \
                    patch.object(installer, 'main', side_effect=failing_setup), patch.object(installer, 'run'):
                with self.assertRaisesRegex(RuntimeError, 'simulated failure'):
                    installer.install_safely()
            self.assertEqual(file.read_text(), 'original')


class BridgeSetupTests(unittest.TestCase):
    """The service sets up the bridge itself on the standard install path."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.config = Path(self.tmp.name)
        (self.config/'hypr').mkdir()
        self.hypr = self.config/'hypr/hyprland.lua'
        self.hypr.write_text('-- user config\n')
        self.calls = []
        self.errors = ''
        self.errors_before = ''
        self.marker = self.config/'omarchy-edge-strip-bridge'
        def run(*args):
            self.calls.append(args)
            if args == ('hyprctl', 'reload') and installer.BRIDGE_MARKER in self.hypr.read_text():
                self.marker.write_text('session-1')  # bridge.lua loaded while enabled
            if args[1:] == ('configerrors',):
                return self.errors if ('hyprctl', 'reload') in self.calls else self.errors_before
            return ''
        for patcher in (patch.multiple(installer, CFG=self.config, BACKUP=self.config/'backups', ORIGINALS={}),
                        patch.object(installer, 'run', side_effect=run),
                        patch.object(installer, 'hyprland_version', return_value=(0, 56, 2)),
                        patch.dict(installer.os.environ, {'XDG_RUNTIME_DIR': str(self.config),
                                                          'HYPRLAND_INSTANCE_SIGNATURE': 'session-1'})):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_adds_guarded_loader_once_and_reloads(self):
        self.assertEqual(installer.ensure_bridge(), '')
        text = self.hypr.read_text()
        self.assertTrue(text.startswith(installer.BRIDGE_MARKER + '\ndo local f = io.open([['))
        self.assertIn(str(installer.ROOT/'bridge.lua'), text)
        self.assertTrue(text.endswith('-- user config\n'))
        self.assertIn(('hyprctl', 'reload'), self.calls)
        self.assertEqual((self.config/'backups/hypr/hyprland.lua').read_text(), '-- user config\n')
        self.calls.clear()
        self.assertEqual(installer.ensure_bridge(), '')
        self.assertEqual(self.hypr.read_text(), text)
        self.assertEqual(self.calls, [])

    def test_loader_moved_by_user_is_left_in_place(self):
        installer.ensure_bridge()
        loader = self.hypr.read_text().replace('-- user config\n', '')
        self.hypr.write_text('-- first\n' + loader + '-- user config\n')
        installer.ORIGINALS.clear()
        self.calls.clear()
        self.assertEqual(installer.ensure_bridge(), '')
        self.assertTrue(self.hypr.read_text().startswith('-- first\n'))
        self.assertEqual(self.calls, [])

    def test_stale_loader_path_is_replaced(self):
        self.hypr.write_text(installer.bridge_loader(Path('/old/checkout/bridge.lua')) + '-- user config\n')
        self.assertEqual(installer.ensure_bridge(), '')
        text = self.hypr.read_text()
        self.assertNotIn('/old/checkout', text)
        self.assertEqual(text.count(installer.BRIDGE_MARKER), 1)

    def test_config_error_rolls_back(self):
        self.errors = 'bridge.lua:1: boom'
        message = installer.ensure_bridge()
        self.assertIn('boom', message)
        self.assertEqual(self.hypr.read_text(), '-- user config\n')
        self.assertEqual(self.calls.count(('hyprctl', 'reload')), 2)

    def test_unrelated_existing_config_errors_do_not_block_setup(self):
        self.errors_before = self.errors = 'monitors.lua:3: unrelated'
        self.assertEqual(installer.ensure_bridge(), '')
        self.assertIn(installer.BRIDGE_MARKER, self.hypr.read_text())

    def test_old_hyprland_or_missing_config_changes_nothing(self):
        with patch.object(installer, 'hyprland_version', return_value=(0, 55, 0)):
            self.assertIn('0.56', installer.ensure_bridge())
        self.hypr.unlink()
        self.assertIn('hyprland.lua', installer.ensure_bridge())
        self.assertEqual(self.calls, [])

    def test_reenabling_reloads_once_when_bridge_was_skipped(self):
        installer.ensure_bridge()
        installer.ORIGINALS.clear()
        self.marker.unlink()  # A reload while disabled skipped the bridge.
        self.calls.clear()
        self.assertEqual(installer.ensure_bridge(), '')
        self.assertEqual(self.calls.count(('hyprctl', 'reload')), 1)
        self.assertTrue(installer.bridge_active())
        self.calls.clear()
        self.assertEqual(installer.ensure_bridge(), '')
        self.assertEqual(self.calls, [])

    def test_marker_from_another_session_is_not_active(self):
        self.marker.write_text('old-session')
        self.assertFalse(installer.bridge_active())

    def test_disable_reloads_only_when_bridge_is_loaded(self):
        self.assertFalse(installer.unload_bridge())
        self.assertEqual(self.calls, [])
        self.marker.write_text('session-1')
        self.assertTrue(installer.unload_bridge())
        self.assertEqual(self.calls, [('hyprctl', 'reload')])

    def test_uninstall_pattern_removes_exactly_the_loader(self):
        installer.ensure_bridge()
        self.assertEqual(installer.remove_bridge_loader(self.hypr.read_text()), '-- user config\n')
