"""backend.plugin_enabled() and bridge.lua must agree on shell.json.

Both test suites read tests/fixtures/shell/: a file named enabled--*.json must
count as enabled and disabled--*.json as disabled (see tests/test_bridge.lua).
"""
import json
from pathlib import Path
import unittest

from test_model import e as backend

CASES = sorted((Path(__file__).parent/'fixtures/shell').glob('*.json'))


def enabled(text):
    # The same fallback release_if_disabled() uses for unreadable files.
    try:
        shell = json.loads(text)
    except ValueError:
        return True
    return backend.plugin_enabled(shell)


class EnabledRuleTests(unittest.TestCase):
    def test_shared_cases(self):
        self.assertGreater(len(CASES), 10)
        for path in CASES:
            with self.subTest(path.name):
                self.assertEqual(enabled(path.read_text()), path.name.startswith('enabled--'))
