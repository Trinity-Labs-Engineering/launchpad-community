import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from webkiosk.display_brightness import restore_display_brightness


class DisplayBrightnessTests(unittest.TestCase):
    def test_restore_saved_brightness_and_ignore_invalid_state(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            state = root / "state/device/screen-brightness.json"
            state.parent.mkdir(parents=True)
            backlight = root / "backlight/device"
            backlight.mkdir(parents=True)
            (backlight / "max_brightness").write_text("255")
            brightness = backlight / "brightness"
            brightness.write_text("255")
            with patch.dict("os.environ", {"LAUNCHPAD_HOUSTON_DATA_DIR": str(root)}):
                state.write_text(json.dumps({"brightness": 40}))
                self.assertTrue(restore_display_brightness(root / "backlight"))
                self.assertEqual(brightness.read_text().strip(), "102")
                state.write_text(json.dumps({"brightness": 0}))
                self.assertFalse(restore_display_brightness(root / "backlight"))
                self.assertEqual(brightness.read_text().strip(), "102")
