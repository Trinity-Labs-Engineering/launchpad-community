from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

from webkiosk import artemis_footswitch, midi_navigation
from tests.test_artemis_footswitch import FakeClient


class MidiClient(FakeClient):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.midi_callback = None
        self.midi_listener_count = 0
        self.receive_modes = []

    def start_midi_listener(self, callback):
        self.midi_callback = callback
        self.midi_listener_count += 1

    def set_midi_receive_mode(self, mode):
        self.receive_modes.append(mode)


def program_event(program: int, channel: int = 1):
    return SimpleNamespace(
        kind="ProgramChange", fields={"program": program, "ch": channel},
        data=(0xC0 | (channel - 1), program), timestamp=12.5,
    )


class MidiNavigationTests(unittest.TestCase):
    def setUp(self):
        artemis_footswitch.stop_footswitch_listener()
        MidiClient.instances = []
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.environment = mock.patch.dict(os.environ, {
            "LAUNCHPAD_HOUSTON_DATA_DIR": str(self.root / "houston"),
            "LAUNCHPAD_STATE_DIR": str(self.root / "launchpad"),
        })
        self.environment.start()
        self.addCleanup(self.environment.stop)
        self.addCleanup(artemis_footswitch.stop_footswitch_listener)

    def save_settings(self, payload):
        path = self.root / "houston" / "objects" / "midi-in-state.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"payload": payload}), encoding="utf-8")

    def test_defaults_route_only_houston_footswitch_pcs(self):
        router = midi_navigation.MidiFootswitchRouter()
        self.assertTrue(midi_navigation.midi_map_path().is_file())
        for program in range(128):
            event = router.footswitch_event(program_event(program))
            if 6 <= program <= 15:
                self.assertEqual(event.switch, (program - 6) % 5 + 1)
                self.assertEqual(event.pressed, program < 11)
            else:
                self.assertIsNone(event)
        self.assertIsNone(router.footswitch_event(program_event(6, channel=2)))

    def test_own_map_is_seeded_from_houston_but_preserves_subsequent_edits(self):
        source = self.root / "houston" / "midi" / "map.md"
        source.parent.mkdir(parents=True)
        source.write_text("0: Toggle Tuner\n42: FS1 Press\n43: FS1 Release\n1,0: Load Preset: Clean\n", encoding="utf-8")
        self.assertEqual([entry.program for entry in midi_navigation.load_midi_map()], [42, 43])
        own_map = midi_navigation.midi_map_path()
        own_map.write_text("78: FS5 Press\n79: FS5 Release\n", encoding="utf-8")
        router = midi_navigation.MidiFootswitchRouter()
        self.assertEqual(router.footswitch_event(program_event(78)).switch, 5)
        self.assertFalse(router.footswitch_event(program_event(79)).pressed)
        self.assertIsNone(router.footswitch_event(program_event(42)))
        self.assertIn("42: FS1 Press", source.read_text(encoding="utf-8"))

    def test_map_ignores_invalid_and_non_footswitch_actions(self):
        entries = midi_navigation.parse_midi_map(
            "# Receive map\n6: FS1 Press\n6: FS2 Press\n999: FS2 Press\n"
            "7: FS6 Press\n8: Toggle Tuner\n9,1: FS3 Press\n10: FS5 Release\n"
        )
        self.assertEqual([(entry.program, entry.switch, entry.pressed) for entry in entries], [(6, 1, True), (10, 5, False)])

    def test_empty_persisted_map_disables_midi_actions(self):
        midi_navigation.load_midi_map()
        midi_navigation.midi_map_path().write_text("", encoding="utf-8")
        self.assertIsNone(midi_navigation.MidiFootswitchRouter().footswitch_event(program_event(6)))

    def test_persisted_input_channel_and_off_mode_are_respected(self):
        self.save_settings({"channel": 16, "mode": "receive"})
        router = midi_navigation.MidiFootswitchRouter()
        self.assertEqual(router.mode, "receive")
        self.assertIsNone(router.footswitch_event(program_event(6)))
        self.assertTrue(router.footswitch_event(program_event(6, channel=16)).pressed)
        self.save_settings({"channel": 16, "mode": "off"})
        self.assertIsNone(midi_navigation.MidiFootswitchRouter().footswitch_event(program_event(6, channel=16)))

    def test_invalid_settings_and_unwritable_map_keep_safe_defaults(self):
        self.save_settings({"channel": True, "mode": "anything"})
        with mock.patch.object(Path, "mkdir", side_effect=PermissionError("read-only")):
            with self.assertLogs("webkiosk.midi_navigation", level="WARNING"):
                router = midi_navigation.MidiFootswitchRouter()
        self.assertEqual((router.channel, router.mode), (1, "thru"))
        self.assertEqual(router.footswitch_event(program_event(6)).switch, 1)

    def test_other_midi_messages_and_malformed_input_do_not_navigate(self):
        router = midi_navigation.MidiFootswitchRouter()
        for event in (
            SimpleNamespace(kind="CC", fields={"ch": 1, "cc": 6, "value": 127}, data=(0xB0, 6, 127)),
            SimpleNamespace(kind="NoteOn", fields={"ch": 1, "note": 6}, data=(0x90, 6, 127)),
            SimpleNamespace(kind="RAW", data=(0xF8,)),
            SimpleNamespace(kind="ProgramChange", fields={"ch": 1, "program": "6"}),
            SimpleNamespace(kind="ProgramChange", fields={"ch": 1, "program": 6}, data=(0xB0, 6)),
            SimpleNamespace(kind="ProgramChange", fields=None, data=None),
        ):
            self.assertIsNone(router.footswitch_event(event))

    def test_decoded_and_raw_program_events_have_the_same_navigation(self):
        router = midi_navigation.MidiFootswitchRouter()
        decoded = SimpleNamespace(kind="ProgramChange", fields={"ch": 1, "program": 9})
        raw = SimpleNamespace(kind="RAW", data=bytes((0xC0, 9)))
        self.assertEqual(router.footswitch_event(decoded).switch, 4)
        self.assertEqual(router.footswitch_event(raw).switch, 4)

    def test_midi_and_physical_events_share_one_uart_and_sequence(self):
        first_events, second_events = [], []
        with mock.patch.object(artemis_footswitch, "artemis_acp", return_value=SimpleNamespace(AcpClient=MidiClient)):
            first_unsubscribe = artemis_footswitch.subscribe_footswitch_events(first_events.append, port="/dev/test")
            second_unsubscribe = artemis_footswitch.subscribe_footswitch_events(second_events.append, port="/dev/test")
            client = MidiClient.instances[0]
            client.midi_callback(program_event(9))
            client.listener_callback(SimpleNamespace(switch=2, pressed=True, timestamp=13.0))
            client.midi_callback(program_event(14))
            first_unsubscribe()
            client.midi_callback(program_event(6))
            second_unsubscribe()
        self.assertEqual(len(MidiClient.instances), 1)
        self.assertEqual(client.midi_listener_count, 1)
        self.assertEqual(client.receive_modes, ["thru"])
        self.assertEqual([(event["switchId"], event["pressed"]) for event in first_events], [(4, True), (2, True), (4, False)])
        self.assertEqual([event["source"] for event in first_events], ["midi", "firmware", "midi"])
        self.assertEqual(len(second_events), 4)
        self.assertEqual([event["sequence"] - first_events[0]["sequence"] for event in first_events], [0, 1, 2])

    def test_recovery_reattaches_midi_and_handoff_stops_it(self):
        seen = []
        self.save_settings({"channel": 3, "mode": "receive"})
        with (
            mock.patch.object(artemis_footswitch, "artemis_acp", return_value=SimpleNamespace(AcpClient=MidiClient)),
            mock.patch.object(artemis_footswitch, "_reset_firmware_hardware", return_value={"performed": False}),
        ):
            artemis_footswitch.subscribe_footswitch_events(seen.append, port="/dev/test")
            first = MidiClient.instances[0]
            artemis_footswitch.restart_firmware_connection(port="/dev/test", verify_existing=False)
            replacement = MidiClient.instances[1]
            replacement.midi_callback(program_event(10, channel=3))
            artemis_footswitch.stop_footswitch_listener()
            replacement.midi_callback(program_event(9, channel=3))
        self.assertTrue(first.closed)
        self.assertTrue(replacement.closed)
        self.assertEqual(replacement.receive_modes, ["receive"])
        self.assertEqual([(event["switchId"], event["pressed"]) for event in seen], [(5, True)])


if __name__ == "__main__":
    unittest.main()
