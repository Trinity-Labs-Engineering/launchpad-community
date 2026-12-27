from __future__ import annotations

import fcntl
import json
import os
import tempfile
import threading
import unittest
import zipfile
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from unittest.mock import Mock, patch

import main as launchpad_main
from webkiosk.data_paths import firmware_identity_files, firmware_requirement_file


class FileApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.files = self.root / "files"
        self.environment = patch.dict(
            os.environ,
            {
                "LAUNCHPAD_USER_FILES_ROOT": str(self.files),
                "LAUNCHPAD_USER_DOWNLOADS_DIR": str(self.files / "Downloads"),
                "LAUNCHPAD_USER_RECORDINGS_DIR": str(self.files / "Recordings"),
                "LAUNCHPAD_USER_UPDATES_DIR": str(self.files / "Updates"),
                "LAUNCHPAD_FAVORITE_WEBSITES_FILE": str(self.root / "favorite-websites.json"),
                "LAUNCHPAD_USB_TRANSFER_HELPER": str(self.root / "missing-helper"),
                "ARTEMIS_HOUSTON_ROOT": str(self.root / "data" / "artemis" / "houston"),
            },
        )
        self.environment.start()
        for name in ("Downloads", "Imports", "Recordings", "Updates"):
            (self.files / name).mkdir(parents=True)
        (self.root / "data" / "artemis" / "houston" / "data" / "logs").mkdir(parents=True)
        self.server = launchpad_main.LaunchpadServer(
            ("127.0.0.1", 0),
            launchpad_main.LaunchpadRequestHandler,
            static_dir=self.root,
        )
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.server.server_port}"

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.environment.stop()
        self.temporary.cleanup()

    def request(
        self,
        path: str,
        body: dict[str, object] | None = None,
        *,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, dict[str, object]]:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        request = Request(
            self.base_url + path,
            data=data,
            method="POST" if body is not None else "GET",
            headers={"Content-Type": "application/json", **(headers or {})},
        )
        try:
            response = urlopen(request, timeout=3)
        except HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))
        with response:
            return response.status, json.loads(response.read().decode("utf-8"))

    def test_recovery_requires_local_confirmation_and_idle_storage(self):
        path = "/api/updates/recovery"
        headers = {"Origin": self.base_url, "X-Artemis-Device-View": "houston"}
        body = {"action": "rollback", "target": "rootfs.1", "confirmed": True}
        with patch("webkiosk.recovery.rollback", return_value="Restarting") as switch:
            self.assertEqual(self.request(path, body)[0], 403)
            self.assertEqual(self.request(path, {"action": "rollback"}, headers=headers)[0], 409)
            self.server.begin_storage_consumer("update:rauc")
            self.assertEqual(self.request(path, body, headers=headers)[0], 409)
            self.server.complete_storage_consumer("update:rauc")
            switch.assert_not_called()
            self.server.begin_storage_consumer("app:houston:123")
            status, reply = self.request(path, body, headers=headers)
            self.assertEqual(status, 200, reply)
            switch.assert_called_once_with("rootfs.1")
            self.assertNotIn("update:recovery", self.server.storage_consumers)

    def test_samples_require_local_usb_and_preserve_collisions_across_retries(self):
        import wave
        inbox = self.files / "Imports/Samples"
        inbox.mkdir(exist_ok=True)
        for i, name in enumerate(("Hit.wav", "hit.WAV")):
            with wave.open(str(inbox / name), "wb") as out:
                out.setparams((1, 2, 48000, 0, "NONE", ""))
                out.writeframes(bytes([i, 0] * 96))
        target = self.root / "data/artemis/houston/data/groovebox/samples"
        (inbox / "linked.wav").symlink_to(inbox / "Hit.wav")
        (inbox / "truncated.wav").write_bytes((inbox / "Hit.wav").read_bytes()[:-2])
        (inbox / "wrong.wav").write_bytes(b"not audio")
        url = "/api/files/samples/import"
        with patch.object(launchpad_main, "usb_transfer_status", return_value={"mode": "usb", "localMounted": False}):
            self.assertEqual(self.request(url, {})[0], 423)
            self.assertFalse(target.exists())
        for _ in range(2):
            status, reply = self.request(url, {})
            self.assertEqual(status, 200, reply)
            self.assertEqual(len(reply["errors"]), 3)
            self.assertEqual({e["name"] for e in reply["entries"]}, {"Hit.wav", "hit (1).wav"})
            self.assertEqual((target / "Hit.wav").read_bytes(), (inbox / "Hit.wav").read_bytes())
            self.assertEqual((target / "hit (1).wav").read_bytes(), (inbox / "hit.WAV").read_bytes())
        self.assertEqual(self.request("/api/files/samples")[1]["entries"], reply["entries"])
        with patch("webkiosk.samples.shutil.disk_usage", return_value=SimpleNamespace(free=0)):
            self.assertEqual(len(self.request(url, {})[1]["errors"]), 5)
        self.assertEqual(len(list(target.iterdir())), 2)

    def test_setup_handoff_opens_system_once_in_the_returning_launchpad(self):
        with patch.object(self.server, "complete_footswitch_handoff", return_value={"message": "Ready"}):
            self.assertEqual(self.request("/api/footswitch/handoff/complete", {"page": "system"})[0], 200)
        heartbeat = {"runtime": "launchpad", "instanceId": self.server.instance_id}
        self.assertEqual(self.request("/api/recovery/heartbeat", heartbeat)[1].get("page"), "system")
        self.assertNotIn("page", self.request("/api/recovery/heartbeat", heartbeat)[1])

    def test_direct_boot_readiness_requires_a_painted_houston_interface(self) -> None:
        self.server.houston_boot_active = True
        self.server.expect_runtime("houston", "Houston")
        self.assertTrue(self.server.report_runtime_heartbeat("houston"))
        self.assertFalse(self.server.ui_readiness_payload()["ready"])
        self.assertTrue(self.server.report_runtime_heartbeat("houston", ui_ready=True))
        self.assertTrue(self.server.ui_readiness_payload()["ready"])

    def test_direct_houston_handoff_leaves_firmware_to_houston(self) -> None:
        self.server.houston_boot_active = True
        self.server.footswitch_uart_enabled = True
        with patch.object(launchpad_main, "apply_launchpad_firmware_leds") as set_leds:
            self.server.begin_footswitch_handoff("Houston")
            set_leds.assert_not_called()
        self.assertTrue(self.server.footswitch_handoff_suspended)

    def test_houston_device_controls_preserve_other_storage_owners(self) -> None:
        owner = "app:houston:123"
        self.server.begin_storage_consumer(owner)
        headers = {"X-Artemis-Device-View": "houston"}
        self.server.update_manager._firmware.update(state="idle", required=False)
        with patch.object(launchpad_main, "run_usb_transfer_action", return_value={"mode": "usb"}) as transfer:
            self.assertEqual(self.request("/api/usb-transfer/enable", {})[0], 409)
            self.assertEqual(self.request("/api/usb-transfer/enable", {}, headers=headers)[0], 200)
            self.assertEqual(self.request("/api/updates/bundles", {}, headers=headers)[0], 200)
            self.server.begin_storage_consumer("update:download")
            self.assertEqual(self.request("/api/usb-transfer/enable", {}, headers=headers)[0], 409)
            self.assertEqual(self.request("/api/updates/install", {"path": "test.raucb"}, headers=headers)[0], 409)
            transfer.assert_called_once_with("enable")
        self.assertIn(owner, self.server.storage_consumers)

    def test_initial_audio_bringup_does_not_block_ui_startup(self) -> None:
        started = threading.Event()
        release = threading.Event()

        def blocking_bringup() -> list[object]:
            started.set()
            release.wait(timeout=2)
            return []

        with patch.object(launchpad_main, "ensure_launchpad_audio_bringup", side_effect=blocking_bringup):
            thread = launchpad_main.start_initial_audio_bringup()
            self.assertTrue(started.wait(timeout=1))
            self.assertTrue(thread.is_alive())
            release.set()
            thread.join(timeout=1)

        self.assertFalse(thread.is_alive())

    def test_ui_readiness_requires_current_catalog_instance_and_local_ui(self) -> None:
        _, payload = self.request("/api/ui-ready")
        self.assertFalse(payload["ready"])
        self.assertEqual(payload["readyForSeconds"], 0)
        self.assertEqual(payload["pid"], os.getpid())
        self.assertTrue(payload["bootId"])
        _, catalog = self.request("/api/catalog")
        instance_id = catalog["instanceId"]
        self.assertEqual(instance_id, payload["instanceId"])

        self.assertEqual(self.request("/api/ui/ready", {})[0], 409)
        self.assertEqual(self.request("/api/ui/ready", {"instanceId": "previous-process"})[0], 409)
        self.assertEqual(
            self.request("/api/ui/ready", {"instanceId": instance_id}, headers={"Origin": "https://other.example"})[0],
            403,
        )
        self.assertFalse(self.server.ui_ready.is_set())

        boot_attempt = self.root / "boot.attempt"
        boot_attempt.touch()
        with (
            patch.dict(os.environ, {"ARTEMIS_KIOSK_BOOT_ATTEMPT_FILE": str(boot_attempt)}),
            patch.object(launchpad_main.time, "monotonic", return_value=100.0),
        ):
            status, payload = self.request("/api/ui/ready", {"instanceId": instance_id})
        self.assertFalse(boot_attempt.exists())
        self.assertEqual(status, 200)
        self.assertTrue(payload["ready"])
        with patch.object(launchpad_main.time, "monotonic", return_value=112.0):
            _, payload = self.request("/api/ui-ready")
            self.assertEqual(payload["readyForSeconds"], 12.0)
            # Browser retries must not keep resetting the stability interval.
            _, payload = self.request("/api/ui/ready", {"instanceId": instance_id})
            self.assertEqual(payload["readyForSeconds"], 12.0)

    def test_ui_readiness_is_false_after_browser_exit_or_shutdown(self) -> None:
        self.assertTrue(self.server.report_ui_ready(self.server.instance_id))
        self.server.browser_process = SimpleNamespace(poll=lambda: 1)
        self.assertFalse(self.request("/api/ui-ready")[1]["ready"])
        self.server.browser_process = None
        self.assertTrue(self.request("/api/ui-ready")[1]["ready"])
        self.server.browser_session_reused = True
        with patch.object(launchpad_main, "launchpad_browser_running", return_value=False):
            self.assertFalse(self.request("/api/ui-ready")[1]["ready"])
        with patch.object(launchpad_main, "launchpad_browser_running", return_value=True):
            self.assertTrue(self.request("/api/ui-ready")[1]["ready"])
        self.server.browser_session_reused = False
        self.server.shutdown_requested.set()
        self.assertFalse(self.request("/api/ui-ready")[1]["ready"])
        self.assertEqual(self.request("/api/ui/ready", {"instanceId": self.server.instance_id})[0], 409)

    def test_new_server_does_not_inherit_previous_ui_readiness(self) -> None:
        self.assertTrue(self.server.report_ui_ready(self.server.instance_id))
        restarted = launchpad_main.LaunchpadServer(
            ("127.0.0.1", 0), launchpad_main.LaunchpadRequestHandler, static_dir=self.root
        )
        try:
            self.assertNotEqual(restarted.instance_id, self.server.instance_id)
            self.assertFalse(restarted.ui_readiness_payload()["ready"])
            self.assertFalse(restarted.report_ui_ready(self.server.instance_id))
        finally:
            restarted.server_close()

    def test_native_link_opens_webkiosk_with_path_query_and_fragment(self) -> None:
        url = "https://www.tone3000.com/tone/amp?model=42#details"
        stage = SimpleNamespace(ok=True, message="", connections_made=0)
        with (
            patch.object(launchpad_main, "internet_connection_status", return_value={"ok": True}),
            patch.object(launchpad_main, "ensure_jack_server", return_value=stage),
            patch.object(launchpad_main, "apply_launchpad_firmware_audio_route", return_value=stage),
            patch.object(launchpad_main, "start_browser_audio_monitor", return_value=stage),
            patch.object(launchpad_main, "open_kiosk_url", return_value=(True, "Opened")) as open_url,
        ):
            status, payload = self.request("/api/kiosk/open", {"url": url})
        self.assertEqual(status, 200)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["url"], url)
        open_url.assert_called_once_with(url)
        self.assertIn("website:external", self.server.storage_consumers)
        self.request("/api/kiosk/home", {})
        self.assertNotIn("website:external", self.server.storage_consumers)

    def test_native_link_failure_releases_storage(self) -> None:
        stage = SimpleNamespace(ok=True, message="", connections_made=0)
        with (
            patch.object(launchpad_main, "internet_connection_status", return_value={"ok": True}),
            patch.object(launchpad_main, "ensure_jack_server", return_value=stage),
            patch.object(launchpad_main, "apply_launchpad_firmware_audio_route", return_value=stage),
            patch.object(launchpad_main, "start_browser_audio_monitor", return_value=stage),
            patch.object(launchpad_main, "open_kiosk_url", return_value=(False, "Unavailable")),
        ):
            status, payload = self.request("/api/kiosk/open", {"url": "https://example.com/help"})
        self.assertEqual(status, 503)
        self.assertFalse(payload["ok"])
        self.assertNotIn("website:external", self.server.storage_consumers)

    def test_native_link_rejects_non_web_urls_and_cross_origin_requests(self) -> None:
        with patch.object(launchpad_main, "open_kiosk_url") as open_url:
            for url in ("file:///etc/passwd", "javascript:alert(1)", "http://127.0.0.1:8764/", ""):
                self.assertEqual(self.request("/api/kiosk/open", {"url": url})[0], 400)
            self.assertEqual(self.request(
                "/api/kiosk/open", {"url": "https://example.com"},
                headers={"Origin": "https://example.com", "Sec-Fetch-Site": "cross-site"},
            )[0], 403)
            open_url.assert_not_called()

    def test_wifi_sign_in_works_before_internet_access_in_both_views(self) -> None:
        with (
            patch.object(launchpad_main, "current_wifi_status", return_value={"ok": True, "connected": True}),
            patch.object(launchpad_main, "internet_connection_status") as internet,
            patch.object(launchpad_main, "open_wifi_portal", return_value=(True, "Opened")) as open_portal,
        ):
            for headers in ({}, {"X-Artemis-Device-View": "houston"}):
                status, payload = self.request("/api/wifi/portal", {}, headers=headers)
                self.assertEqual(status, 200)
                self.assertTrue(payload["ok"])
            self.assertEqual(open_portal.call_count, 2)
            internet.assert_not_called()

    def test_wifi_sign_in_requires_local_ui_and_associated_wifi(self) -> None:
        with (
            patch.object(launchpad_main, "current_wifi_status", return_value={"ok": True, "connected": False}),
            patch.object(launchpad_main, "open_wifi_portal") as open_portal,
        ):
            self.assertEqual(self.request("/api/wifi/portal", {}, headers={"Origin": "http://venue.example"})[0], 403)
            self.assertEqual(self.request("/api/wifi/portal", {})[0], 409)
            open_portal.assert_not_called()

    def test_wifi_sign_in_reports_browser_failure(self) -> None:
        with (
            patch.object(launchpad_main, "current_wifi_status", return_value={"ok": True, "connected": True}),
            patch.object(launchpad_main, "open_wifi_portal", return_value=(False, "Chromium unavailable")),
        ):
            status, payload = self.request("/api/wifi/portal", {})
            self.assertEqual(status, 503)
            self.assertEqual(payload, {"ok": False, "message": "Chromium unavailable"})

    def test_native_link_offline_does_not_launch_browser(self) -> None:
        with (
            patch.object(launchpad_main, "internet_connection_status", return_value={"ok": False}),
            patch.object(launchpad_main, "open_kiosk_url") as open_url,
        ):
            status, payload = self.request("/api/kiosk/open", {"url": "https://example.com/help"})
        self.assertEqual(status, 503)
        self.assertTrue(payload["offline"])
        open_url.assert_not_called()

    def test_offline_website_launch_is_blocked_before_audio_or_navigation(self) -> None:
        with (
            patch.object(
                launchpad_main,
                "internet_connection_status",
                return_value={"ok": False, "connected": False, "message": "Connect Artemis to Wi-Fi before opening a website."},
            ),
            patch.object(launchpad_main, "ensure_jack_server") as ensure_jack,
            patch.object(launchpad_main, "start_browser_audio_monitor") as start_audio,
        ):
            status, payload = self.request("/api/websites/tone-3000/open", {})

        self.assertEqual(status, 503)
        self.assertFalse(payload["ok"])
        self.assertTrue(payload["offline"])
        self.assertIn("Connect Artemis to Wi-Fi", payload["message"])
        ensure_jack.assert_not_called()
        start_audio.assert_not_called()
        self.assertFalse(any(owner.startswith("website:") for owner in self.server.storage_consumers))

    def test_houston_heartbeat_and_render_crash_create_a_pending_report(self) -> None:
        self.server.expect_runtime("houston", "Houston")
        status, payload = self.request(
            "/api/recovery/heartbeat",
            {"runtime": "houston"},
            headers={"Origin": "http://127.0.0.1:5173"},
        )
        self.assertEqual(status, 200)
        self.assertTrue(payload["accepted"])

        with patch.object(self.server, "_start_houston_recovery") as recover:
            status, payload = self.request(
                "/api/recovery/crash",
                {"runtime": "houston", "reason": "react_render_error", "detail": "render failed"},
                headers={"Origin": "http://127.0.0.1:5173"},
            )

        self.assertEqual(status, 200)
        self.assertTrue(payload["ok"])
        recover.assert_called_once_with()
        report_id = payload["report"]["id"]
        status, recovery = self.request("/api/recovery/status")
        self.assertEqual(status, 200)
        self.assertEqual(recovery["report"]["id"], report_id)
        self.assertEqual(recovery["report"]["runtime"], "houston")

        status, dismissed = self.request("/api/recovery/dismiss", {"reportId": report_id})
        self.assertEqual(status, 200)
        self.assertTrue(dismissed["ok"])
        self.assertIsNone(self.request("/api/recovery/status")[1]["report"])

    def test_watchdog_recovers_houston_after_the_rendered_heartbeat_stops(self) -> None:
        self.server.expect_runtime("houston", "Houston")
        self.assertTrue(self.server.report_runtime_heartbeat("houston"))
        heartbeat_at = self.server.runtime_heartbeat_at
        self.assertIsNotNone(heartbeat_at)

        with patch.object(self.server, "_start_houston_recovery") as recover:
            triggered = self.server.check_runtime_watchdog_once(
                now=float(heartbeat_at) + launchpad_main.RUNTIME_HEARTBEAT_TIMEOUT_SECONDS + 0.1,
            )

        self.assertTrue(triggered)
        recover.assert_called_once_with()
        self.assertTrue(self.server.runtime_recovering)
        self.assertEqual(self.server.pending_crash_report()["reason"], "heartbeat_lost")

    def test_watchdog_ignores_a_heartbeat_received_during_timeout_check(self) -> None:
        self.server.expect_runtime("webkiosk", "Website")
        self.server.report_runtime_heartbeat("webkiosk")
        deadline = self.server.runtime_heartbeat_at + launchpad_main.WEBKIOSK_HEARTBEAT_TIMEOUT_SECONDS + 1
        original = self.server.request_runtime_recovery

        def heartbeat_then_recover(*args, **kwargs):
            self.server.report_runtime_heartbeat("webkiosk")
            return original(*args, **kwargs)

        with patch.object(self.server, "request_runtime_recovery", side_effect=heartbeat_then_recover), patch.object(self.server, "request_shutdown") as shutdown:
            self.assertFalse(self.server.check_runtime_watchdog_once(now=deadline))
        shutdown.assert_not_called()
        self.assertIsNone(self.server.pending_crash_report())

    def test_browser_exit_is_reported_once_and_deferred_during_update(self) -> None:
        self.server.expect_runtime("webkiosk", "Website")
        self.server.begin_storage_consumer("update:rauc")
        with patch.object(self.server, "request_shutdown", side_effect=self.server.shutdown_requested.set) as shutdown:
            self.assertFalse(self.server.recover_browser_exit(pid=123, returncode=-11, runtime_seconds=90))
            self.assertIsNone(self.server.pending_crash_report())
            self.server.complete_storage_consumer("update:rauc")
            self.assertTrue(self.server.recover_browser_exit(pid=123, returncode=-11, runtime_seconds=90))
            report = self.server.pending_crash_report()
            self.assertEqual(report["reason"], "browser_exited")
            self.assertIn("pid=123", report["detail"])
            self.assertIn("return code -11", report["detail"])
            self.assertTrue(self.server.recover_browser_exit(pid=123, returncode=-11, runtime_seconds=90))
            self.assertEqual(self.server.pending_crash_report()["id"], report["id"])
            shutdown.assert_called_once()

    def test_prior_session_report_survives_normal_handoff_and_yields_to_new_failure(self) -> None:
        first = self.server.write_crash_report(runtime="launchpad", reason="browser_exited")
        self.server.expect_runtime("houston")
        self.server.expect_runtime("launchpad")
        pending = self.server.pending_crash_report()
        self.assertTrue(pending["earlierSession"])
        self.assertEqual(pending["id"], first["id"])

        self.server.expect_runtime("houston")
        log = self.root / "backend.log"
        log.write_text("x" * 20000 + "Audio engine failed")
        with patch.dict(os.environ, HOUSTON_BACKEND_LOG=str(log)):
            second = self.server.write_crash_report(runtime="houston", reason="heartbeat_lost")
        pending = self.server.pending_crash_report()
        self.assertFalse(pending["earlierSession"])
        self.assertEqual(pending["id"], second["id"])
        tail = pending["diagnostics"]["houstonBackendLog"]
        self.assertTrue(tail.endswith("Audio engine failed"))
        self.assertEqual(len(tail), 16384)

    def test_repeated_failure_keeps_first_undismissed_report(self) -> None:
        self.server.expect_runtime("webkiosk", "Website")
        first = self.server.write_crash_report(runtime="webkiosk", reason="heartbeat_lost", detail="first failure")
        with patch.object(launchpad_main, "append_json_log") as log:
            second = self.server.write_crash_report(runtime="launchpad", reason="browser_exited", detail="second failure")
        self.assertEqual(self.server.pending_crash_report()["id"], first["id"])
        log.assert_any_call("launchpad", "runtime_recovery_started", **second)

    def test_watchdog_never_recovers_runtime_while_artemis_update_is_active(self) -> None:
        self.server.expect_runtime("launchpad", "Launchpad")
        self.assertTrue(self.server.report_runtime_heartbeat("launchpad"))
        heartbeat_at = self.server.runtime_heartbeat_at
        self.assertIsNotNone(heartbeat_at)
        deferred_at = float(heartbeat_at) + launchpad_main.RUNTIME_HEARTBEAT_TIMEOUT_SECONDS + 10
        self.server.begin_storage_consumer("update:rauc")

        with patch.object(self.server, "request_runtime_recovery") as recover:
            triggered = self.server.check_runtime_watchdog_once(now=deferred_at)

        self.assertFalse(triggered)
        recover.assert_not_called()
        self.assertFalse(self.server.runtime_recovering)
        self.assertEqual(self.server.runtime_heartbeat_at, deferred_at)

        self.server.complete_storage_consumer("update:rauc")
        with patch.object(self.server, "request_runtime_recovery", return_value={"ok": True}) as recover:
            triggered_during_grace = self.server.check_runtime_watchdog_once(
                now=deferred_at + launchpad_main.RUNTIME_HEARTBEAT_TIMEOUT_SECONDS,
            )
            triggered_after_grace = self.server.check_runtime_watchdog_once(
                now=deferred_at + launchpad_main.RUNTIME_HEARTBEAT_TIMEOUT_SECONDS + 0.1,
            )

        self.assertFalse(triggered_during_grace)
        self.assertTrue(triggered_after_grace)
        recover.assert_called_once()

    def test_explicit_crash_recovery_is_rejected_during_artemis_update(self) -> None:
        self.server.expect_runtime("launchpad", "Launchpad")
        self.server.begin_storage_consumer("update:rauc")

        with patch.object(self.server, "request_shutdown") as shutdown:
            status, payload = self.request(
                "/api/recovery/crash",
                {"runtime": "launchpad", "reason": "react_render_error", "detail": "render failed"},
                headers={"Origin": "http://127.0.0.1:5173"},
            )

        self.assertEqual(status, 409)
        self.assertFalse(payload["ok"])
        shutdown.assert_not_called()
        self.assertFalse(self.server.runtime_recovering)

    def test_terminal_debug_mode_requests_one_shot_native_recovery(self) -> None:
        session = Mock()
        headers = {"Origin": self.base_url}
        with (
            patch.object(launchpad_main, "terminal_available", return_value=True),
            patch.object(self.server.terminal, "get", return_value=session),
            patch.object(launchpad_main.subprocess, "run", return_value=Mock(returncode=0, stdout="")) as check,
            patch.object(launchpad_main.subprocess, "Popen", return_value=Mock(pid=4321)) as spawn,
            patch.object(self.server, "request_shutdown_soon") as shutdown,
        ):
            status, payload = self.request(
                "/api/terminal/debug-mode",
                {"sessionId": "test-session"},
                headers=headers,
            )

        self.assertEqual(status, 200)
        self.assertTrue(payload["ok"])
        self.assertTrue(self.server.native_recovery_requested.is_set())
        self.assertEqual(check.call_args.args[0][-1], "--check")
        self.assertEqual(spawn.call_args.args[0][-2:], ["--wait-for-pid", str(os.getpid())])
        self.assertTrue(spawn.call_args.kwargs["start_new_session"])
        shutdown.assert_called_once_with()

    def test_terminal_debug_mode_is_rejected_during_update(self) -> None:
        session = Mock()
        self.server.begin_storage_consumer("update:rauc")
        with (
            patch.object(launchpad_main, "terminal_available", return_value=True),
            patch.object(self.server.terminal, "get", return_value=session),
            patch.object(launchpad_main.subprocess, "run") as check,
            patch.object(launchpad_main.subprocess, "Popen") as spawn,
            patch.object(self.server, "request_shutdown_soon") as shutdown,
        ):
            status, payload = self.request(
                "/api/terminal/debug-mode",
                {"sessionId": "test-session"},
                headers={"Origin": self.base_url},
            )

        self.assertEqual(status, 409)
        self.assertFalse(payload["ok"])
        self.assertFalse(self.server.native_recovery_requested.is_set())
        check.assert_not_called()
        spawn.assert_not_called()
        shutdown.assert_not_called()

    def test_terminal_debug_mode_keeps_react_open_when_native_runtime_is_missing(self) -> None:
        session = Mock()
        with (
            patch.object(launchpad_main, "terminal_available", return_value=True),
            patch.object(self.server.terminal, "get", return_value=session),
            patch.object(
                launchpad_main.subprocess,
                "run",
                return_value=Mock(returncode=1, stdout="wtype is missing"),
            ),
            patch.object(launchpad_main.subprocess, "Popen") as spawn,
            patch.object(self.server, "request_shutdown_soon") as shutdown,
        ):
            status, payload = self.request(
                "/api/terminal/debug-mode",
                {"sessionId": "test-session"},
                headers={"Origin": self.base_url},
            )

        self.assertEqual(status, 400)
        self.assertIn("wtype is missing", payload["message"])
        self.assertFalse(self.server.native_recovery_requested.is_set())
        spawn.assert_not_called()
        shutdown.assert_not_called()

    def test_abandoned_website_handoff_keeps_live_launchpad_without_crash(self) -> None:
        self.server.expect_runtime("webkiosk", "Tone 3000")
        self.server.begin_storage_consumer("website:tone-3000")
        deadline = self.server.runtime_expected_at + launchpad_main.RUNTIME_STARTUP_GRACE_SECONDS["webkiosk"] + 1
        with patch("main.time.monotonic", return_value=deadline):
            self.assertFalse(self.server.report_runtime_heartbeat("launchpad"))
            self.assertFalse(self.server.check_runtime_watchdog_once(now=deadline))
        self.assertEqual(self.server.runtime_expected, "launchpad")
        self.assertIsNotNone(self.server.runtime_heartbeat_at)
        self.assertFalse(self.server.storage_consumers)
        self.assertIsNone(self.server.pending_crash_report())

    def test_webkiosk_activity_log_counts_as_a_rendered_heartbeat(self) -> None:
        self.server.expect_runtime("webkiosk", "Tone 3000")
        self.assertIsNone(self.server.runtime_heartbeat_at)

        status, payload = self.request(
            "/api/log",
            {
                "category": "webkiosk-extension",
                "event": "controls_installed",
                "fields": {"topFrame": True, "url": "https://www.tone3000.com/search"},
            },
        )

        self.assertEqual(status, 200)
        self.assertTrue(payload["ok"])
        self.assertIsNotNone(self.server.runtime_heartbeat_at)

    def test_webkiosk_watchdog_tolerates_a_long_healthy_page_task(self) -> None:
        self.server.expect_runtime("webkiosk", "Tone 3000")
        self.assertTrue(self.server.report_runtime_heartbeat("webkiosk"))
        heartbeat_at = self.server.runtime_heartbeat_at
        self.assertIsNotNone(heartbeat_at)

        with patch.object(self.server, "request_runtime_recovery", return_value={"ok": True}) as recover:
            triggered_early = self.server.check_runtime_watchdog_once(
                now=float(heartbeat_at) + launchpad_main.RUNTIME_HEARTBEAT_TIMEOUT_SECONDS + 1,
            )
            triggered_after_web_timeout = self.server.check_runtime_watchdog_once(
                now=float(heartbeat_at) + launchpad_main.WEBKIOSK_HEARTBEAT_TIMEOUT_SECONDS + 0.1,
            )

        self.assertFalse(triggered_early)
        self.assertTrue(triggered_after_web_timeout)
        recover.assert_called_once()

    def test_webkiosk_watchdog_preserves_an_active_browser_download(self) -> None:
        self.server.expect_runtime("webkiosk", "Tone 3000")
        self.assertTrue(self.server.report_runtime_heartbeat("webkiosk"))
        heartbeat_at = float(self.server.runtime_heartbeat_at)
        deadline = heartbeat_at + launchpad_main.WEBKIOSK_HEARTBEAT_TIMEOUT_SECONDS + 1
        with patch("main.time.monotonic", return_value=deadline):
            self.server.report_browser_event("downloads_snapshot", {"activeDownloads": [{
                "id": 42, "filename": "Ampeg SVT-CL.zip", "bytesReceived": 10, "totalBytes": 100,
            }]})
        with patch.object(self.server, "request_runtime_recovery") as recover:
            self.assertFalse(self.server.check_runtime_watchdog_once(now=deadline))
        recover.assert_not_called()
        self.assertEqual(self.server.runtime_heartbeat_at, deadline)

    def test_download_failure_report_contains_the_cause_and_diagnostics(self) -> None:
        self.server.expect_runtime("webkiosk", "Tone 3000")
        self.assertTrue(self.server.report_runtime_heartbeat("webkiosk"))
        self.server.report_browser_event("download_changed", {
            "id": 7, "filename": "Sansamp VT Bass 500.zip", "state": "interrupted", "error": "NETWORK_FAILED",
        })
        heartbeat_at = float(self.server.runtime_heartbeat_at)
        with patch.object(self.server, "request_shutdown"):
            self.assertTrue(self.server.check_runtime_watchdog_once(
                now=heartbeat_at + launchpad_main.WEBKIOSK_HEARTBEAT_TIMEOUT_SECONDS + 0.1,
            ))
        report = self.server.pending_crash_report()
        self.assertEqual(report["reason"], "webkiosk_unresponsive_after_download")
        self.assertIn("Sansamp VT Bass 500.zip", report["detail"])
        self.assertEqual(report["diagnostics"]["recentBrowserEvents"][-1]["fields"]["error"], "NETWORK_FAILED")

    def test_houston_loading_status_exposes_bounded_audio_stack_progress(self) -> None:
        status_path = self.root / "houston-loading.json"
        status_path.write_text(
            json.dumps(
                {
                    "title": "Houston",
                    "message": "Restoring audio graph",
                    "detail": "Connecting the saved routes.",
                    "completed": 6,
                    "total": 7,
                    "progress": 4.0,
                    "dismissed": True,
                }
            ),
            encoding="utf-8",
        )

        with patch.dict(os.environ, {"HOUSTON_LOADING_SCREEN_STATUS_FILE": str(status_path)}):
            status_code, payload = self.request("/api/apps/houston/loading-status")

        self.assertEqual(status_code, 200)
        self.assertTrue(payload["ok"])
        self.assertTrue(payload["available"])
        self.assertEqual(payload["message"], "Restoring audio graph")
        self.assertEqual(payload["completed"], 6)
        self.assertEqual(payload["total"], 7)
        self.assertEqual(payload["progress"], 1.0)
        self.assertTrue(payload["dismissed"])

    def test_firmware_heartbeat_restarts_unresponsive_uart_owner(self) -> None:
        with (
            patch.object(launchpad_main, "ping_firmware", side_effect=RuntimeError("no ACP response")),
            patch.object(
                launchpad_main,
                "recover_launchpad_firmware_state",
                return_value=SimpleNamespace(
                    ok=True,
                    message="recovered",
                    reset={"hardwareReset": True},
                    route=SimpleNamespace(ok=True),
                    volume=SimpleNamespace(ok=True),
                    leds=SimpleNamespace(ok=True),
                ),
            ) as recover,
            patch.object(launchpad_main, "append_json_log"),
        ):
            responding = self.server.check_firmware_heartbeat()

        self.assertTrue(responding)
        recover.assert_called_once_with(reason="heartbeat")
        status = self.server.footswitch_status_payload()
        self.assertTrue(status["firmwareResponding"])
        self.assertEqual(status["heartbeat"]["recoveries"], 1)

    def test_midi_map_and_navigation_are_available_through_existing_event_api(self) -> None:
        from webkiosk import artemis_footswitch
        from tests.test_midi_navigation import MidiClient, program_event

        MidiClient.instances = []
        artemis_footswitch.stop_footswitch_listener()
        try:
            with (
                patch.dict(os.environ, {"LAUNCHPAD_STATE_DIR": str(self.root / "launchpad")}),
                patch.object(artemis_footswitch, "artemis_acp", return_value=SimpleNamespace(AcpClient=MidiClient)),
            ):
                status, payload = self.request("/api/midi/map")
                self.assertEqual(status, 200)
                self.assertEqual(len(payload["midiMap"]["entries"]), 10)
                self.assertEqual(payload["midiMap"]["channel"], 1)
                self.server.footswitch_uart_enabled = True
                self.assertTrue(self.server.ensure_footswitch_events())
                MidiClient.instances[0].midi_callback(program_event(9))
                status, payload = self.request("/api/footswitch/poll?timeout=0")
                self.assertEqual(status, 200)
                self.assertEqual(payload["event"]["switchId"], 4)
                self.assertTrue(payload["event"]["pressed"])
                self.assertEqual(payload["event"]["source"], "midi")
        finally:
            self.server.release_footswitch()

    def test_firmware_startup_bootstrap_forces_hardware_reset_in_background_path(self) -> None:
        recovery = SimpleNamespace(
            ok=True,
            message="ready",
            reset={"hardwareReset": True},
            route=SimpleNamespace(ok=True),
            volume=SimpleNamespace(ok=True),
            leds=SimpleNamespace(ok=True),
        )
        with (
            patch.object(launchpad_main, "recover_launchpad_firmware_state", return_value=recovery) as recover,
            patch.object(launchpad_main, "append_json_log"),
        ):
            responding = self.server.bootstrap_firmware_uart()

        self.assertTrue(responding)
        recover.assert_called_once_with(reason="startup", force_reset=True)
        self.assertTrue(self.server.footswitch_status_payload()["firmwareResponding"])

    def test_audio_dialog_mode_update_applies_firmware_and_returns_persisted_mode(self) -> None:
        with (
            patch.object(
                launchpad_main,
                "set_webkiosk_audio_mode",
                return_value=SimpleNamespace(ok=True, message="Webkiosk audio is now stereo.", mode="stereo"),
            ) as set_mode,
            patch.object(
                launchpad_main,
                "set_master_volume",
                return_value=SimpleNamespace(ok=True, message="Volume ready.", volume=88, muted=False),
            ),
        ):
            status_code, payload = self.request("/api/audio/volume", {"mode": "stereo"})

        self.assertEqual(status_code, 200)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["mode"], "stereo")
        set_mode.assert_called_once_with("stereo")

    def test_audio_ensure_reasserts_firmware_route_before_reporting_ready(self) -> None:
        firmware = SimpleNamespace(ok=True, stage="firmware-route", message="Firmware mono route ready.", detail="")
        jack = SimpleNamespace(ok=True, stage="jack", message="JACK ready.", detail="")
        route = SimpleNamespace(ok=True, message="Browser route ready.", connections_made=2)
        with (
            patch.object(launchpad_main, "apply_launchpad_firmware_audio_route", return_value=firmware) as apply_route,
            patch.object(launchpad_main, "ensure_jack_server", return_value=jack),
            patch.object(launchpad_main, "start_browser_audio_monitor", return_value=route),
            patch.object(launchpad_main, "get_webkiosk_audio_mode", return_value="mono"),
        ):
            status_code, payload = self.request("/api/audio/ensure", {})

        self.assertEqual(status_code, 200)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["mode"], "mono")
        apply_route.assert_called_once_with()

    def test_asset_library_is_filtered_and_guarded(self) -> None:
        nam = self.files / "Imports" / "NAM"
        nam.mkdir()
        (nam / "capture.nam").write_bytes(b"asset")
        code, result = self.request("/api/files/asset-library?kind=nam")
        self.assertEqual(code, 200)
        self.assertEqual(result["entries"][0]["name"], "capture.nam")
        self.assertEqual(self.request("/api/files/asset-library?kind=ir")[1]["entries"], [])
        self.assertEqual(self.request("/api/files/asset-library?kind=other")[0], 400)
        self.assertEqual(self.request("/api/files/asset-library?kind=nam", headers={"Origin": "https://other.example"})[0], 403)
        with patch.object(launchpad_main, "usb_transfer_status", return_value={"mode": "usb", "localMounted": False, "installed": True}):
            self.assertEqual(self.request("/api/files/asset-library?kind=nam")[0], 423)

    def test_audio_library_requires_local_storage_and_local_origin(self) -> None:
        (self.files / "Imports" / "sample.wav").write_bytes(b"audio")
        code, result = self.request("/api/files/audio-library")
        self.assertEqual(code, 200)
        self.assertEqual(result["entries"][0]["name"], "sample.wav")
        self.assertEqual(result["entries"][0]["category"], "imports")
        self.assertEqual(self.request("/api/files/audio-library", headers={"Origin": "https://other.example"})[0], 403)
        with patch.object(launchpad_main, "usb_transfer_status", return_value={"mode": "usb", "localMounted": False, "installed": True}):
            self.assertEqual(self.request("/api/files/audio-library")[0], 423)
        with patch.object(launchpad_main, "usb_transfer_status", return_value={"mode": "unavailable", "localMounted": False, "installed": True}):
            self.assertEqual(self.request("/api/files/audio-library")[0], 423)

    def test_online_check_preserves_saved_bundles(self) -> None:
        self.server.update_manager._firmware.update(state="idle", required=False)
        updates = self.files / "Updates"
        nested = updates / "previous"
        nested.mkdir()
        (updates / "old.raucb").touch()
        (nested / "older.RAUCB").touch()
        notes = nested / "notes.txt"
        notes.touch()
        link = updates / "linked.raucb"
        link.symlink_to(notes)

        def check(**_):
            self.assertEqual(set(updates.iterdir()), {nested, link, updates / "old.raucb"})
            self.assertEqual(set(nested.iterdir()), {notes, nested / "older.RAUCB"})
            return {"state": "checking"}

        with patch.object(self.server.online_updates, "check", side_effect=check) as start:
            with patch.object(launchpad_main, "usb_transfer_status", return_value={"mode": "usb", "localMounted": False, "installed": True}):
                self.assertEqual(self.request("/api/updates/online/check", {})[0], 409)
                start.assert_not_called()
                self.assertEqual(self.request("/api/updates/online/boot-check", {})[0], 202)
                self.assertTrue((updates / "old.raucb").is_file())
                start.assert_called_once_with(only_if_idle=True)
                start.reset_mock()
            self.assertEqual(self.request("/api/updates/online/check", {})[0], 202)
            start.assert_called_once()

    def test_bundle_review_is_read_only_and_deletion_only_removes_selected_paths(self) -> None:
        self.server.update_manager._firmware.update(state="idle", required=False)
        updates = self.files / "Updates"
        old = updates / "previous" / "old.RAUCB"
        old.parent.mkdir()
        saved = updates / "saved.raucb"
        notes = updates / "notes.txt"
        for file, modified in ((old, 10), (saved, 20), (notes, 30)):
            file.touch()
            os.utime(file, (modified, modified))

        code, result = self.request("/api/updates/usb/prepare", {})
        self.assertEqual(code, 200)
        self.assertEqual(result["bundle"], {"path": saved.name, "name": saved.name})
        self.assertEqual(result["bundles"][1], {"name": old.name, "path": "previous/old.RAUCB", "size": 0})
        self.assertTrue(old.is_file())

        self.server.online_updates._state.update(state="ready", path=saved.name, release={"version": "saved"})
        copied = updates / "copied.raucb"
        copied.touch()
        os.utime(copied, (15, 15))
        with patch.object(launchpad_main, "usb_transfer_status", return_value={"mode": "usb", "localMounted": False, "installed": True}):
            self.assertEqual(self.request("/api/updates/usb/prepare", {"previousPath": saved.name})[0], 423)
        self.assertTrue(saved.is_file())
        code, result = self.request("/api/updates/usb/prepare", {"previousPath": saved.name})
        self.assertEqual(code, 200)
        self.assertEqual(result["bundle"], {"path": copied.name, "name": copied.name})
        self.assertEqual(self.server.online_updates.snapshot()["state"], "ready")
        self.assertTrue(saved.exists())
        code, result = self.request("/api/updates/bundles", {})
        self.assertEqual(code, 200)
        self.assertEqual({entry["path"] for entry in result["bundles"]}, {copied.name, saved.name, "previous/old.RAUCB"})
        self.assertEqual(self.request("/api/files/delete", {"category": "updates", "paths": [saved.name]})[0], 200)
        self.assertFalse(saved.exists())
        self.assertTrue(old.is_file())
        self.assertTrue(notes.is_file())
        self.assertTrue(copied.is_file())
        self.assertEqual(self.server.online_updates.snapshot()["state"], "available")

    def test_no_production_conversion_or_receiver(self):
        headers = {"Origin": self.base_url}
        with patch("webkiosk.device_tools.source_allowed", return_value=False), \
                patch.object(self.server.device_tools, "start_process") as spawn, \
                patch.object(launchpad_main.LaunchpadRequestHandler, "reserve_tool_storage") as reserve:
            for action in ("open", "setup", "replace", "retry", "status", "reboot"):
                code, payload = self.request("/api/device-tools/prod-to-dev/" + action, {}, headers=headers)
                self.assertEqual(code, 409)
                self.assertIn("standard bundle", payload["message"])
            self.assertFalse(self.request("/api/device-tools/prod-to-dev/eligibility", {}, headers=headers)[1]["eligible"])
            self.assertEqual(self.request("/api/device-tools/prod-to-dev/close", {}, headers=headers)[0], 200)
            spawn.assert_not_called()
            reserve.assert_not_called()
            self.assertEqual(self.request("/api/bluetooth-midi/enable", {}, headers=headers)[0], 404)

    def test_online_download_holds_storage_until_cancelled(self) -> None:
        self.enterContext(patch("webkiosk.online_updates.installed_profile", return_value="standard"))
        import io
        import hashlib
        import time
        from webkiosk.online_updates import parse_manifest
        self.server.update_manager._firmware.update(state="idle", required=False)
        data = b"x" * (512 * 1024)
        started, release = threading.Event(), threading.Event()
        class SlowResponse(io.BytesIO):
            headers = {}
            def read(stream, size=-1):
                if stream.tell():
                    started.set()
                    release.wait(3)
                return super().read(size)
        manager = self.server.online_updates
        manager._state.update(state="available", release=parse_manifest({
            "schema": 1, "profile": "standard", "version": "1.1.2", "build_id": "test-build", "compatible": "artemis-cm5",
            "bundle": {"url": "test.raucb", "size": len(data), "sha256": hashlib.sha256(data).hexdigest()},
        }))
        manager._opener = lambda url: SlowResponse(data)
        (self.files / "Updates" / "old.raucb").write_bytes(b"old")
        try:
            self.assertEqual(self.request("/api/updates/online", headers={"Origin": "https://other.example"})[0], 403)
            self.assertEqual(self.request("/api/updates/online/download", {}, headers={"Origin": "https://other.example"})[0], 403)
            self.assertEqual(self.request("/api/updates/online/download", {})[0], 202)
            self.assertTrue(started.wait(1))
            self.assertIn("update:download", self.server.storage_consumers)
            self.assertEqual(self.request("/api/usb-transfer/enable", {})[0], 409)
            self.assertEqual(self.request("/api/files/delete", {"category": "updates", "paths": ["old.raucb"]})[0], 409)
            self.assertEqual(self.request("/api/updates/install", {"path": "old.raucb"})[0], 409)
            self.assertEqual(self.request("/api/system/power", {"action": "restart"})[0], 409)
            self.assertEqual(self.request("/api/updates/online/check", {})[0], 409)
            self.assertEqual(self.request("/api/updates/usb/prepare", {})[0], 409)
            self.assertEqual(self.request("/api/updates/online/cancel", {})[0], 202)
        finally:
            manager.cancel(); release.set()
            deadline = time.monotonic() + 3
            while manager.snapshot()["active"] and time.monotonic() < deadline:
                time.sleep(.005)
        self.assertEqual(manager.snapshot()["state"], "cancelled")
        self.assertNotIn("update:download", self.server.storage_consumers)
        self.assertEqual([path.name for path in (self.files / "Updates").iterdir()], ["old.raucb"])

    def test_crud_endpoints_and_usb_status(self) -> None:
        status_code, status = self.request("/api/usb-transfer")
        self.assertEqual(status_code, 200)
        self.assertEqual(status["usb"]["mode"], "local")  # type: ignore[index]

        status_code, _ = self.request(
            "/api/files/mkdir",
            {"category": "downloads", "directory": "", "name": "Song"},
        )
        self.assertEqual(status_code, 200)
        (self.files / "Downloads" / "take.wav").write_bytes(b"audio")
        status_code, _ = self.request(
            "/api/files/move",
            {"category": "downloads", "path": "take.wav", "targetDirectory": "Song"},
        )
        self.assertEqual(status_code, 200)

        query = urlencode({"category": "downloads", "path": "Song"})
        status_code, listing = self.request(f"/api/files?{query}")
        self.assertEqual(status_code, 200)
        self.assertEqual(listing["entries"][0]["name"], "take.wav")  # type: ignore[index]
        self.assertIn("usb", listing)

    def test_mass_delete_endpoint_removes_every_selected_loose_file(self) -> None:
        downloads = self.files / "Downloads"
        (downloads / "one.txt").write_text("one", encoding="utf-8")
        (downloads / "two.txt").write_text("two", encoding="utf-8")

        status_code, payload = self.request(
            "/api/files/delete",
            {"category": "downloads", "paths": ["one.txt", "two.txt"]},
        )

        self.assertEqual(status_code, 200)
        self.assertEqual(payload["deletedCount"], 2)
        self.assertFalse((downloads / "one.txt").exists())
        self.assertFalse((downloads / "two.txt").exists())

    def test_nam_delete_requires_reference_confirmation(self) -> None:
        data = self.root / "data" / "artemis" / "houston" / "data"
        nam_path = data / "NAM" / "used.nam"
        preset_dir = data / "presets" / "lead"
        nam_path.parent.mkdir(parents=True)
        preset_dir.mkdir(parents=True)
        nam_path.write_bytes(b"model")
        (preset_dir / "preset.json").write_text(json.dumps({"name": "Lead"}), encoding="utf-8")
        (preset_dir / "virtual-primary.json").write_text(
            json.dumps({"pedals": [{"metadata": {"nam_path": str(nam_path)}}]}),
            encoding="utf-8",
        )

        status_code, payload = self.request(
            "/api/files/delete",
            {"category": "data", "paths": ["NAM/used.nam"]},
        )
        self.assertEqual(status_code, 409)
        self.assertIn("Lead", str(payload["message"]))
        self.assertTrue(nam_path.exists())

        status_code, payload = self.request(
            "/api/files/delete",
            {"category": "data", "paths": ["NAM/used.nam"], "confirmReferenced": True},
        )
        self.assertEqual(status_code, 200)
        self.assertEqual(payload["deletedCount"], 1)
        self.assertFalse(nam_path.exists())

    def test_data_file_api_remains_available_when_user_files_are_exported(self) -> None:
        data = self.root / "data" / "artemis" / "houston" / "data"
        (data / "Downloads").mkdir(parents=True)
        (data / "Downloads" / "manual.pdf").write_bytes(b"pdf")
        with patch.object(launchpad_main, "usb_transfer_status", return_value={"mode": "usb", "localMounted": False, "installed": True}):
            query = urlencode({"category": "data", "path": "Downloads"})
            status_code, listing = self.request(f"/api/files?{query}")
        self.assertEqual(status_code, 200)
        self.assertEqual(listing["entries"][0]["name"], "manual.pdf")  # type: ignore[index]

    def test_archive_inspection_and_merge_require_explicit_flatten(self) -> None:
        with zipfile.ZipFile(self.files / "OLD_ARCHIVE.zip", "w") as archive:
            archive.writestr("houston/data/presets/old/preset.json", json.dumps({
                "type": "Preset", "id": "old", "data": ["fw/firmware.json"],
            }))
            archive.writestr("houston/data/presets/old/fw/firmware.json", json.dumps({
                "type": "Firmware", "state_code": "10000200", "route_iov": 16, "route_misc": 192,
            }))
        code, result = self.request("/api/storage/restore", {"archive": "OLD_ARCHIVE.zip", "mode": "inspect"})
        self.assertEqual(code, 200)
        self.assertTrue(result["archive"]["requiresFlatten"])
        code, result = self.request("/api/storage/restore", {"archive": "OLD_ARCHIVE.zip", "mode": "merge"})
        self.assertEqual(code, 400)
        code, result = self.request("/api/storage/restore", {"archive": "OLD_ARCHIVE.zip", "mode": "merge", "flatten": True})
        self.assertEqual(code, 200)
        self.assertIn("Merged", result["message"])
        self.assertEqual(result["archive"]["mergedFiles"], 2)

    def test_local_houston_can_claim_the_release_announcement(self) -> None:
        path = "/api/updates/release-notes/claim"
        result = {"release": None, "pending": False}
        with patch.object(self.server.update_manager, "claim_release_announcement", return_value=result) as claim:
            headers = {"Origin": "http://127.0.0.1:5173", "Sec-Fetch-Site": "same-site"}
            self.assertEqual(self.request(path, {}, headers=headers), (200, {"ok": True, **result}))
            self.assertEqual(self.request(path, {}, headers={"Origin": "http://example.org"})[0], 403)
            claim.assert_called_once_with()

    def test_houston_system_archives_restores_and_resets_saved_data(self) -> None:
        from io import BytesIO

        source = self.root / "data/artemis/houston/data/presets/lead.json"
        source.parent.mkdir(parents=True)
        source.write_text('{"name":"Lead"}')
        path = "/api/system/houston-settings"
        headers = {"Origin": "http://127.0.0.1:5173"}
        owner = "app:houston:123"
        def shutdown(request, *, timeout):
            self.assertEqual(json.loads(request.data), {"method": "system.shutdown"})
            self.server.complete_storage_consumer(owner)
            return BytesIO(b'{"ok":true}')

        with patch.object(launchpad_main, "urlopen", side_effect=shutdown) as close:
            self.server.begin_storage_consumer(owner)
            self.assertEqual(self.request(path, {"action": "archive"}, headers=headers)[0], 400)
            denied = {"action": "houston-reset", "confirmed": True}
            self.assertEqual(self.request(path, denied, headers={"Origin": "http://example.org"})[0], 403)
            self.server.begin_storage_consumer("update:download")
            self.assertEqual(self.request(path, denied, headers=headers)[0], 409)
            self.server.complete_storage_consumer("update:download")
            close.assert_not_called()
            def perform(action, **params):
                self.server.begin_storage_consumer(owner)
                code, result = self.request(path, {"action": action, "confirmed": True, **params}, headers=headers)
                self.assertEqual(code, 200, result)

            perform("archive")
            code, snapshot = self.request(path, headers=headers)
            self.assertEqual(code, 200)
            self.assertGreater(snapshot["storage"]["dataPartition"]["total"], 0)
            archive = snapshot["archives"][0]["name"]
            source.write_text('{"name":"Changed"}')
            perform("restore", archive=archive)
            self.assertEqual(source.read_text(), '{"name":"Lead"}')
            perform("houston-reset")
            self.assertFalse(source.exists())
            self.assertTrue((self.files / archive).is_file())
            with patch.object(launchpad_main, "ssh_access_action", return_value={"available": True}), \
                 patch.object(launchpad_main, "forget_all_wifi"), \
                 patch.dict(os.environ, {"XDG_CONFIG_HOME": str(self.root / "config")}), \
                 patch.object(self.server, "request_shutdown_soon") as restart:
                perform("factory-reset")
                restart.assert_called_once_with()
            self.assertFalse((self.files / archive).exists())
            self.assertEqual(close.call_count, 4)

    def test_storage_archive_restore_and_factory_reset(self) -> None:
        houston = self.root / "data" / "artemis" / "houston"
        source = houston / "data" / "presets" / "lead.json"
        source.parent.mkdir(parents=True)
        source.write_text('{"name": "Lead"}', encoding="utf-8")
        groovebox = houston / "data/groovebox"
        contents = {
            "downloads/sample-pack.zip": b"original downloaded pack",
            "samples/kick.wav": b"sample",
            "song-tracks/session/track-01.wav": b"recording",
            "kits/kit.json": b'{"samples": [{"path": "samples/kick.wav"}]}',
            "songs/song.json": b'{"tracks": [{"path": "song-tracks/session/track-01.wav"}]}',
            "state/performance.json": b'{"bpm": 120}',
        }
        for relative, content in contents.items():
            path = groovebox / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        runtime = groovebox / "run/audio-stack.json"
        runtime.parent.mkdir(parents=True)
        runtime.write_text('{"processes": [{"pid": 123}]}')
        application = houston.parent / "applications" / "installed-application.bin"
        application.parent.mkdir()
        application.write_bytes(b"installed application")
        firmware_paths = (*firmware_identity_files(), firmware_requirement_file())
        firmware_paths[0].parent.mkdir(parents=True, exist_ok=True)
        for path in firmware_paths:
            path.write_text("current device state")

        status_code, archived = self.request("/api/storage/archive", {"name": "Lead preset before show"})
        self.assertEqual(status_code, 200)
        archive_name = archived["archive"]["name"]  # type: ignore[index]
        self.assertRegex(str(archive_name), r"^artemis-houston-Lead preset before show-\d{6}-\d{4}\.zip$")
        archive_path = self.files / str(archive_name)
        self.assertTrue(archive_path.is_file())
        with zipfile.ZipFile(archive_path) as archive:
            for relative, content in contents.items():
                self.assertEqual(archive.read(f"houston/data/groovebox/{relative}"), content)
            self.assertFalse(any(name.startswith("houston/data/groovebox/run") for name in archive.namelist()))
            self.assertFalse(any(name.endswith(application.name) for name in archive.namelist()))
            for path in firmware_paths:
                self.assertNotIn(f"houston/data/launchpad/{path.name}", archive.namelist())
        # Older backups could contain both PID manifests and another firmware identity.
        with zipfile.ZipFile(archive_path, "a") as archive:
            archive.writestr("houston/data/groovebox/run/audio-stack.json", runtime.read_bytes())
            for path in firmware_paths:
                archive.writestr(f"houston/data/launchpad/{path.name}", "stale archive state")
        for relative in contents:
            (groovebox / relative).unlink()

        source.write_text('{"name": "Changed"}', encoding="utf-8")
        status_code, restored = self.request("/api/storage/restore", {"archive": archive_name})
        self.assertEqual(status_code, 200)
        self.assertTrue(restored["ok"])
        self.assertEqual(source.read_text(encoding="utf-8"), '{"name": "Lead"}')
        for relative, content in contents.items():
            self.assertEqual((groovebox / relative).read_bytes(), content)
        self.assertFalse(runtime.exists())
        for path in firmware_paths:
            self.assertEqual(path.read_text(), "current device state")

        status_code, reset = self.request("/api/storage/delete-houston-data", {})
        self.assertEqual(status_code, 200)
        self.assertTrue(reset["ok"])
        self.assertFalse(source.exists())
        self.assertTrue((houston / "data").is_dir())

    def test_sd_restore_and_reset_leave_runtime_log_mount_in_place(self) -> None:
        data = self.root / "data/artemis/houston/data"
        logs = data / "logs"
        log = logs / "active.log"
        log.write_text("live")
        preset = data / "test.json"
        preset.write_text("original")
        with patch.object(Path, "is_mount", lambda path: path == logs):
            code, result = self.request("/api/storage/archive", {"name": "SD"})
            self.assertEqual(code, 200)
            name = result["archive"]["name"]
            with zipfile.ZipFile(self.files / name, "a") as archive:
                self.assertFalse(any(path.startswith("houston/data/logs/") for path in archive.namelist()))
                archive.writestr("houston/data/logs/active.log", b"old")
            preset.write_text("changed")
            self.assertEqual(self.request("/api/storage/restore", {"archive": name})[0], 200)
            self.assertEqual(preset.read_text(), "original")
            self.assertEqual(log.read_text(), "live")
            with patch.object(launchpad_main, "ssh_access_action", return_value={"available": True}), \
                 patch.object(launchpad_main, "forget_all_wifi"), \
                 patch.dict(os.environ, {"XDG_CONFIG_HOME": str(self.root / "config")}), \
                 patch.object(self.server, "request_shutdown_soon"):
                self.assertEqual(self.request("/api/storage/factory-reset", {})[0], 200)
            self.assertFalse(preset.exists())
            self.assertEqual(log.read_text(), "live")

    def test_full_reset_removes_personal_data_and_clears_browser_at_restart(self) -> None:
        houston = self.root / "data" / "artemis" / "houston"
        profile = houston / "data/launchpad/chromium-profile"
        profile.mkdir(parents=True)
        (profile / "Cookies").write_text("private")
        primary, backup = firmware_identity_files()
        records = {primary: '{"schema":1,"sha256":null}', backup: '{"schema":1,"sha256":"' + 'a' * 64 + '"}'}
        for path, record in records.items():
            path.write_text(record)
        (houston / "data" / "preset.json").write_text("private")
        (self.files / "Recordings" / "song.wav").write_text("private")
        config = self.root / "config"
        session_dir = config / "houston"
        session_dir.mkdir(parents=True)
        credentials = [session_dir / "tone3000-session.json", session_dir / ".tone3000-interrupted"]
        for path in credentials:
            path.write_text('{"refresh_token": "private"}')
        unrelated = session_dir / "settings.json"
        unrelated.write_text("{}")
        with patch.dict(os.environ, {"XDG_CONFIG_HOME": str(config)}), \
             patch.object(launchpad_main, "ssh_access_action", return_value={"available": True}) as ssh, \
             patch.object(launchpad_main, "forget_all_wifi") as wifi, \
             patch.object(self.server, "request_shutdown_soon") as restart:
            code, result = self.request("/api/storage/factory-reset", {})
        self.assertEqual(code, 200)
        self.assertTrue(result["ok"])
        ssh.assert_called_once_with("reset")
        wifi.assert_called_once()
        restart.assert_called_once()
        self.assertFalse((houston / "data" / "preset.json").exists())
        self.assertFalse((self.files / "Recordings" / "song.wav").exists())
        for path in credentials:
            self.assertFalse(path.exists())
        self.assertTrue(unrelated.exists())
        self.assertTrue((profile / "Cookies").exists())
        marker = houston.parent / ".factory-reset-browser-pending"
        self.assertTrue(marker.exists())
        with patch.object(launchpad_main, "terminate_launchpad_browser"):
            launchpad_main.complete_pending_browser_reset()
        self.assertFalse(profile.exists())
        for path, record in records.items():
            self.assertEqual(path.read_text(), record)
        self.assertFalse(marker.exists())

    def test_failed_full_reset_reports_failure_without_restarting(self) -> None:
        with patch.object(launchpad_main, "ssh_access_action", return_value={"available": True}), \
             patch.object(launchpad_main, "forget_all_wifi", side_effect=RuntimeError("Wi-Fi unavailable")), \
             patch.object(self.server, "request_shutdown_soon") as restart:
            code, result = self.request("/api/storage/factory-reset", {})
        self.assertEqual(code, 409)
        self.assertIn("Wi-Fi unavailable", result["message"])
        restart.assert_not_called()

    def test_browser_reset_retries_after_cleanup_error(self) -> None:
        marker = self.root / "data/artemis/.factory-reset-browser-pending"
        marker.write_text("pending")
        profile = self.root / "data/artemis/houston/data/launchpad/chromium-profile"
        profile.mkdir(parents=True)
        with patch.object(launchpad_main, "terminate_launchpad_browser"), \
             patch.object(launchpad_main.shutil, "rmtree", side_effect=OSError("busy")):
            with self.assertRaises(OSError):
                launchpad_main.complete_pending_browser_reset()
        self.assertTrue(marker.exists())

    def test_delete_houston_preserves_live_browser_profile(self) -> None:
        houston = self.root / "data" / "artemis" / "houston"
        profile = houston / "data/launchpad/chromium-profile"
        profile.mkdir(parents=True)
        (profile / "Cookies").write_text("session")
        (houston / "data" / "preset.json").write_text("preset")
        code, _ = self.request("/api/storage/delete-houston-data", {})
        self.assertEqual(code, 200)
        self.assertTrue((profile / "Cookies").exists())
        self.assertFalse((houston / "data" / "preset.json").exists())

    def test_houston_reset_and_legacy_restore_only_touch_user_data(self) -> None:
        houston = self.root / "data/artemis/houston"
        backup = houston / "switching-test-backups"
        backup.mkdir()
        (backup / "original").write_bytes(b"device backup")
        profile = houston / "data/launchpad/chromium-profile"
        profile.mkdir(parents=True)
        (profile / "Cookies").write_bytes(b"active session")
        profile_inode = profile.stat().st_ino
        preset = houston / "data/presets/lead.json"
        preset.parent.mkdir()
        preset.write_text("{}")
        status, result = self.request("/api/storage/archive", {"name": "My library"})
        self.assertEqual(status, 200, result)
        with zipfile.ZipFile(self.files / result["archive"]["name"]) as saved:
            self.assertIn("houston/data/presets/lead.json", saved.namelist())
            self.assertFalse(any("switching-test-backups" in p or "chromium-profile" in p for p in saved.namelist()))

        archive = self.files / "TEST_003.zip"
        with zipfile.ZipFile(archive, "w") as saved:
            saved.writestr("houston/switching-test-backups/original", b"x" * 1000)
            saved.writestr("houston/data/launchpad/chromium-profile/Cookies", b"obsolete")
            saved.writestr("houston/data/presets/lead.json", '{"name":"restored"}')

        backup.chmod(0o555)
        try:
            status, result = self.request("/api/storage/delete-houston-data", {})
        finally:
            backup.chmod(0o755)
        self.assertEqual(status, 200, result)
        self.assertFalse(preset.exists())
        self.assertTrue(archive.is_file())
        # Only the selected payload needs space on the data partition.
        with patch("webkiosk.user_archive.shutil.disk_usage",
                   return_value=SimpleNamespace(free=64 * 1024 ** 2 + 32)):
            status, result = self.request("/api/storage/restore", {"archive": archive.name})
        self.assertEqual(status, 200, result)
        self.assertEqual(json.loads(preset.read_text()), {"name": "restored"})
        self.assertEqual((backup / "original").read_bytes(), b"device backup")
        self.assertEqual(profile.stat().st_ino, profile_inode)
        self.assertEqual((profile / "Cookies").read_bytes(), b"active session")

    def test_replace_failure_recovers_previous_library(self) -> None:
        houston = self.root / "data/artemis/houston"
        old = houston / "data/library.json"
        old.write_text("original library")
        archive = self.files / "broken.zip"
        with zipfile.ZipFile(archive, "w") as saved:
            saved.writestr("houston/data/restored.json", "{}")
            # This file would overwrite an ancestor of the running browser profile.
            saved.writestr("houston/data/launchpad", "invalid")
        status, result = self.request("/api/storage/restore", {"archive": archive.name})
        self.assertFalse(result["ok"])
        self.assertGreaterEqual(status, 400)
        self.assertEqual(old.read_text(), "original library")
        self.assertFalse((houston / "data/restored.json").exists())
        self.assertFalse(list(houston.glob(".houston-rollback-*")))

    def test_storage_archive_requires_a_safe_backup_name(self) -> None:
        for name in ("", "../outside", "before/show"):
            with self.subTest(name=name):
                status_code, response = self.request("/api/storage/archive", {"name": name})
                self.assertEqual(status_code, 400)
                self.assertFalse(response["ok"])
        self.assertEqual(list(self.files.glob("artemis-houston-*.zip")), [])

    def test_storage_archives_can_be_renamed_and_deleted(self) -> None:
        houston = self.root / "data" / "artemis" / "houston"
        source = houston / "data" / "presets" / "lead.json"
        source.parent.mkdir(parents=True)
        source.write_text('{"name": "Lead"}', encoding="utf-8")
        status_code, archived = self.request("/api/storage/archive", {"name": "Before show"})
        self.assertEqual(status_code, 200)
        original = str(archived["archive"]["name"])  # type: ignore[index]

        status_code, renamed = self.request(
            "/api/storage/archive/rename",
            {"archive": original, "name": "After soundcheck"},
        )
        self.assertEqual(status_code, 200)
        new_name = str(renamed["archive"]["name"])  # type: ignore[index]
        self.assertEqual(new_name, "artemis-houston-After soundcheck.zip")
        self.assertFalse((self.files / original).exists())
        self.assertTrue((self.files / new_name).is_file())

        status_code, deleted = self.request(
            "/api/storage/archive/delete",
            {"archives": [new_name]},
        )
        self.assertEqual(status_code, 200)
        self.assertEqual(deleted["deletedCount"], 1)
        self.assertFalse((self.files / new_name).exists())

    def test_storage_archive_manager_rejects_unsafe_names(self) -> None:
        archive = self.files / "artemis-houston-safe.zip"
        with zipfile.ZipFile(archive, "w") as payload:
            payload.writestr("houston/data/presets/lead.json", "{}")
        outside = self.root / "outside.zip"
        outside.write_bytes(b"outside")

        status_code, response = self.request(
            "/api/storage/archive/rename",
            {"archive": archive.name, "name": "../outside"},
        )
        self.assertEqual(status_code, 400)
        self.assertFalse(response["ok"])
        status_code, response = self.request(
            "/api/storage/archive/delete",
            {"archives": ["../outside.zip"]},
        )
        self.assertEqual(status_code, 400)
        self.assertFalse(response["ok"])
        self.assertTrue(outside.exists())

    def test_storage_restore_rejects_unsafe_archive(self) -> None:
        archive = self.files / "artemis-houston-unsafe.zip"
        with zipfile.ZipFile(archive, "w") as payload:
            payload.writestr("houston/../../outside.txt", "nope")

        status_code, response = self.request("/api/storage/restore", {"archive": archive.name})
        self.assertEqual(status_code, 400)
        self.assertFalse(response["ok"])
        self.assertFalse((self.root / "outside.txt").exists())

    def test_api_rejects_escape_and_protected_category(self) -> None:
        status_code, payload = self.request(
            "/api/files/delete",
            {"category": "downloads", "path": "../protected"},
        )
        self.assertEqual(status_code, 400)
        self.assertFalse(payload["ok"])

        query = urlencode({"category": "system", "path": ""})
        status_code, payload = self.request(f"/api/files?{query}")
        self.assertEqual(status_code, 404)
        self.assertFalse(payload["ok"])

        (self.files / "Downloads" / "plain-file").write_bytes(b"file")
        status_code, payload = self.request(
            "/api/files/mkdir",
            {"category": "downloads", "directory": "plain-file", "name": "child"},
        )
        self.assertEqual(status_code, 400)
        self.assertFalse(payload["ok"])

        with patch.object(launchpad_main.FILE_MANAGER, "list", side_effect=OSError("disappeared")):
            query = urlencode({"category": "downloads", "path": ""})
            status_code, payload = self.request(f"/api/files?{query}")
        self.assertEqual(status_code, 409)
        self.assertFalse(payload["ok"])

    def test_storage_api_rejects_cross_origin_websites(self) -> None:
        local = {"Origin": self.base_url, "Sec-Fetch-Site": "same-origin"}
        query = urlencode({"category": "downloads", "path": ""})
        status_code, payload = self.request(f"/api/files?{query}", headers=local)
        self.assertEqual(status_code, 200)
        self.assertTrue(payload["ok"])

        external = {"Origin": "https://example.com", "Sec-Fetch-Site": "cross-site"}
        status_code, payload = self.request(f"/api/files?{query}", headers=external)
        self.assertEqual(status_code, 403)
        self.assertFalse(payload["ok"])

        status_code, payload = self.request(
            "/api/system/reboot",
            {},
            headers=external,
        )
        self.assertEqual(status_code, 403)
        self.assertFalse(payload["ok"])
        status_code, payload = self.request(
            "/api/system/power",
            {"action": "shutdown"},
            headers=external,
        )
        self.assertEqual(status_code, 403)
        self.assertFalse(payload["ok"])
        status_code, payload = self.request(
            "/api/usb-transfer/enable",
            {},
            headers=external,
        )
        self.assertEqual(status_code, 403)
        self.assertFalse(payload["ok"])
        status_code, payload = self.request(
            "/api/updates/release-notes/dismiss",
            {},
            headers=external,
        )
        self.assertEqual(status_code, 403)
        self.assertFalse(payload["ok"])
        status_code, payload = self.request(
            "/api/updates/firmware/flash",
            {},
            headers=external,
        )
        self.assertEqual(status_code, 403)
        self.assertFalse(payload["ok"])
        status_code, payload = self.request("/api/storage/archives", headers=external)
        self.assertEqual(status_code, 403)
        self.assertFalse(payload["ok"])
        status_code, payload = self.request("/api/storage/factory-reset", {}, headers=external)
        self.assertEqual(status_code, 403)
        self.assertFalse(payload["ok"])

    def test_active_consumer_blocks_usb_enable_and_home_releases_website(self) -> None:
        self.server.begin_storage_consumer("app:houston")
        status_code, payload = self.request("/api/usb-transfer/enable", {})
        self.assertEqual(status_code, 409)
        self.assertIn("app:houston", str(payload["message"]))
        self.server.complete_storage_consumer("app:houston")

        self.server.begin_storage_consumer("website:tone3000")
        status_code, _ = self.request("/api/kiosk/home", {"source": "test"})
        self.assertEqual(status_code, 200)
        self.assertEqual(self.server.storage_consumers, set())

    def test_webkiosk_favorite_appears_in_catalog(self) -> None:
        status_code, payload = self.request(
            "/api/websites/favorite",
            {
                "action": "add",
                "url": "https://example.com/useful/page#section",
                "title": "Useful Page",
            },
        )
        self.assertEqual(status_code, 200)
        self.assertTrue(payload["favorited"])
        self.assertTrue(payload["added"])

        status_code, catalog = self.request("/api/catalog")
        self.assertEqual(status_code, 200)
        saved = [website for website in catalog["websites"] if website["url"] == "https://example.com/useful/page"]
        self.assertEqual(len(saved), 1)
        self.assertEqual(saved[0]["title"], "Useful Page")

        status_code, payload = self.request(
            "/api/websites/favorite",
            {
                "action": "remove",
                "url": "https://example.com/a-different-page",
            },
        )
        self.assertEqual(status_code, 200)
        self.assertFalse(payload["favorited"])
        self.assertTrue(payload["removed"])

        status_code, catalog = self.request("/api/catalog")
        self.assertFalse(any(website["url"] == "https://example.com/useful/page" for website in catalog["websites"]))

    def test_wifi_status_endpoint_reports_connection_without_scanning(self) -> None:
        status = {"ok": True, "connected": True, "message": "Connected: Network"}
        with patch.object(launchpad_main, "current_wifi_status", return_value=status), \
                patch.object(launchpad_main, "wifi_snapshot") as scan:
            code, payload = self.request("/api/wifi/status")
        self.assertEqual(code, 200)
        self.assertEqual(payload, status)
        scan.assert_not_called()

    def test_wifi_ip_endpoint_reports_current_wifi_address(self) -> None:
        with patch.object(launchpad_main, "launchpad_ip_address", return_value="192.168.4.22"):
            status_code, payload = self.request("/api/wifi/ip")

        self.assertEqual(status_code, 200)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["ipAddress"], "192.168.4.22")

    def test_duplicate_houston_launch_is_rejected_while_startup_is_pending(self) -> None:
        launch_started = threading.Event()
        release_launch = threading.Event()
        first_response: list[tuple[int, dict[str, object]]] = []
        exit_callbacks: list[object] = []
        launch_options: dict[str, object] = {}

        def fake_launch(_app: object, **options: object) -> tuple[bool, str]:
            launch_options.update(options)
            exit_callbacks.append(options["on_exit"])
            launch_started.set()
            release_launch.wait(timeout=2)
            return True, "Houston started successfully."

        with patch.object(launchpad_main, "launch_application", side_effect=fake_launch):
            first_thread = threading.Thread(
                target=lambda: first_response.append(self.request("/api/apps/houston/launch", {})),
                daemon=True,
            )
            first_thread.start()
            self.assertTrue(launch_started.wait(timeout=1))

            status_code, payload = self.request("/api/apps/houston/launch", {})
            self.assertEqual(status_code, 409)
            self.assertIn("already starting or running", str(payload["message"]))

            release_launch.set()
            first_thread.join(timeout=2)
            self.assertFalse(first_thread.is_alive())

        self.assertEqual(first_response[0][0], 200)
        self.assertIs(launch_options["ready_probe"], launchpad_main.houston_runtime_ready)
        self.assertEqual(launch_options["startup_timeout_seconds"], 30)
        self.assertTrue(self.server.footswitch_handoff_suspended)

        exit_callback = exit_callbacks[0]
        self.assertTrue(callable(exit_callback))
        exit_callback(0)  # type: ignore[operator]
        self.assertFalse(self.server.footswitch_handoff_suspended)
        self.assertFalse(any(owner.startswith("app:houston:") for owner in self.server.storage_consumers))

    def test_failed_houston_launch_releases_handoff_and_keeps_launchpad_available(self) -> None:
        with patch.object(
            launchpad_main,
            "launch_application",
            return_value=(False, "Houston exited before startup completed."),
        ):
            status_code, payload = self.request("/api/apps/houston/launch", {})

        self.assertEqual(status_code, 400)
        self.assertFalse(payload["ok"])
        self.assertIn("exited before startup completed", str(payload["message"]))
        self.assertFalse(self.server.footswitch_handoff_suspended)
        self.assertFalse(any(owner.startswith("app:houston:") for owner in self.server.storage_consumers))

        catalog_status, catalog = self.request("/api/catalog")
        self.assertEqual(catalog_status, 200)
        self.assertIn("installerApps", catalog)
        self.assertEqual(
            [app["appId"] for app in catalog["installerApps"]],
            ["houston"] + (["terminal"] if launchpad_main.terminal_available() else []),
        )

    def test_groovebox_launch_reasserts_codec_route_and_waits_for_runtime(self) -> None:
        # This optional runtime is omitted from the shipping catalog.
        from dataclasses import replace
        app = replace(launchpad_main.APP_BY_ID["houston"], app_id="groovebox", title="Groovebox")
        self.enterContext(patch.dict(launchpad_main.APP_BY_ID, {"groovebox": app}))
        jack = SimpleNamespace(ok=True, stage="jack", message="JACK ready.", detail="")
        firmware = SimpleNamespace(ok=True, stage="firmware-route", message="Firmware route ready.", detail="")
        exit_callbacks: list[object] = []

        def fake_launch(_app: object, **options: object) -> tuple[bool, str]:
            exit_callbacks.append(options["on_exit"])
            self.assertIs(options["ready_probe"], launchpad_main.groovebox_runtime_ready)
            self.assertEqual(options["startup_timeout_seconds"], 60)
            return True, "Groovebox started successfully."

        with (
            patch.object(launchpad_main, "ensure_jack_server", return_value=jack) as ensure_jack,
            patch.object(launchpad_main, "apply_launchpad_firmware_audio_route", return_value=firmware) as apply_route,
            patch.object(launchpad_main, "launch_application", side_effect=fake_launch),
            patch.object(launchpad_main, "apply_launchpad_firmware_leds", return_value=SimpleNamespace(ok=True)),
        ):
            status_code, payload = self.request("/api/apps/groovebox/launch", {})

        self.assertEqual(status_code, 200)
        self.assertTrue(payload["ok"])
        ensure_jack.assert_called_once_with()
        apply_route.assert_called_once_with()
        self.assertTrue(self.server.footswitch_handoff_suspended)
        self.assertEqual(self.server.footswitch_handoff_owner, "Groovebox")

        exit_callback = exit_callbacks[0]
        self.assertTrue(callable(exit_callback))
        with patch.object(launchpad_main, "apply_launchpad_firmware_leds", return_value=SimpleNamespace(ok=True)):
            exit_callback(0)  # type: ignore[operator]
        self.assertFalse(self.server.footswitch_handoff_suspended)
        self.assertFalse(any(owner.startswith("app:groovebox:") for owner in self.server.storage_consumers))




    def test_houston_update_and_uninstall_are_not_supported(self) -> None:
        with patch.object(launchpad_main, "run_script_action") as run_script_action:
            for action in ("update", "uninstall"):
                with self.subTest(action=action):
                    status_code, payload = self.request(f"/api/apps/houston/{action}", {})
                    self.assertEqual(status_code, 400)
                    self.assertFalse(payload["ok"])
                    self.assertIn("managed by the Artemis system", str(payload["message"]))

        run_script_action.assert_not_called()

    def test_groovebox_update_and_uninstall_are_system_managed(self) -> None:
        # This optional runtime is omitted from the shipping catalog.
        from dataclasses import replace
        app = replace(launchpad_main.APP_BY_ID["houston"], app_id="groovebox", title="Groovebox")
        self.enterContext(patch.dict(launchpad_main.APP_BY_ID, {"groovebox": app}))
        with patch.object(launchpad_main, "run_script_action") as run_script_action:
            for action in ("update", "uninstall"):
                with self.subTest(action=action):
                    status_code, payload = self.request(f"/api/apps/groovebox/{action}", {})
                    self.assertEqual(status_code, 400)
                    self.assertFalse(payload["ok"])
                    self.assertIn("managed by the Artemis system", str(payload["message"]))

        run_script_action.assert_not_called()

    def test_catalog_uninstall_stubs_are_unavailable(self) -> None:
        with patch.object(launchpad_main, "run_script_action") as run_script_action:
            for app_id in ("guitarix", "mixing-station", "bosca-ceoil"):
                with self.subTest(app_id=app_id):
                    app = launchpad_main.APP_BY_ID[app_id]
                    self.assertFalse(launchpad_main.app_payload(app)["uninstallSupported"])
                    status, payload = self.request(f"/api/apps/{app_id}/uninstall", {})
                    self.assertEqual(status, 400)
                    self.assertFalse(payload["ok"])
        run_script_action.assert_not_called()

    def test_cpu_temperature_endpoint_returns_hottest_valid_reading(self) -> None:
        thermal_root = self.root / "thermal"
        first = thermal_root / "thermal_zone0"
        second = thermal_root / "thermal_zone1"
        first.mkdir(parents=True)
        second.mkdir(parents=True)
        (first / "temp").write_text("61250\n", encoding="utf-8")
        (second / "temp").write_text("59000\n", encoding="utf-8")
        with patch.object(launchpad_main.Path, "glob", return_value=[first / "temp", second / "temp"]):
            status_code, payload = self.request("/api/system/temperature")
        self.assertEqual(status_code, 200)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["temperatureC"], 61.25)

    def test_storage_report_and_background_update_endpoints(self) -> None:
        (self.files / "Downloads" / "song.wav").write_bytes(b"audio")
        report = {
            "ok": True,
            "userVolume": {"total": 100, "used": 25, "available": 75, "categories": [{"label": "Downloads", "size": 25, "color": "#000"}]},
            "dataPartition": {"total": 1000, "used": 400, "available": 600, "categories": []},
            "message": "Storage figures are read-only.",
        }
        with patch.object(launchpad_main, "storage_report", return_value=report):
            status_code, payload = self.request("/api/files/storage")
        self.assertEqual(status_code, 200)
        self.assertEqual(payload["userVolume"]["total"], 100)  # type: ignore[index]
        self.assertEqual(payload["userVolume"]["categories"][0]["label"], "Downloads")  # type: ignore[index]

        trash_file = self.files / ".Trashes" / "501" / "files" / "deleted.nam"
        trash_file.parent.mkdir(parents=True)
        trash_file.write_bytes(b"deleted")
        status_code, payload = self.request("/api/files/trash/empty", {})
        self.assertEqual(status_code, 200)
        self.assertTrue(payload["ok"])
        self.assertFalse(trash_file.exists())
        self.assertTrue((self.files / ".Trashes").is_dir())

        bundle = self.files / "Updates" / "artemis.raucb"
        bundle.write_bytes(b"bundle")
        job = {
            "id": "test-job",
            "active": True,
            "state": "starting",
            "bundle": bundle.name,
            "progress": None,
            "progressAvailable": False,
            "message": "Preparing signed update bundle…",
            "details": [],
            "startedAt": "2026-01-01T00:00:00Z",
            "finishedAt": None,
            "rebootRequired": False,
        }
        with patch.object(self.server.update_manager, "start", return_value=job):
            status_code, payload = self.request("/api/updates/install", {"path": bundle.name})
        self.assertEqual(status_code, 202)
        self.assertTrue(payload["update"]["active"])  # type: ignore[index]
        self.server.complete_storage_consumer("update:rauc")

        with patch.object(self.server.update_manager, "snapshot", return_value=job):
            status_code, payload = self.request("/api/updates/status")
        self.assertEqual(status_code, 200)
        self.assertEqual(payload["update"]["id"], "test-job")  # type: ignore[index]

        failed_job = {**job, "active": False, "state": "failed", "message": "RAUC rejected the bundle."}
        with patch.object(self.server.update_manager, "retry", return_value=job):
            status_code, payload = self.request("/api/updates/retry", {})
        self.assertEqual(status_code, 202)
        self.assertEqual(payload["message"], "Retrying the signed Artemis update bundle.")
        self.server.complete_storage_consumer("update:rauc")

        soft_job = {**job, "kind": "soft", "bundle": "Git soft update"}
        with patch.object(launchpad_main, "source_allowed", return_value=True), patch.object(self.server.update_manager, "start_soft_update", return_value=soft_job):
            status_code, payload = self.request("/api/updates/soft", {})
        self.assertEqual(status_code, 202)
        self.assertEqual(payload["update"]["kind"], "soft")  # type: ignore[index]
        self.assertIn("update:soft", self.server.storage_consumers)
        self.server.complete_storage_consumer("update:soft")

        firmware_job = {
            **job,
            "active": False,
            "state": "idle",
            "firmware": {
                "available": True,
                "active": True,
                "state": "flashing",
                "required": False,
                "pendingAfterReboot": False,
                "image": "artemis-fw_1_0.bin",
                "message": "Flashing firmware…",
                "details": [],
                "startedAt": "2026-01-01T00:00:00Z",
                "finishedAt": None,
            },
        }
        with patch.object(self.server.update_manager, "start_firmware", return_value=firmware_job):
            status_code, payload = self.request("/api/updates/firmware/flash", {})
        self.assertEqual(status_code, 202)
        self.assertTrue(payload["update"]["firmware"]["active"])  # type: ignore[index]
        self.assertIn("update:firmware", self.server.storage_consumers)
        self.assertTrue(self.server.footswitch_handoff_suspended)
        self.server.complete_firmware_update()

        release_job = {**job, "active": False, "state": "idle", "release": None}
        with patch.object(self.server.update_manager, "dismiss_release_announcement", return_value=release_job):
            status_code, payload = self.request("/api/updates/release-notes/dismiss", {})
        self.assertEqual(status_code, 200)
        self.assertEqual(payload["message"], "Release notes acknowledged.")

        reboot_job = {**failed_job, "state": "rebooting", "message": "Restarting Artemis into the installed update…"}
        with (
            patch.object(self.server.update_manager, "prepare_reboot", return_value=reboot_job),
            patch.object(launchpad_main, "request_update_reboot") as request_reboot,
        ):
            status_code, payload = self.request("/api/system/reboot", {})
        self.assertEqual(status_code, 202)
        self.assertEqual(payload["update"]["state"], "rebooting")  # type: ignore[index]
        request_reboot.assert_called_once_with()

    def test_system_power_endpoint_requests_only_supported_actions(self) -> None:
        running = {
            "action": "shutdown",
            "state": "running",
            "message": "Shutting down Artemis…",
            "isRunning": True,
        }
        with patch.object(self.server.power_manager, "request", return_value=running) as request_power:
            status_code, payload = self.request("/api/system/power", {"action": "shutdown"})

        self.assertEqual(status_code, 202)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["message"], "Shutting down Artemis…")
        request_power.assert_called_once_with("shutdown")

        status_code, payload = self.request("/api/system/power", {"action": "hibernate"})
        self.assertEqual(status_code, 400)
        self.assertFalse(payload["ok"])

        status_code, payload = self.request("/api/system/exit", {})
        self.assertEqual(status_code, 404)
        self.assertFalse(payload["ok"])

    def test_houston_can_read_and_save_keyboard_layout_but_external_sites_cannot(self):
        endpoint = "/api/system/keyboard-layout"
        houston = {"Origin": "http://127.0.0.1:5173", "Sec-Fetch-Site": "same-site"}
        preflight = Request(self.base_url + endpoint, method="OPTIONS", headers={
            **houston, "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        })
        with urlopen(preflight, timeout=3) as response:
            self.assertEqual(response.status, 204)
            self.assertEqual(response.headers["Access-Control-Allow-Origin"], "*")
        self.assertEqual(self.request(endpoint, headers=houston), (200, {"layout": "automatic"}))
        self.assertEqual(self.request(endpoint, {"layout": "azerty"}, headers=houston), (200, {"layout": "azerty"}))
        self.assertEqual(self.request(endpoint, headers=houston), (200, {"layout": "azerty"}))
        for headers in (
            {"Origin": "https://example.com", "Sec-Fetch-Site": "cross-site"},
            {"Origin": "http://127.0.0.1:9999", "Sec-Fetch-Site": "same-site"},
            {"Origin": "http://127.0.0.1:5173", "Sec-Fetch-Site": "cross-site"},
        ):
            with self.assertRaises(HTTPError) as denied:
                urlopen(Request(self.base_url + endpoint, method="OPTIONS", headers=headers), timeout=3)
            self.assertEqual(denied.exception.code, 403)
            self.assertEqual(self.request(endpoint, headers=headers)[0], 403)
            self.assertEqual(self.request(endpoint, {"layout": "dvorak"}, headers=headers)[0], 403)
        self.assertEqual(launchpad_main.device_language.read_keyboard_layout(), "azerty")

    def test_keyboard_layout_persists_and_rejects_invalid_values(self):
        endpoint = "/api/system/keyboard-layout"
        self.assertEqual(self.request(endpoint), (200, {"layout": "automatic"}))
        for layout in ("qwerty", "azerty", "dvorak", "alphabetical"):
            self.assertEqual(self.request(endpoint, {"layout": layout}), (200, {"layout": layout}))
            self.assertEqual(self.request(endpoint), (200, {"layout": layout}))
        self.assertEqual(self.request(endpoint, {"layout": "../invalid"})[0], 400)
        self.assertEqual(self.request(endpoint), (200, {"layout": "alphabetical"}))
        self.assertEqual(launchpad_main.device_language.keyboard_layout_file().read_text().strip(), "alphabetical")

    def test_device_language_is_stored_with_houston_device_settings(self):
        endpoint = "/api/system/language"
        self.assertEqual(self.request(endpoint), (200, {"language": "en"}))
        self.assertEqual(self.request(endpoint, {"language": "es"}), (200, {"language": "es"}))
        path = launchpad_main.device_language.language_file()
        self.assertEqual(path.read_text().strip(), "es")
        self.assertEqual(self.request(endpoint, {"language": "../en"})[0], 400)
        self.assertEqual(self.request(endpoint), (200, {"language": "es"}))

    def test_led_calibration_api(self) -> None:
        balance = {"red": 22, "green": 30, "blue": 17}
        with patch.object(self.server, "footswitch_uart_active", return_value=True), patch.object(launchpad_main.led_calibration, "apply", return_value={"ok": True, "whiteBalance": balance}) as apply:
            status, payload = self.request("/api/system/led-calibration", {"action": "preview", "whiteBalance": balance, "pattern": "white"})
            self.assertEqual(status, 200)
            apply.assert_called_once_with("preview", balance, "white", None, None, None, None)
        with patch.object(self.server, "footswitch_uart_active", return_value=False), patch.object(launchpad_main.led_calibration, "apply") as apply:
            status, _ = self.request("/api/system/led-calibration", {"action": "preview", "whiteBalance": balance})
            self.assertEqual(status, 409)
            apply.assert_not_called()
        with patch.object(self.server, "footswitch_uart_active", return_value=True), patch.object(self.server.update_manager, "snapshot", return_value={"active": True}), patch.object(launchpad_main.led_calibration, "apply") as apply:
            status, _ = self.request("/api/system/led-calibration", {"action": "save", "whiteBalance": balance})
            self.assertEqual(status, 409)
            apply.assert_not_called()

    def test_system_power_status_reports_manager_failure(self) -> None:
        failed = {
            "action": "restart",
            "state": "error",
            "message": "Unable to restart Artemis.",
            "isRunning": False,
        }
        with patch.object(self.server.power_manager, "snapshot", return_value=failed):
            status_code, payload = self.request("/api/system/power")

        self.assertEqual(status_code, 200)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["state"], "error")

    def test_system_power_is_blocked_during_update(self) -> None:
        active_update = {"active": True, "firmware": {"active": False}}
        with (
            patch.object(self.server.update_manager, "snapshot", return_value=active_update),
            patch.object(self.server.power_manager, "request") as request_power,
        ):
            status_code, payload = self.request("/api/system/power", {"action": "restart"})

        self.assertEqual(status_code, 409)
        self.assertFalse(payload["ok"])
        request_power.assert_not_called()

    def test_application_gate_fails_closed_for_installed_unmounted_storage(self) -> None:
        handler = object.__new__(launchpad_main.LaunchpadRequestHandler)
        handler._usb_status = lambda: {  # type: ignore[method-assign]
            "installed": True,
            "available": False,
            "mode": "local",
            "localMounted": False,
        }
        with self.assertRaises(launchpad_main.FileManagerLocked):
            handler._require_application_storage()

        handler._usb_status = lambda: {  # type: ignore[method-assign]
            "installed": False,
            "available": False,
            "mode": "unavailable",
            "localMounted": False,
        }
        self.assertEqual(handler._require_application_storage()["mode"], "unavailable")

if __name__ == "__main__":
    unittest.main()
