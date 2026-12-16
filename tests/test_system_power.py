from __future__ import annotations

import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path

from webkiosk.system_power import SystemPowerBusy, SystemPowerError, SystemPowerManager


class SystemPowerManagerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.script = Path(self.temporary.name) / "system_power.sh"
        self.script.write_text("#!/usr/bin/env bash\n", encoding="utf-8")

    def tearDown(self) -> None:
        self.temporary.cleanup()

    @staticmethod
    def wait_for_error(manager: SystemPowerManager) -> dict[str, object]:
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            status = manager.snapshot()
            if status["state"] == "error":
                return status
            time.sleep(0.01)
        raise AssertionError("Power manager did not report its failure")

    def test_rejects_duplicate_request_while_action_is_running(self) -> None:
        started = threading.Event()

        def successful_runner(*_args: object, **_kwargs: object) -> subprocess.CompletedProcess[str]:
            started.set()
            return subprocess.CompletedProcess([], 0, "", "")

        manager = SystemPowerManager(script_path=self.script, delay_seconds=0, runner=successful_runner)
        status = manager.request("shutdown")

        self.assertTrue(status["isRunning"])
        self.assertTrue(started.wait(timeout=1))
        with self.assertRaises(SystemPowerBusy):
            manager.request("restart")

    def test_failed_helper_unlocks_controls_and_surfaces_error(self) -> None:
        def failed_runner(*_args: object, **_kwargs: object) -> subprocess.CompletedProcess[str]:
            return subprocess.CompletedProcess([], 1, "", "permission denied")

        manager = SystemPowerManager(script_path=self.script, delay_seconds=0, runner=failed_runner)
        manager.request("restart")
        status = self.wait_for_error(manager)

        self.assertFalse(status["isRunning"])
        self.assertIn("Unable to restart Artemis", str(status["message"]))
        self.assertIn("permission denied", str(status["message"]))

    def test_restart_launchpad_uses_graceful_kiosk_callback(self) -> None:
        helper_called = threading.Event()
        finished = threading.Event()

        def successful_runner(*_args: object, **_kwargs: object) -> subprocess.CompletedProcess[str]:
            helper_called.set()
            return subprocess.CompletedProcess([], 0, "", "")

        manager = SystemPowerManager(
            script_path=self.script,
            delay_seconds=0,
            runner=successful_runner,
            restart_kiosk=finished.set,
        )
        status = manager.request("restart-kiosk")

        self.assertEqual(status["message"], "Restarting Launchpad…")
        self.assertTrue(finished.wait(timeout=1))
        self.assertFalse(helper_called.is_set())

    def test_restart_launchpad_requires_a_graceful_kiosk_callback(self) -> None:
        manager = SystemPowerManager(script_path=self.script)
        with self.assertRaises(SystemPowerError):
            manager.request("restart-kiosk")

    def test_rejects_unknown_action_and_missing_helper(self) -> None:
        manager = SystemPowerManager(script_path=self.script)
        with self.assertRaises(SystemPowerError):
            manager.request("hibernate")

        missing = SystemPowerManager(script_path=self.script.with_name("missing.sh"))
        with self.assertRaises(SystemPowerError):
            missing.request("shutdown")


if __name__ == "__main__":
    unittest.main()
