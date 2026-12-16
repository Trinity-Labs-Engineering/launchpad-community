import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from webkiosk.settings import load_nam_mode, save_nam_mode


class NamModeTests(unittest.TestCase):
    def test_default_round_trip_and_rejected_values(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            with patch.dict(os.environ, {"LAUNCHPAD_SETTINGS_FILE": str(path)}):
                self.assertEqual(load_nam_mode(), "legacy")
                path.write_text('{"other": true, "nam_mode": "invalid"}')
                self.assertEqual(load_nam_mode(), "legacy")
                for mode in ("lite", "legacy", "single"):
                    save_nam_mode(mode)
                    self.assertEqual(load_nam_mode(), mode)
                    self.assertTrue(json.loads(path.read_text())["other"])
                for value in (True, "full", None, {}):
                    with self.assertRaises(ValueError):
                        save_nam_mode(value)
                self.assertEqual(load_nam_mode(), "single")
