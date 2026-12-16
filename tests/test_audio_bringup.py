from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from webkiosk import audio_bringup
from webkiosk import website_catalog


class AudioBringupTests(unittest.TestCase):
    def test_background_startup_waits_for_managed_jack_without_launching_it(self):
        expected = audio_bringup.AudioStageResult(True, 'jack', 'ready')
        with (
            mock.patch.dict(os.environ, {'ARTEMIS_JACK_SERVICE_MANAGED': '1', 'LAUNCHPAD_JACK_AUDIO': '1'}),
            mock.patch.object(audio_bringup, 'jack_server_running', side_effect=[False, True]) as probe,
            mock.patch.object(audio_bringup.time, 'sleep') as sleep,
            mock.patch.object(audio_bringup, 'ensure_jack_server', return_value=expected) as ensure,
        ):
            self.assertIs(audio_bringup.ensure_startup_jack_server(), expected)
        self.assertEqual(probe.call_count, 2)
        sleep.assert_called_once()
        ensure.assert_called_once()

    def test_background_startup_wait_is_bounded_when_audio_never_arrives(self):
        with (
            mock.patch.dict(os.environ, {'ARTEMIS_JACK_SERVICE_MANAGED': '1', 'LAUNCHPAD_JACK_AUDIO': '1',
                                         'LAUNCHPAD_JACK_STARTUP_WAIT_SECONDS': '1'}),
            mock.patch.object(audio_bringup, 'jack_server_running', return_value=False),
            mock.patch.object(audio_bringup.time, 'monotonic', side_effect=[0, 2]),
            mock.patch.object(audio_bringup.time, 'sleep') as sleep,
            mock.patch.object(audio_bringup, 'ensure_jack_server', return_value='unavailable'),
        ):
            self.assertEqual(audio_bringup.ensure_startup_jack_server(), 'unavailable')
        sleep.assert_not_called()

    def test_launchpad_mono_firmware_route_uses_both_pair_anchors_and_mixed_outputs(self) -> None:
        acp = mock.Mock()
        acp.FEATURE_VIRTUAL_PLACEMENT = 0x0200
        acp.build_route_iov.return_value = 0x55
        client_context = mock.MagicMock()
        client = client_context.__enter__.return_value
        client.get_caps.return_value = {"feature_bits": 0}
        client.mixer_set.return_value = 0
        client.route_set.return_value = (0x55, 242, 0xC0)
        with mock.patch.dict("os.environ", {}, clear=True):
            with (
                mock.patch("webkiosk.audio_bringup.artemis_acp", return_value=acp),
                mock.patch("webkiosk.audio_bringup.artemis_fw_root", return_value=Path("/firmware")),
                mock.patch("webkiosk.audio_bringup.firmware_client", return_value=client_context),
                mock.patch("webkiosk.audio_bringup.append_json_log"),
            ):
                result = audio_bringup.apply_launchpad_firmware_audio_route()

        self.assertTrue(result.ok)
        client.route_set.assert_called_once_with(0x55, 242, 0xC0)
        acp.build_route_iov.assert_called_once_with(
            None,
            input_a="A",
            input_b="B",
            left="MIX",
            right="MIX",
            v2_bypass=False,
            v1_bypass=False,
        )

    def test_launchpad_stereo_firmware_route_keeps_bus_a_left_and_bus_b_right(self) -> None:
        acp = mock.Mock()
        acp.FEATURE_VIRTUAL_PLACEMENT = 0x0200
        acp.build_route_iov.return_value = 0x50
        client_context = mock.MagicMock()
        client = client_context.__enter__.return_value
        client.get_caps.return_value = {"feature_bits": 0}
        client.mixer_set.return_value = 0
        client.route_set.return_value = (0x50, 242, 0xC0)
        with mock.patch.dict("os.environ", {}, clear=True):
            with (
                mock.patch("webkiosk.audio_bringup.artemis_acp", return_value=acp),
                mock.patch("webkiosk.audio_bringup.artemis_fw_root", return_value=Path("/firmware")),
                mock.patch("webkiosk.audio_bringup.firmware_client", return_value=client_context),
                mock.patch("webkiosk.audio_bringup.append_json_log"),
            ):
                result = audio_bringup.apply_launchpad_firmware_audio_route("stereo")

        self.assertTrue(result.ok)
        client.route_set.assert_called_once_with(0x50, 242, 0xC0)
        acp.build_route_iov.assert_called_once_with(
            None,
            input_a="A",
            input_b="B",
            left="BUSA",
            right="BUSB",
            v2_bypass=False,
            v1_bypass=False,
        )

    def test_launchpad_rev_e_route_uses_virtual_placement_not_legacy_anchor_bits(self) -> None:
        acp = mock.Mock()
        acp.FEATURE_VIRTUAL_PLACEMENT = 0x0200
        acp.build_route_iov.return_value = 0x5F
        client_context = mock.MagicMock()
        client = client_context.__enter__.return_value
        client.get_caps.return_value = {"feature_bits": 0}
        client.mixer_set.return_value = 0
        client.get_caps.return_value = {"feature_bits": 0x07BF}
        client.route_set.return_value = (0x5F, 242, 0xC0)
        client.virtual_route_set.return_value = (1, 4)
        client.virtual_route_get.return_value = (1, 4)
        with mock.patch.dict("os.environ", {}, clear=True):
            with (
                mock.patch("webkiosk.audio_bringup.artemis_acp", return_value=acp),
                mock.patch("webkiosk.audio_bringup.artemis_fw_root", return_value=Path("/firmware")),
                mock.patch("webkiosk.audio_bringup.firmware_client", return_value=client_context),
                mock.patch("webkiosk.audio_bringup.append_json_log"),
            ):
                result = audio_bringup.apply_launchpad_firmware_audio_route("mono")

        self.assertTrue(result.ok)
        client.route_set.assert_called_once_with(0x5F, 242, 0xC0)
        client.virtual_route_set.assert_called_once_with("A_PRE", "B_PRE")
        client.virtual_route_get.assert_called_once_with()
        client.mixer_set.assert_called_once()
        acp.build_route_iov.assert_called_once_with(
            None,
            input_a="A",
            input_b="B",
            left="MIX",
            right="MIX",
            v2_bypass=True,
            v1_bypass=True,
        )
        self.assertIn("virtual=A_PRE/B_PRE", result.detail)

    def test_rev_e_readback_mismatch_is_reported_and_does_not_restore_volume(self) -> None:
        acp = mock.Mock(FEATURE_VIRTUAL_PLACEMENT=0x0200)
        acp.build_route_iov.return_value = 0x5A
        client_context = mock.MagicMock()
        client = client_context.__enter__.return_value
        client.get_caps.return_value = {"feature_bits": 0x0200}
        client.route_set.return_value = (0x5A, 242, 0xC0)
        client.virtual_route_set.return_value = (1, 4)
        client.virtual_route_get.return_value = (0, 0)
        with (mock.patch.dict(os.environ, {}, clear=True),
              mock.patch("webkiosk.audio_bringup.artemis_acp", return_value=acp),
              mock.patch("webkiosk.audio_bringup.firmware_client", return_value=client_context),
              mock.patch("webkiosk.audio_bringup.append_json_log")):
            result = audio_bringup.apply_launchpad_firmware_audio_route("stereo")
        self.assertFalse(result.ok)
        self.assertIn("activeVirtual", result.detail)
        client.mixer_set.assert_not_called()

    def test_capability_failure_never_sends_legacy_route(self) -> None:
        acp = mock.Mock()
        client = mock.Mock()
        client.get_caps.side_effect = RuntimeError("UART timeout")
        with self.assertRaisesRegex(RuntimeError, "UART timeout"):
            audio_bringup._firmware_supports_rev_e_virtual_placement(client, acp)
        client.route_set.assert_not_called()

    def test_route_reapplies_saved_volume_and_mute_after_handoff(self) -> None:
        route = audio_bringup.AudioStageResult(True, "firmware-route", "ready")
        with (mock.patch.dict(os.environ, {}, clear=True),
              mock.patch.object(audio_bringup, "_write_launchpad_firmware_audio_route", return_value=route),
              mock.patch.object(audio_bringup, "_volume_percent", 37),
              mock.patch.object(audio_bringup, "_volume_muted", True),
              mock.patch.object(audio_bringup, "_write_firmware_master_volume", return_value=audio_bringup.AudioVolumeResult(True, "ready")) as write):
            result = audio_bringup.apply_launchpad_firmware_audio_route("stereo")
        self.assertTrue(result.ok)
        write.assert_called_once_with(37, True)

    def test_launchpad_firmware_route_rejects_canonicalized_acknowledgement(self) -> None:
        acp = mock.Mock()
        acp.FEATURE_VIRTUAL_PLACEMENT = 0x0200
        acp.build_route_iov.return_value = 0x55
        client_context = mock.MagicMock()
        client = client_context.__enter__.return_value
        client.get_caps.return_value = {"feature_bits": 0}
        client.mixer_set.return_value = 0
        client.route_set.return_value = (0x5F, 242, 0xC0)
        with mock.patch.dict("os.environ", {}, clear=True):
            with (
                mock.patch("webkiosk.audio_bringup.artemis_acp", return_value=acp),
                mock.patch("webkiosk.audio_bringup.artemis_fw_root", return_value=Path("/firmware")),
                mock.patch("webkiosk.audio_bringup.firmware_client", return_value=client_context),
                mock.patch("webkiosk.audio_bringup.append_json_log"),
            ):
                result = audio_bringup.apply_launchpad_firmware_audio_route()

        self.assertFalse(result.ok)
        self.assertIn("canonicalized", result.message)

    def test_firmware_route_failure_hardware_recovers_and_restores_route_and_volume(self) -> None:
        acp = mock.Mock()
        acp.FEATURE_VIRTUAL_PLACEMENT = 0x0200
        acp.build_route_iov.return_value = 0x55
        client_context = mock.MagicMock()
        client = client_context.__enter__.return_value
        client.get_caps.return_value = {"feature_bits": 0}
        client.mixer_set.return_value = 0
        client.route_set.side_effect = [RuntimeError("no ACP response"), (0x55, 242, 0xC0)]
        client.mixer_set.return_value = 0
        with mock.patch.dict("os.environ", {}, clear=True):
            with (
                mock.patch("webkiosk.audio_bringup.artemis_acp", return_value=acp),
                mock.patch("webkiosk.audio_bringup.artemis_fw_root", return_value=Path("/firmware")),
                mock.patch("webkiosk.audio_bringup.firmware_client", return_value=client_context),
                mock.patch(
                    "webkiosk.audio_bringup.restart_firmware_connection",
                    return_value={"hardwareReset": True, "alreadyHealthy": False},
                ) as restart,
                mock.patch("webkiosk.audio_bringup.append_json_log"),
            ):
                result = audio_bringup.apply_launchpad_firmware_audio_route("mono")

        self.assertTrue(result.ok)
        self.assertEqual(client.route_set.call_count, 2)
        client.mixer_set.assert_called_once()
        restart.assert_called_once()

    def test_firmware_volume_failure_recovers_uart_and_restores_route_before_retry(self) -> None:
        acp = mock.Mock()
        acp.FEATURE_VIRTUAL_PLACEMENT = 0x0200
        acp.build_route_iov.return_value = 0x55
        client_context = mock.MagicMock()
        client = client_context.__enter__.return_value
        client.get_caps.return_value = {"feature_bits": 0}
        client.mixer_set.return_value = 0
        client.route_set.return_value = (0x55, 242, 0xC0)
        client.mixer_set.side_effect = [RuntimeError("no ACP response"), 0]
        with mock.patch.dict("os.environ", {}, clear=True):
            with (
                mock.patch("webkiosk.audio_bringup.artemis_acp", return_value=acp),
                mock.patch("webkiosk.audio_bringup.artemis_fw_root", return_value=Path("/firmware")),
                mock.patch("webkiosk.audio_bringup.firmware_client", return_value=client_context),
                mock.patch(
                    "webkiosk.audio_bringup.restart_firmware_connection",
                    return_value={"hardwareReset": True, "alreadyHealthy": False},
                ) as restart,
                mock.patch("webkiosk.audio_bringup.append_json_log"),
            ):
                result = audio_bringup.set_master_volume(volume=37, muted=False)

        self.assertTrue(result.ok)
        self.assertEqual(result.volume, 37)
        client.route_set.assert_called_once_with(0x55, 242, 0xC0)
        self.assertEqual(client.mixer_set.call_count, 2)
        restart.assert_called_once()

    def test_firmware_recovery_restores_launchpad_led_legend(self) -> None:
        acp = mock.Mock()
        acp.FEATURE_VIRTUAL_PLACEMENT = 0x0200
        acp.build_route_iov.return_value = 0x55
        client_context = mock.MagicMock()
        client = client_context.__enter__.return_value
        client.get_caps.return_value = {"feature_bits": 0}
        client.mixer_set.return_value = 0
        client.route_set.return_value = (0x55, 242, 0xC0)
        client.mixer_set.return_value = 0
        with mock.patch.dict("os.environ", {}, clear=True):
            with (
                mock.patch("webkiosk.audio_bringup.artemis_acp", return_value=acp),
                mock.patch("webkiosk.audio_bringup.artemis_fw_root", return_value=Path("/firmware")),
                mock.patch("webkiosk.audio_bringup.firmware_client", return_value=client_context),
                mock.patch(
                    "webkiosk.audio_bringup.restart_firmware_connection",
                    return_value={"hardwareReset": True, "alreadyHealthy": False},
                ),
                mock.patch(
                    "webkiosk.audio_bringup.set_launchpad_leds",
                    return_value={"brightness": 255, "leds": []},
                ) as set_leds,
                mock.patch("webkiosk.audio_bringup.append_json_log"),
            ):
                result = audio_bringup.recover_launchpad_firmware_state(reason="test")

        self.assertTrue(result.ok)
        self.assertTrue(result.leds.ok)
        set_leds.assert_called_once_with(
            enabled=True,
            fw_root=Path("/firmware"),
            port="/dev/ttyAMA0",
            baudrate=460800,
            timeout=0.25,
            retries=2,
        )

    def test_audio_mode_is_persisted_only_after_firmware_route_succeeds(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            settings_path = Path(temp_dir) / "settings.json"
            with mock.patch.dict(
                "os.environ",
                {"LAUNCHPAD_SETTINGS_FILE": str(settings_path)},
                clear=True,
            ):
                with (
                    mock.patch(
                        "webkiosk.audio_bringup.apply_launchpad_firmware_audio_route",
                        return_value=audio_bringup.AudioStageResult(True, "firmware-route", "ready"),
                    ) as apply_route,
                    mock.patch("webkiosk.audio_bringup.append_json_log"),
                ):
                    result = audio_bringup.set_webkiosk_audio_mode("stereo")
                    loaded = audio_bringup.get_webkiosk_audio_mode()

        self.assertTrue(result.ok)
        self.assertEqual(result.mode, "stereo")
        self.assertEqual(loaded, "stereo")
        apply_route.assert_called_once_with("stereo")

    def test_browser_alsa_config_maps_logical_stereo_to_crossed_codec_channels(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            config_path = Path(temp_dir) / "asoundrc-launchpad"
            with mock.patch.dict(
                "os.environ",
                {"LAUNCHPAD_BROWSER_ALSA_CONFIG": str(config_path)},
                clear=True,
            ):
                with mock.patch("webkiosk.audio_bringup.append_json_log"):
                    configured = audio_bringup.configure_browser_alsa_jack()
                    environment = audio_bringup.browser_audio_env()
                content = config_path.read_text(encoding="utf-8")

        self.assertEqual(configured, config_path)
        self.assertIn("0 system:playback_2", content)
        self.assertIn("1 system:playback_1", content)
        self.assertIn("0 system:capture_2", content)
        self.assertIn("1 system:capture_2", content)
        self.assertNotIn("ttable", content)
        self.assertEqual(environment["APULSE_PLAYBACK_DEVICE"], "launchpad_browser")
        self.assertEqual(environment["APULSE_CAPTURE_DEVICE"], "launchpad_browser")
        self.assertEqual(environment["ALSA_CONFIG_PATH"], str(config_path))

    @unittest.skipUnless(shutil.which("aplay") and shutil.which("jack_lsp"), "ALSA/JACK tools unavailable")
    def test_browser_pcm_negotiates_a_stereo_browser_stream(self) -> None:
        probe_environment = dict(os.environ)
        probe_environment["JACK_NO_START_SERVER"] = "1"
        jack = subprocess.run(
            ["jack_lsp"],
            check=False,
            capture_output=True,
            text=True,
            env=probe_environment,
        )
        if jack.returncode != 0:
            self.skipTest("JACK server unavailable")

        with tempfile.TemporaryDirectory() as temp_dir:
            config_path = Path(temp_dir) / "asoundrc-launchpad"
            with (
                mock.patch.dict(
                    "os.environ",
                    {"LAUNCHPAD_BROWSER_ALSA_CONFIG": str(config_path)},
                    clear=True,
                ),
                mock.patch("webkiosk.audio_bringup.append_json_log"),
            ):
                audio_bringup.configure_browser_alsa_jack()

            environment = dict(os.environ)
            environment["ALSA_CONFIG_PATH"] = str(config_path)
            environment["JACK_NO_START_SERVER"] = "1"
            playback = subprocess.run(
                [
                    "aplay",
                    "-q",
                    "-D",
                    "launchpad_browser",
                    "-t",
                    "raw",
                    "-f",
                    "S16_LE",
                    "-r",
                    "48000",
                    "-c",
                    "2",
                    "-d",
                    "1",
                    "/dev/zero",
                ],
                check=False,
                capture_output=True,
                text=True,
                env=environment,
            )

        self.assertEqual(playback.returncode, 0, playback.stderr or playback.stdout)

    def test_chromium_defaults_to_stable_browser_pcm(self) -> None:
        with mock.patch.dict("os.environ", {}, clear=True):
            flags = website_catalog.audio_chromium_flags()

        self.assertIn("--alsa-output-device=launchpad_browser", flags)
        self.assertIn("--alsa-input-device=launchpad_browser", flags)

    def test_jack_client_probes_cannot_autostart_a_server(self) -> None:
        completed = audio_bringup.subprocess.CompletedProcess(["jack_lsp"], 0, stdout="", stderr="")
        with mock.patch("webkiosk.audio_bringup.subprocess.run", return_value=completed) as run:
            audio_bringup._run(["jack_lsp"])

        self.assertEqual(run.call_args.kwargs["env"]["JACK_NO_START_SERVER"], "1")

    def test_managed_profile_reads_fixed_values_without_buffer_mutation(self) -> None:
        with mock.patch.dict("os.environ", {}, clear=True):
            with (
                mock.patch(
                    "webkiosk.audio_buffer.jack_runtime_value",
                    side_effect=lambda tool: {"jack_samplerate": 48000, "jack_bufsize": 32}[tool],
                ),
                mock.patch(
                    "webkiosk.audio_bringup._jack_process_arguments",
                    return_value=["jackd", "-R", "-P", "80", "-d", "alsa", "-p", "32", "-n", "2"],
                ),
            ):
                ok, detail = audio_bringup._managed_jack_profile_status()

        self.assertTrue(ok)
        self.assertIn("frames=32/32", detail)

    def test_developer_profile_defaults_to_fixed_production_shape(self) -> None:
        with mock.patch.dict("os.environ", {}, clear=True):
            with mock.patch("webkiosk.audio_bringup._pcm3060_card_line", return_value=""):
                args = audio_bringup._jack_profile_args()

        self.assertEqual(args[:6], ["jackd", "-R", "-P", "80", "-d", "alsa"])
        self.assertEqual(args[-6:], ["-r", "48000", "-p", "32", "-n", "2"])

    def test_managed_server_profile_is_read_only_and_must_match(self) -> None:
        with mock.patch.dict("os.environ", {"ARTEMIS_JACK_SERVICE_MANAGED": "1"}, clear=True):
            with (
                mock.patch("webkiosk.audio_bringup.jack_server_running", return_value=True),
                mock.patch(
                    "webkiosk.audio_bringup._managed_jack_profile_status",
                    return_value=(False, "rate=48000/48000, frames=128/32"),
                ),
                mock.patch("webkiosk.audio_bringup.append_json_log"),
                mock.patch("webkiosk.audio_bringup.subprocess.Popen") as popen,
            ):
                result = audio_bringup.ensure_jack_server()

        self.assertFalse(result.ok)
        self.assertIn("does not match", result.message)
        popen.assert_not_called()

    def test_missing_managed_server_is_never_replaced(self) -> None:
        with mock.patch.dict(
            "os.environ",
            {
                "ARTEMIS_JACK_SERVICE_MANAGED": "1",
                "LAUNCHPAD_ALLOW_JACK_AUTOSTART": "1",
            },
            clear=True,
        ):
            with (
                mock.patch("webkiosk.audio_bringup.jack_server_running", return_value=False),
                mock.patch("webkiosk.audio_bringup.append_json_log"),
                mock.patch("webkiosk.audio_bringup.subprocess.Popen") as popen,
            ):
                result = audio_bringup.ensure_jack_server()

        self.assertFalse(result.ok)
        self.assertIn("artemis-jack.service", result.detail)
        popen.assert_not_called()

    def test_unmanaged_server_autostart_requires_explicit_opt_in(self) -> None:
        with mock.patch.dict("os.environ", {}, clear=True):
            with (
                mock.patch("webkiosk.audio_bringup.jack_server_running", return_value=False),
                mock.patch("webkiosk.audio_bringup.append_json_log"),
                mock.patch("webkiosk.audio_bringup.subprocess.Popen") as popen,
            ):
                result = audio_bringup.ensure_jack_server()

        self.assertFalse(result.ok)
        self.assertIn("ALLOW_JACK_AUTOSTART", result.detail)
        popen.assert_not_called()

    def test_explicit_developer_autostart_launches_jack_without_resize(self) -> None:
        process = mock.Mock()
        process.poll.return_value = None
        with tempfile.TemporaryDirectory() as temp_dir:
            with mock.patch.dict(
                "os.environ",
                {"LAUNCHPAD_ALLOW_JACK_AUTOSTART": "1"},
                clear=True,
            ):
                with (
                    mock.patch(
                        "webkiosk.audio_bringup.jack_server_running",
                        side_effect=[False, True],
                    ),
                    mock.patch("webkiosk.audio_bringup._jack_tool", return_value="/usr/bin/jackd"),
                    mock.patch(
                        "webkiosk.audio_bringup._jack_profile_args",
                        return_value=["jackd", "-R", "-P", "80"],
                    ),
                    mock.patch("webkiosk.audio_bringup._log_dir", return_value=Path(temp_dir)),
                    mock.patch("webkiosk.audio_bringup.append_json_log"),
                    mock.patch("webkiosk.audio_bringup.subprocess.Popen", return_value=process) as popen,
                ):
                    result = audio_bringup.ensure_jack_server()

        self.assertTrue(result.ok)
        popen.assert_called_once()


if __name__ == "__main__":
    unittest.main()
