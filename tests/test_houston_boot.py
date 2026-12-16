from __future__ import annotations

import json
import os
import tempfile
import threading
import unittest
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from unittest.mock import Mock, patch

import main as launchpad_main
from webkiosk import settings


class HoustonBootSettingsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.settings_path = Path(self.temporary.name) / "settings.json"
        self.environment = patch.dict(os.environ, {"LAUNCHPAD_SETTINGS_FILE": str(self.settings_path)})
        self.environment.start()

    def tearDown(self) -> None:
        self.environment.stop()
        self.temporary.cleanup()

    def test_default_launch_and_explicit_setting_only_attempt_once(self) -> None:
        with patch.object(settings, "_current_boot_id", return_value="boot-one"):
            self.assertTrue(settings.load_houston_launch_at_boot())
            self.assertTrue(settings.claim_houston_boot_launch())
            self.assertFalse(settings.claim_houston_boot_launch())
            settings.save_houston_launch_at_boot(True)
            self.assertTrue(settings.load_houston_launch_at_boot())
            self.assertFalse(settings.claim_houston_boot_launch())

        with patch.object(settings, "_current_boot_id", return_value="boot-two"):
            self.assertTrue(settings.claim_houston_boot_launch())
            self.assertFalse(settings.claim_houston_boot_launch())

        with patch.object(settings, "_current_boot_id", return_value="boot-three"):
            settings.save_houston_launch_at_boot(False)
            self.assertFalse(settings.claim_houston_boot_launch())

    def test_boot_setting_api_validates_and_persists_toggle(self) -> None:
        server = launchpad_main.LaunchpadServer(
            ("127.0.0.1", 0), launchpad_main.LaunchpadRequestHandler, static_dir=Path(self.temporary.name)
        )
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        url = f"http://127.0.0.1:{server.server_port}/api/apps/houston/launch-at-boot"

        def post(body: dict[str, object], *, origin: str = "") -> tuple[int, dict[str, object]]:
            headers = {"Content-Type": "application/json"}
            if origin:
                headers["Origin"] = origin
            request = Request(url, data=json.dumps(body).encode(), headers=headers, method="POST")
            try:
                response = urlopen(request, timeout=3)
            except HTTPError as exc:
                return exc.code, json.loads(exc.read())
            with response:
                return response.status, json.loads(response.read())

        try:
            with patch.object(settings, "_current_boot_id", return_value="boot-one"):
                status, payload = post({"enabled": True})
                self.assertEqual(status, 200)
                self.assertTrue(payload["enabled"])
                self.assertTrue(settings.load_houston_launch_at_boot())
                with urlopen(f"http://127.0.0.1:{server.server_port}/api/catalog", timeout=3) as response:
                    self.assertTrue(json.load(response)["houstonLaunchAtBoot"])
                self.assertFalse(settings.claim_houston_boot_launch())
                self.assertEqual(post({"enabled": "true"})[0], 400)
                self.assertEqual(post({"enabled": False}, origin="http://other.example")[0], 403)
                self.assertTrue(settings.load_houston_launch_at_boot())
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

    def test_houston_owns_firmware_until_return_to_launchpad(self) -> None:
        ui_ready = threading.Event()
        server = SimpleNamespace(
            update_manager=SimpleNamespace(snapshot=Mock(return_value={"release": {"detected": True}})),
            ui_ready=ui_ready,
            ui_ready_lock=threading.Lock(),
            houston_boot_active=False,
            houston_exited=threading.Event(),
            shutdown_requested=threading.Event(),
            server_address=("127.0.0.1", 0),
            server_port=8764,
            start_firmware_heartbeat=Mock(),
        )
        called = threading.Event()

        def fake_urlopen(request: Request, *, timeout: float) -> BytesIO:
            self.assertEqual(request.full_url, "http://127.0.0.1:8764/api/apps/houston/launch")
            called.set()
            return BytesIO(b'{"ok": true, "message": "Houston started successfully."}')

        with (
            patch.object(launchpad_main, "claim_houston_boot_launch", return_value=True),
            patch.object(launchpad_main, "urlopen", side_effect=fake_urlopen),
            patch.object(launchpad_main, "append_json_log"),
            patch.object(launchpad_main, "startup_span"),
            patch.object(launchpad_main, "ensure_startup_jack_server") as jack,
            patch.object(launchpad_main, "start_initial_audio_bringup") as launchpad_audio,
        ):
            worker = threading.Thread(target=launchpad_main.start_boot_session, args=(server,), kwargs={"kiosk": True})
            worker.start()
            try:
                self.assertTrue(called.wait(timeout=2))
                server.update_manager.snapshot.assert_called_once_with(houston_boot=True)
                self.assertTrue(server.houston_boot_release)
                jack.assert_called_once_with()
                server.start_firmware_heartbeat.assert_not_called()
                launchpad_audio.assert_not_called()
            finally:
                server.houston_exited.set()
                worker.join(timeout=2)

        self.assertFalse(worker.is_alive())
        server.start_firmware_heartbeat.assert_called_once_with(bootstrap=False)
        launchpad_audio.assert_called_once_with()

    def test_firmware_update_keeps_launchpad_in_front(self) -> None:
        for update in ({"firmware": {"required": True}}, {"firmware": {"active": True}}):
            with (self.subTest(update=update),
                  patch.object(launchpad_main, "claim_houston_boot_launch", return_value=True),
                  patch.object(launchpad_main, "ensure_startup_jack_server") as jack):
                server = SimpleNamespace(update_manager=Mock(), houston_boot_active=False)
                server.update_manager.snapshot.return_value = update
                server.shutdown_requested = threading.Event()
                self.assertFalse(launchpad_main.run_houston_boot_session(server))
                jack.assert_not_called()

    def test_launchpad_boot_keeps_its_firmware_bootstrap(self) -> None:
        server = SimpleNamespace(shutdown_requested=threading.Event(), start_firmware_heartbeat=Mock(),
                                 houston_boot_active=False)
        with (
            patch.object(launchpad_main, "claim_houston_boot_launch", return_value=False),
            patch.object(launchpad_main, "start_initial_audio_bringup") as launchpad_audio,
        ):
            launchpad_main.start_boot_session(server, kiosk=True)
        server.start_firmware_heartbeat.assert_called_once_with(bootstrap=True)
        launchpad_audio.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
