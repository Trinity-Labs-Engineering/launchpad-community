from __future__ import annotations

import json
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest import mock

from webkiosk import artemis_footswitch


class FakeClient:
    instances: list["FakeClient"] = []

    def __init__(self, port: str, *, baud: int, timeout: float, retries: int) -> None:
        self.port = port
        self.timeout = timeout
        self.retries = retries
        self.ser = SimpleNamespace(timeout=timeout, write_timeout=timeout, is_open=True)
        self.closed = False
        self.listener_callback = None
        self.ping_count = 0
        self.led_brightness_values: list[int] = []
        self.led_values: list[tuple[int, tuple[int, int, int]]] = []
        self.__class__.instances.append(self)

    def start_footswitch_listener(self, callback) -> None:
        self.listener_callback = callback

    def ping(self) -> None:
        self.ping_count += 1

    def led_white_balance(self, red: int, green: int, blue: int) -> int:
        self.white_balance = (red, green, blue)
        return 0x08

    def led_brightness(self, brightness: int) -> int:
        self.led_brightness_values.append(brightness)
        return 0x0B

    def led_set(self, led: int, rgb: tuple[int, int, int]) -> int:
        self.led_values.append((led, rgb))
        return led

    def close(self) -> None:
        self.closed = True
        self.ser.is_open = False


class ArtemisFootswitchTests(unittest.TestCase):
    def setUp(self) -> None:
        artemis_footswitch.stop_footswitch_listener()
        FakeClient.instances = []
        # Hardware tests must not pick up the real device owner's calibration.
        from webkiosk.led_calibration import default_colors
        calibration = mock.patch("webkiosk.led_calibration.read_colors", return_value={color: dict(zip(("red", "green", "blue"), (int(color[i:i+2], 16) for i in (1, 3, 5)))) for color in default_colors()})
        palette = mock.patch("webkiosk.led_calibration.read_palette", return_value=list(default_colors()))
        palette.start()
        self.addCleanup(palette.stop)
        calibration.start()
        self.addCleanup(calibration.stop)

    def tearDown(self) -> None:
        artemis_footswitch.stop_footswitch_listener()

    @staticmethod
    def _fake_acp():
        return SimpleNamespace(AcpClient=FakeClient)

    def test_saved_colour_mix_is_applied_by_colour_not_switch(self) -> None:
        from webkiosk.led_calibration import default_colors
        colors = default_colors()
        colors['#00C46E'] = {'red': 0, 'green': 180, 'blue': 20}
        with mock.patch("webkiosk.artemis_footswitch.artemis_acp", return_value=self._fake_acp()), mock.patch("webkiosk.led_calibration.read_colors", return_value=colors):
            artemis_footswitch.set_launchpad_leds(port="/dev/test-uart")
            self.assertEqual(FakeClient.instances[0].led_values[2], (3, (0, 180, 20)))
            artemis_footswitch.set_launchpad_leds(port="/dev/test-uart", colors=['#FFFFFF'] * 5)
            self.assertEqual(FakeClient.instances[0].led_values[-5:], [(led, (255, 255, 255)) for led in range(1, 6)])

    def test_launchpad_restores_system_white_balance(self) -> None:
        with mock.patch("webkiosk.artemis_footswitch.artemis_acp", return_value=self._fake_acp()), mock.patch("webkiosk.led_calibration.read_balance", return_value={"red": 19, "green": 28, "blue": 34}):
            artemis_footswitch.set_launchpad_leds(port="/dev/test-uart")
        self.assertEqual(FakeClient.instances[0].white_balance, (19, 28, 34))

    def test_flash_excludes_subscribers_until_process_finishes(self) -> None:
        attempted = threading.Event()
        acquired = threading.Event()
        with mock.patch("webkiosk.artemis_footswitch.artemis_acp", return_value=self._fake_acp()):
            artemis_footswitch.subscribe_footswitch_events(lambda event: None, port="/dev/test-uart")
            first = FakeClient.instances[0]
            def subscribe() -> None:
                attempted.set()
                artemis_footswitch.subscribe_footswitch_events(lambda event: None, port="/dev/test-uart")
                acquired.set()
            with artemis_footswitch.firmware_flash_exclusive():
                self.assertTrue(first.closed)
                thread = threading.Thread(target=subscribe)
                thread.start()
                self.assertTrue(attempted.wait(1))
                self.assertFalse(acquired.wait(0.1))
                self.assertEqual(len(FakeClient.instances), 1)
            thread.join(1)
            self.assertTrue(acquired.is_set())
            self.assertEqual(len(FakeClient.instances), 2)

    def test_failed_close_preserves_owner_for_retry(self) -> None:
        with mock.patch("webkiosk.artemis_footswitch.artemis_acp", return_value=self._fake_acp()):
            artemis_footswitch.subscribe_footswitch_events(lambda event: None, port="/dev/test-uart")
            client = FakeClient.instances[0]
            with mock.patch.object(client, "close", side_effect=OSError("close failed")):
                with self.assertRaisesRegex(OSError, "close failed"):
                    with artemis_footswitch.firmware_flash_exclusive():
                        self.fail("flash started without exclusive access")
            self.assertIs(artemis_footswitch._footswitch_client, client)
            with artemis_footswitch.firmware_flash_exclusive():
                self.assertTrue(client.closed)

    def test_ping_reuses_the_event_listener_uart_owner(self) -> None:
        with mock.patch("webkiosk.artemis_footswitch.artemis_acp", return_value=self._fake_acp()):
            unsubscribe = artemis_footswitch.subscribe_footswitch_events(
                lambda _event: None,
                port="/dev/test-uart",
            )
            first = FakeClient.instances[0]
            result = artemis_footswitch.ping_firmware(port="/dev/test-uart")
            unsubscribe()

        self.assertEqual(len(FakeClient.instances), 1)
        self.assertEqual(first.ping_count, 1)
        self.assertEqual(result["port"], "/dev/test-uart")

    def test_restart_replaces_uart_owner_and_preserves_subscription(self) -> None:
        seen: list[dict[str, object]] = []
        with (
            mock.patch("webkiosk.artemis_footswitch.artemis_acp", return_value=self._fake_acp()),
            mock.patch(
                "webkiosk.artemis_footswitch._reset_firmware_hardware",
                return_value={"performed": True, "output": "reset ok"},
            ) as hardware_reset,
            mock.patch("webkiosk.artemis_footswitch.time.sleep") as settle,
        ):
            unsubscribe = artemis_footswitch.subscribe_footswitch_events(
                seen.append,
                port="/dev/test-uart",
            )
            first = FakeClient.instances[0]
            result = artemis_footswitch.restart_firmware_connection(
                port="/dev/test-uart",
                verify_existing=False,
            )
            replacement = FakeClient.instances[1]
            replacement.listener_callback(
                SimpleNamespace(switch=3, pressed=True, action="PRESS", line="FSW3 PRESS", timestamp=1.0)
            )
            unsubscribe()

        self.assertTrue(first.closed)
        self.assertEqual(replacement.ping_count, 1)
        self.assertEqual(seen[0]["switchId"], 3)
        self.assertTrue(result["hardwareReset"])
        hardware_reset.assert_called_once_with(None)
        settle.assert_called_once_with(artemis_footswitch.DEFAULT_ARTEMIS_RESET_SETTLE_SECONDS)

    def test_restart_skips_duplicate_reset_when_another_request_already_recovered(self) -> None:
        with (
            mock.patch("webkiosk.artemis_footswitch.artemis_acp", return_value=self._fake_acp()),
            mock.patch("webkiosk.artemis_footswitch._reset_firmware_hardware") as hardware_reset,
        ):
            artemis_footswitch.ping_firmware(port="/dev/test-uart")
            result = artemis_footswitch.restart_firmware_connection(port="/dev/test-uart")

        self.assertFalse(result["hardwareReset"])
        self.assertTrue(result["alreadyHealthy"])
        hardware_reset.assert_not_called()

    def test_launchpad_leds_use_full_rgb_semantic_colours(self) -> None:
        with mock.patch("webkiosk.artemis_footswitch.artemis_acp", return_value=self._fake_acp()):
            result = artemis_footswitch.set_launchpad_leds(
                port="/dev/test-uart",
                brightness=123,
            )

        client = FakeClient.instances[0]
        self.assertEqual(client.led_brightness_values, [123])
        self.assertEqual(client.led_values, [
            (1, (0xE6, 0x39, 0x46)),
            (2, (0xF1, 0x50, 0x25)),
            (3, (0x00, 0xC4, 0x6E)),
            (4, (0x0E, 0xA5, 0xE9)),
            (5, (0xFF, 0x00, 0xFF)),
        ])
        self.assertEqual(result["brightness"], 123)

    def test_launchpad_leds_use_persisted_device_brightness_by_default(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            state_path = Path(temp_dir) / "led-brightness.json"
            state_path.write_text(
                json.dumps({"schemaVersion": 1, "brightness": 47}),
                encoding="utf-8",
            )
            with (
                mock.patch.dict(
                    "os.environ",
                    {"LAUNCHPAD_LED_BRIGHTNESS_STATE_FILE": str(state_path)},
                    clear=True,
                ),
                mock.patch("webkiosk.artemis_footswitch.artemis_acp", return_value=self._fake_acp()),
            ):
                result = artemis_footswitch.set_launchpad_leds(port="/dev/test-uart")

        self.assertEqual(FakeClient.instances[0].led_brightness_values, [47])
        self.assertEqual(result["brightness"], 47)

    def test_device_brightness_uses_houston_data_not_global_artemis_state(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            houston_data = root / "houston" / "data"
            houston_state_path = houston_data / "state" / "device" / "led-brightness.json"
            houston_state_path.parent.mkdir(parents=True)
            houston_state_path.write_text(
                json.dumps({"schemaVersion": 1, "brightness": 0}),
                encoding="utf-8",
            )
            with mock.patch.dict(
                "os.environ",
                {
                    "HOUSTON_DATA_DIR": str(houston_data),
                    "ARTEMIS_STATE_DIR": str(root / "state"),
                },
                clear=True,
            ):
                state_path = artemis_footswitch.led_brightness_state_file()
                brightness = artemis_footswitch.device_led_brightness()

        self.assertEqual(state_path, houston_state_path)
        self.assertEqual(brightness, 0)

    def test_launchpad_environment_cannot_override_houston_brightness(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            state_path = Path(temp_dir) / "led-brightness.json"
            state_path.write_text(
                json.dumps({"schemaVersion": 1, "brightness": 19}),
                encoding="utf-8",
            )
            with (
                mock.patch.dict(
                    "os.environ",
                    {
                        "LAUNCHPAD_LED_BRIGHTNESS_STATE_FILE": str(state_path),
                        "LAUNCHPAD_LED_BRIGHTNESS": "255",
                    },
                    clear=True,
                ),
                mock.patch("webkiosk.artemis_footswitch.artemis_acp", return_value=self._fake_acp()),
            ):
                result = artemis_footswitch.set_launchpad_leds(port="/dev/test-uart")

        self.assertEqual(FakeClient.instances[0].led_brightness_values, [19])
        self.assertEqual(result["brightness"], 19)

    def test_launchpad_leds_fall_back_to_default_brightness_for_invalid_state(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            state_path = Path(temp_dir) / "led-brightness.json"
            state_path.write_text("not json", encoding="utf-8")
            with (
                mock.patch.dict(
                    "os.environ",
                    {"LAUNCHPAD_LED_BRIGHTNESS_STATE_FILE": str(state_path)},
                    clear=True,
                ),
                mock.patch("webkiosk.artemis_footswitch.artemis_acp", return_value=self._fake_acp()),
            ):
                result = artemis_footswitch.set_launchpad_leds(port="/dev/test-uart")

        self.assertEqual(FakeClient.instances[0].led_brightness_values, [179])
        self.assertEqual(result["brightness"], 179)

    def test_disabling_launchpad_leds_turns_every_switch_off(self) -> None:
        with mock.patch("webkiosk.artemis_footswitch.artemis_acp", return_value=self._fake_acp()):
            artemis_footswitch.set_launchpad_leds(enabled=False, port="/dev/test-uart")

        self.assertEqual(
            FakeClient.instances[0].led_values,
            [(led, (0, 0, 0)) for led in range(1, 6)],
        )


if __name__ == "__main__":
    unittest.main()
