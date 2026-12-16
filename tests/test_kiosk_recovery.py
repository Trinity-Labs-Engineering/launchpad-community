from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import main as launchpad_main
from webkiosk import website_catalog as catalog


class KioskRecoveryTests(unittest.TestCase):
    def test_shutdown_browser_cleanup_is_not_a_daemon_thread(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            server = launchpad_main.LaunchpadServer(
                ('127.0.0.1', 0),
                launchpad_main.LaunchpadRequestHandler,
                static_dir=Path(temporary),
            )
            thread = Mock()
            try:
                with patch.object(launchpad_main.threading, "Thread", return_value=thread) as create_thread:
                    server.request_shutdown()
                self.assertFalse(create_thread.call_args.kwargs["daemon"])
                self.assertEqual(create_thread.call_args.kwargs["name"], "launchpad-shutdown")
                thread.start.assert_called_once_with()
            finally:
                server.server_close()

    def test_surviving_profile_processes_never_strip_kiosk_configuration(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            profile = Path(temporary)
            lock = profile / "SingletonLock"
            lock.symlink_to("artemis-123")
            with (
                patch.object(catalog, "ensure_houston_user_dirs"),
                patch.object(catalog, "chromium_profile_dir", return_value=profile),
                patch.object(catalog, "_configure_launchpad_preferences"),
                patch.object(catalog, "chromium_audio_wrapper", return_value=("apulse",)),
                patch.object(catalog, "wayland_chromium_flags", return_value=("--ozone-platform=wayland",)),
                patch.object(catalog, "audio_chromium_flags", return_value=("--alsa-output-device=launchpad_browser",)),
                patch.object(catalog, "_process_uses_chromium_profile", return_value=False) as in_use,
            ):
                cold_command = catalog.build_launchpad_kiosk_command("chromium")
                in_use.return_value = True
                lock.symlink_to("artemis-123")
                recovery_command = catalog.build_launchpad_kiosk_command("chromium")

            self.assertEqual(recovery_command, cold_command)
            self.assertIn("--kiosk", recovery_command)
            self.assertIn("--ozone-platform=wayland", recovery_command)
            self.assertIn("--alsa-output-device=launchpad_browser", recovery_command)
            self.assertIn(f"--load-extension={profile / 'LaunchpadExtension'}", recovery_command)
            self.assertEqual(recovery_command[0], "apulse")
            self.assertTrue(lock.is_symlink(), "Live profile locks must remain intact")

    def test_startup_replaces_surviving_browser_before_preparing_profile(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            calls = Mock()
            command = ["chromium", "--kiosk", "http://127.0.0.1:8764/"]
            with (
                patch.object(launchpad_main, "resolve_chromium", return_value="chromium"),
                patch.object(launchpad_main, "terminate_launchpad_browser", calls.stop),
                patch.object(launchpad_main, "build_launchpad_kiosk_command", calls.build),
                patch.object(launchpad_main, "browser_audio_env", return_value={}),
                patch.object(launchpad_main, "launchpad_log_dir", return_value=Path(temporary)),
                patch.object(launchpad_main, "append_json_log"),
                patch.object(launchpad_main.subprocess, "Popen", calls.spawn),
                patch.object(launchpad_main.threading, "Thread"),
            ):
                calls.build.return_value = command
                process = launchpad_main.launch_chromium(command[-1])

            self.assertIs(process, calls.spawn.return_value)
            self.assertEqual([call[0] for call in calls.mock_calls], ["stop", "build", "spawn"])
            self.assertEqual(calls.spawn.call_args.args[0], command)


if __name__ == "__main__":
    unittest.main()
