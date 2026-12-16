from __future__ import annotations

import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from webkiosk.app_catalog import ApplicationSpec
from webkiosk.process_runner import launch_application, open_kiosk_url


class ProcessRunnerTests(unittest.TestCase):
    def test_graphical_third_party_app_uses_wayland_keyboard_wrapper(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            app = ApplicationSpec(
                "mixing-station", "Mixing Station", "", (("/bin/true", "argument"),),
                Path(temporary), "", "M", "#000", "#fff", native_keyboard=True,
            )
            with (
                mock.patch.dict(os.environ, {"WAYLAND_DISPLAY": "wayland-test"}),
                mock.patch("webkiosk.process_runner.subprocess.Popen") as popen,
            ):
                ok, _ = launch_application(app)

        self.assertTrue(ok)
        command = popen.call_args.args[0]
        self.assertEqual(command[0], "/bin/bash")
        self.assertEqual(Path(command[1]).name, "with_keyboard.sh")
        self.assertEqual(command[2:], ["/bin/true", "argument"])

    def test_native_link_uses_managed_kiosk_profile_and_preserves_url(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            url = "https://www.tone3000.com/tone/amp?model=42#details"
            with (
                mock.patch.dict(os.environ, {"LAUNCHPAD_HOUSTON_DATA_DIR": str(root / "data")}),
                mock.patch("webkiosk.process_runner.resolve_chromium", return_value="/usr/bin/chromium"),
                mock.patch("webkiosk.process_runner.browser_audio_env", return_value={"PULSE_SINK": "browser"}),
                mock.patch("webkiosk.process_runner.launchpad_log_dir", return_value=root / "logs"),
                mock.patch("webkiosk.process_runner.subprocess.Popen") as popen,
            ):
                popen.return_value.wait.return_value = 0  # resident browser accepted the URL
                ok, _ = open_kiosk_url(url)
            self.assertTrue(ok)
            command = popen.call_args.args[0]
            self.assertEqual(command[-1], url)
            self.assertIn("--kiosk", command)
            self.assertIn("--new-window", command)
            self.assertTrue(any(arg.startswith("--user-data-dir=") for arg in command))
            self.assertTrue(any(arg.startswith("--load-extension=") for arg in command))
            self.assertEqual(popen.call_args.kwargs["env"]["PULSE_SINK"], "browser")

    def test_native_link_reports_missing_or_failed_browser(self) -> None:
        with mock.patch("webkiosk.process_runner.resolve_chromium", return_value=None):
            self.assertFalse(open_kiosk_url("https://example.com")[0])
        with tempfile.TemporaryDirectory() as temporary:
            with (
                mock.patch("webkiosk.process_runner.resolve_chromium", return_value="/usr/bin/chromium"),
                mock.patch("webkiosk.process_runner.build_launchpad_kiosk_command", return_value=["chromium"]),
                mock.patch("webkiosk.process_runner.browser_audio_env", return_value={}),
                mock.patch("webkiosk.process_runner.launchpad_log_dir", return_value=Path(temporary)),
                mock.patch("webkiosk.process_runner.subprocess.Popen") as popen,
            ):
                popen.return_value.wait.return_value = 1
                self.assertFalse(open_kiosk_url("https://example.com")[0])
                popen.side_effect = OSError("missing executable")
                self.assertFalse(open_kiosk_url("https://example.com")[0])




    def test_houston_launch_primes_browser_loading_status_and_disables_tk(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            status_path = root / "data" / "state" / "houston" / "loading.json"
            pid_path = root / "data" / "run" / "houston" / "loading.pid"
            pid_path.parent.mkdir(parents=True)
            pid_path.write_text("1234\n", encoding="utf-8")
            app = ApplicationSpec(
                app_id="houston",
                title="Houston",
                description="",
                command_candidates=(("/bin/true",),),
                cwd=root,
                script_name="",
                icon_letter="H",
                icon_primary="#000",
                icon_accent="#fff",
            )
            process = mock.Mock(pid=1234)
            with (
                mock.patch.dict(
                    os.environ,
                    {
                        "HOUSTON_LOADING_SCREEN_STATUS_FILE": str(status_path),
                        "HOUSTON_LOADING_SCREEN_PID_FILE": str(pid_path),
                    },
                    clear=False,
                ),
                mock.patch("webkiosk.process_runner.ensure_houston_user_dirs"),
                mock.patch("webkiosk.process_runner.houston_data_dir", return_value=root / "data"),
                mock.patch("webkiosk.process_runner.houston_recordings_dir", return_value=root / "recordings"),
                mock.patch("webkiosk.process_runner.launchpad_log_dir", return_value=root / "logs"),
                mock.patch("webkiosk.process_runner.subprocess.Popen", return_value=process) as popen,
            ):
                ok, _ = launch_application(app, boot_release=True)
            payload = json.loads(status_path.read_text(encoding="utf-8"))
            pid_removed = not pid_path.exists()

        self.assertTrue(ok)
        environment = popen.call_args.kwargs["env"]
        self.assertEqual(environment["HOUSTON_BOOT_RELEASE"], "1")
        self.assertEqual(environment["HOUSTON_LOADING_SCREEN"], "0")
        self.assertEqual(environment["HOUSTON_LOADING_SCREEN_STATUS_FILE"], str(status_path))
        self.assertTrue(pid_removed)
        self.assertEqual(payload["title"], "Houston")
        self.assertEqual(payload["progress"], 0.0)
        self.assertFalse(payload["dismissed"])

    def test_groovebox_launch_uses_persistent_paths_and_crossed_codec_ports(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            app = ApplicationSpec(
                app_id="groovebox",
                title="Groovebox",
                description="",
                command_candidates=(("/bin/true",),),
                cwd=root,
                script_name="",
                icon_letter="G",
                icon_primary="#000",
                icon_accent="#fff",
            )
            process = mock.Mock(pid=1234)
            with (
                mock.patch("webkiosk.process_runner.ensure_houston_user_dirs"),
                mock.patch("webkiosk.process_runner.houston_data_dir", return_value=root / "data"),
                mock.patch("webkiosk.process_runner.launchpad_log_dir", return_value=root / "logs"),
                mock.patch("webkiosk.process_runner.subprocess.Popen", return_value=process) as popen,
            ):
                ok, _ = launch_application(app)

        self.assertTrue(ok)
        environment = popen.call_args.kwargs["env"]
        self.assertEqual(environment["GROOVEBOX_DATA_DIR"], str(root / "data/groovebox"))
        self.assertEqual(environment["GROOVEBOX_CAPTURE_PORTS"], "system:capture_2,system:capture_1")
        self.assertEqual(environment["GROOVEBOX_OUTPUT_PORTS"], "system:playback_2,system:playback_1")
        self.assertEqual(environment["GROOVEBOX_UI_KIOSK"], "1")

    def test_startup_timeout_terminates_the_application_process_group(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            exited = threading.Event()
            app = ApplicationSpec(
                app_id="timeout-test",
                title="Timeout Test",
                description="",
                command_candidates=(("/bin/sh", "-c", "trap 'exit 0' TERM INT; while :; do sleep 1; done"),),
                cwd=Path(temporary),
                script_name="",
                icon_letter="T",
                icon_primary="#000",
                icon_accent="#fff",
            )

            ok, message = launch_application(
                app,
                on_exit=lambda _returncode: exited.set(),
                ready_probe=lambda: False,
                startup_timeout_seconds=0.05,
            )

            self.assertFalse(ok)
            self.assertIn("did not start within 0.05 seconds", message)
            self.assertTrue(exited.wait(timeout=2), "Timed-out launch process was not terminated.")


if __name__ == "__main__":
    unittest.main()
