import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from webkiosk import led_calibration


class LedCalibrationTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / 'device/led-calibration.json'
        patch = mock.patch.object(led_calibration, 'state_path', return_value=self.path)
        patch.start()
        self.addCleanup(patch.stop)
        patch = mock.patch('webkiosk.artemis_footswitch.set_launchpad_leds')
        self.hardware = patch.start()
        self.addCleanup(patch.stop)

    def test_preview_save_cancel_and_reload(self):
        balance = {'red': 22, 'green': 30, 'blue': 17}
        led_calibration.apply('preview', balance, 'white')
        self.hardware.assert_called_with(colors=['#FFFFFF'] * 5, white_balance=balance, color_calibration=led_calibration.default_colors())
        self.assertFalse(self.path.exists())
        led_calibration.apply('save', balance)
        self.assertEqual(led_calibration.read_balance(), balance)
        led_calibration.apply('preview', led_calibration.NEUTRAL)
        led_calibration.apply('cancel')
        self.hardware.assert_called_with(colors=None, white_balance=balance, color_calibration=led_calibration.default_colors())
        self.assertEqual(led_calibration.read_balance(), balance)

    def test_named_profiles_survive_switching_and_preview(self):
        white = ['#FFFFFF'] * 5
        custom = ['#010203', *led_calibration.PALETTE[1:]]
        for name, palette in [('Night', white), ('Stage', custom)]:
            led_calibration.apply('save', led_calibration.NEUTRAL, palette=palette, profile_name=name)
        led_calibration.apply('preview', led_calibration.NEUTRAL, palette=white)
        led_calibration.apply('cancel')
        self.assertEqual(led_calibration.read_palette(), custom)
        config = led_calibration.snapshot()
        self.assertEqual(config['profiles']['Night']['palette'], white)
        self.assertEqual(config['profiles']['Stage']['palette'], custom)
        self.assertEqual(config['activeProfile'], 'Stage')
        with self.assertRaises(ValueError):
            led_calibration.apply('save', led_calibration.NEUTRAL, palette=['invalid'] * 5)
        self.assertEqual(led_calibration.snapshot(), config)

    def test_greyscale_separates_black_preset_from_lit_switch(self):
        shades = ["#FFFFFF", "#BFBFBF", "#808080", "#404040", "#000000"]
        white = ["#FFFFFF"] * 5
        led_calibration.apply("preview", led_calibration.NEUTRAL, palette=shades, palette_mode="greyscale")
        self.assertEqual(self.hardware.call_args.kwargs["colors"], white)
        self.assertFalse(self.path.exists())
        led_calibration.apply("save", led_calibration.NEUTRAL, palette=shades, palette_mode="greyscale", profile_name="Stage")
        self.assertEqual(led_calibration.read_led_palette(), white)
        self.assertEqual(led_calibration.read_palette(), shades)
        self.assertEqual(led_calibration.snapshot()["profiles"]["Stage"]["paletteMode"], "greyscale")
        led_calibration.apply("save", led_calibration.NEUTRAL, palette=led_calibration.PALETTE, palette_mode="direct")
        self.assertEqual(led_calibration.read_led_palette(), led_calibration.PALETTE)

    def test_first_boot_palette_preserves_calibration_without_claiming_uart(self):
        balance = {'red': 20, 'green': 21, 'blue': 22}
        led_calibration.apply('save', balance, profile_name='Stage')
        self.hardware.reset_mock()
        led_calibration.apply('save-palette', palette=['#FFFFFF'] * 5, palette_mode='direct')
        self.hardware.assert_not_called()
        config = led_calibration.snapshot()
        self.assertEqual(config['whiteBalance'], balance)
        self.assertEqual(config['profiles']['Stage']['palette'], led_calibration.PALETTE)
        self.assertEqual(config['palette'], ['#FFFFFF'] * 5)

    def test_invalid_input_never_reaches_hardware(self):
        for value in (None, {}, {'red': True, 'green': 32, 'blue': 32}, {'red': 256, 'green': 32, 'blue': 32}, {'red': 1.5, 'green': 32, 'blue': 32}):
            with self.assertRaises(ValueError):
                led_calibration.apply('save', value)
        self.hardware.assert_not_called()

    def test_hardware_failure_does_not_save(self):
        self.hardware.side_effect = RuntimeError('UART unavailable')
        with self.assertRaises(RuntimeError):
            led_calibration.apply('save', led_calibration.NEUTRAL)
        self.assertFalse(self.path.exists())

    def test_failed_write_restores_saved_balance(self):
        with mock.patch('webkiosk.led_calibration.os.replace', side_effect=OSError('disk full')):
            with self.assertRaises(OSError):
                led_calibration.apply('save', led_calibration.NEUTRAL)
        self.hardware.assert_called_with()
        self.assertFalse(self.path.exists())
        self.assertEqual(list(self.path.parent.iterdir()), [])

    def test_corrupt_state_uses_artemis_defaults(self):
        self.path.parent.mkdir(parents=True)
        for content in ('{', 'null', '{"whiteBalance":{"red":-1}}'):
            self.path.write_text(content)
            self.assertEqual(led_calibration.read_balance(), {"red": 46, "green": 32, "blue": 32})

    def test_independent_colors_persist_and_cancel_restores_saved_mixes(self):
        colors = led_calibration.default_colors()
        colors['#E63946'] = {'red': 210, 'green': 10, 'blue': 15}
        led_calibration.apply('preview', led_calibration.NEUTRAL, 'palette', colors)
        self.assertFalse(self.path.exists())
        led_calibration.apply('save', led_calibration.NEUTRAL, 'palette', colors)
        self.assertEqual(led_calibration.read_colors(), colors)
        self.assertEqual(led_calibration.read_balance(), led_calibration.NEUTRAL)
        led_calibration.apply('preview', led_calibration.NEUTRAL, 'palette', led_calibration.default_colors())
        led_calibration.apply('cancel')
        self.hardware.assert_called_with(colors=None, white_balance=led_calibration.NEUTRAL, color_calibration=colors)
        self.assertEqual(led_calibration.calibrated_rgb((230, 57, 70), colors), (210, 10, 15))
        for rgb in ((255, 255, 255), (0, 0, 0), (1, 2, 3)):
            self.assertEqual(led_calibration.calibrated_rgb(rgb, colors), rgb)

    def test_legacy_balance_keeps_original_color_mixes(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text(json.dumps({'schemaVersion': 1, 'whiteBalance': {'red': 21, 'green': 32, 'blue': 19}}))
        self.assertEqual(led_calibration.read_colors(), led_calibration.default_colors())
        self.assertEqual(led_calibration.read_balance()['red'], 21)

    def test_invalid_color_corrections_are_rejected_before_hardware(self):
        colors = led_calibration.default_colors()
        colors['#E63946']['green'] = -1
        for value in ({}, [], colors):
            with self.assertRaises(ValueError):
                led_calibration.apply('save', led_calibration.NEUTRAL, 'palette', value)
        self.hardware.assert_not_called()

    def test_old_purple_calibration_is_retained_for_magenta(self):
        colors = led_calibration.default_colors()
        mix = {'red': 95, 'green': 0, 'blue': 84}
        colors.pop('#FF00FF')
        colors['#826AED'] = mix
        self.path.parent.mkdir(parents=True)
        self.path.write_text(json.dumps({'schemaVersion': 2, 'whiteBalance': led_calibration.NEUTRAL, 'colors': colors}))
        snapshot = led_calibration.snapshot()
        self.assertEqual(snapshot['palette'][4], '#FF00FF')
        self.assertEqual(snapshot['colors']['#FF00FF'], mix)
        self.assertEqual(led_calibration.calibrated_rgb((255, 0, 255), snapshot['colors']), (95, 0, 84))
        self.assertEqual(led_calibration.calibrated_rgb((130, 106, 237), snapshot['colors']), (95, 0, 84))
        led_calibration.apply('save', led_calibration.NEUTRAL, 'palette', snapshot['colors'])
        self.assertEqual(led_calibration.read_colors()['#FF00FF'], mix)

    def test_factory_defaults_match_houston_and_image(self):
        root = Path(__file__).resolve().parents[3]
        expected = led_calibration.default_calibration()
        self.assertEqual(expected['whiteBalance'], {'red': 46, 'green': 32, 'blue': 32})
        self.assertEqual(expected['colors']['#FF00FF'], {'red': 95, 'green': 0, 'blue': 84})
        self.assertEqual(led_calibration.read_balance(), expected['whiteBalance'])
        for path in (root / 'src/houston/backend/led-calibration-defaults.json', root / 'build/rootfs/usr/share/artemis/led-calibration-defaults.json'):
            payload = json.loads(path.read_text())
            self.assertEqual(payload['whiteBalance'], expected['whiteBalance'])
            self.assertEqual(payload['colors'], expected['colors'])
