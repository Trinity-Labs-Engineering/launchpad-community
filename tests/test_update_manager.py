from __future__ import annotations

import io
import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from webkiosk.update_manager import UpdateJobError, UpdateManager


class UpdateManagerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.enterContext(patch("webkiosk.device_tools.source_allowed", return_value=True))
        self.verify_firmware = self.enterContext(patch("webkiosk.update_manager.restart_firmware_connection"))
        self.enterContext(patch("webkiosk.update_manager.append_json_log"))

    def test_soft_update_pulls_builds_reboots_and_announces_after_boot(self) -> None:
        class SuccessfulCommand:
            def __init__(self, output: str) -> None:
                self.stdout = io.StringIO(output)

            @staticmethod
            def wait() -> int:
                return 0

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for relative in ("update.sh", "src/houston/bin/build.sh", "src/launchpad/bin/build.sh"):
                path = root / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("#!/usr/bin/env bash\n", encoding="utf-8")
            (root / "RELEASE_NOTES.md").write_text("# Version Number\nArtemis-OS 2.0.0\nHouston 2\nLaunchpad 2\n# Changes\n- New sounds.\n")
            restarted = threading.Event()
            finished = threading.Event()
            environment = {
                "LAUNCHPAD_STATE_DIR": str(root / "state"),
                "LAUNCHPAD_BOOT_ID": "before-soft-update",
            }
            with patch.dict(os.environ, environment, clear=False):
                manager = UpdateManager(
                    repository_root=root,
                    on_soft_update_finished=finished.set,
                    on_soft_update_reboot=restarted.set,
                )
                manager._firmware["required"] = False
                with patch("webkiosk.update_manager.threading.Thread") as thread:
                    update = manager.start_soft_update()
                self.assertTrue(update["active"])
                self.assertEqual(update["kind"], "soft")
                worker = thread.call_args.kwargs["target"]

                commands = [
                    SuccessfulCommand("Submodule update complete.\n"),
                    SuccessfulCommand("Houston built.\n"),
                    SuccessfulCommand("Launchpad built.\n"),
                ]
                with patch("webkiosk.update_manager.subprocess.Popen", side_effect=commands) as popen:
                    worker()

                self.assertEqual(popen.call_count, 3)
                self.assertTrue(restarted.is_set())
                self.assertTrue(finished.is_set())
                self.assertEqual(manager.snapshot()["state"], "rebooting")
                self.assertTrue((root / "state" / "soft-update-complete.json").is_file())

            with patch.dict(os.environ, {**environment, "LAUNCHPAD_BOOT_ID": "after-soft-update"}, clear=False):
                after_reboot = UpdateManager(repository_root=root)
                self.assertTrue(after_reboot.snapshot()["softUpdateCompleted"])
                after_reboot._firmware["required"] = False
                self.assertEqual(after_reboot.claim_release_announcement()["release"]["changes"], ["New sounds."])
                self.assertFalse(UpdateManager(repository_root=root).snapshot()["softUpdateCompleted"])
                self.assertFalse((root / "state" / "soft-update-complete.json").exists())

    def test_soft_update_failure_does_not_reboot(self) -> None:
        class FailedCommand:
            stdout = io.StringIO("Git credentials unavailable.\n")

            @staticmethod
            def wait() -> int:
                return 1

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for relative in ("update.sh", "src/houston/bin/build.sh", "src/launchpad/bin/build.sh"):
                path = root / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("#!/usr/bin/env bash\n", encoding="utf-8")
            restarted = threading.Event()
            with patch.dict(os.environ, {"LAUNCHPAD_STATE_DIR": str(root / "state")}, clear=False):
                manager = UpdateManager(repository_root=root, on_soft_update_reboot=restarted.set)
                manager._state.update({"kind": "soft", "active": True, "state": "starting"})
                with patch("webkiosk.update_manager.subprocess.Popen", return_value=FailedCommand()):
                    manager._run_soft_update()
                update = manager.snapshot()
                self.assertEqual(update["state"], "failed")
                self.assertFalse(update["active"])
                self.assertIn("Git credentials unavailable", update["message"])
                self.assertFalse(restarted.is_set())

    def test_successful_rauc_install_schedules_firmware_for_the_next_boot(self) -> None:
        class SuccessfulInstall:
            stdout = io.StringIO("")

            @staticmethod
            def poll() -> int:
                return 0

            @staticmethod
            def wait() -> int:
                return 0

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            bundle = root / "artemis.raucb"
            bundle.write_bytes(b"bundle")
            with patch.dict(
                os.environ,
                {
                    "LAUNCHPAD_STATE_DIR": str(root / "state"),
                    "LAUNCHPAD_ARTEMIS_FW_ROOT": str(Path(__file__).resolve().parents[2] / "artemis-fw"),
                    "LAUNCHPAD_BOOT_ID": "install-boot",
                },
                clear=False,
            ):
                manager = UpdateManager()
                manager._bundle = bundle
                with (
                    patch("webkiosk.update_manager.start_update_install", return_value=SuccessfulInstall()),
                    patch("webkiosk.update_manager.rauc_update_status", return_value={"available": False}),
                ):
                    manager._run(bundle)

                update = manager.snapshot()
                self.assertEqual(update["state"], "succeeded")
                self.assertTrue(update["rebootRequired"])
                self.assertTrue(update["firmware"]["pendingAfterReboot"])
                self.assertTrue((root / "state" / "firmware-update-required.json").is_file())

    def test_post_rauc_firmware_requirement_waits_for_reboot_then_clears_after_flash(self) -> None:
        class SuccessfulFlash:
            stdout = io.StringIO("Erasing flash…\nWriting firmware…\n")

            @staticmethod
            def wait() -> int:
                return 0

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            environment = {
                "LAUNCHPAD_STATE_DIR": str(root / "state"),
                "LAUNCHPAD_ARTEMIS_FW_ROOT": str(Path(__file__).resolve().parents[2] / "artemis-fw"),
                "LAUNCHPAD_BOOT_ID": "boot-before-update",
            }
            with patch.dict(os.environ, environment, clear=False):
                manager = UpdateManager()
                manager._bundle = root / "artemis.raucb"
                manager._write_firmware_requirement()
                self.assertTrue(manager.snapshot()["firmware"]["pendingAfterReboot"])

            with patch.dict(os.environ, {**environment, "LAUNCHPAD_BOOT_ID": "boot-after-update"}, clear=False):
                manager = UpdateManager()
                firmware = manager.snapshot()["firmware"]
                self.assertTrue(firmware["required"])
                self.assertEqual(firmware["image"], "artemis-fw_1_0.bin")

                manager._state["release"] = {"detected": True, "version": "test"}
                with self.assertRaisesRegex(UpdateJobError, "required STM32 firmware"):
                    manager.dismiss_release_announcement()

                with patch("webkiosk.update_manager.threading.Thread") as thread:
                    started = manager.start_firmware()
                self.assertTrue(started["firmware"]["active"])
                thread.return_value.start.assert_called_once_with()

                with patch("webkiosk.update_manager.start_firmware_flash", return_value=SuccessfulFlash()):
                    manager._run_firmware()
                firmware = manager.snapshot()["firmware"]
                self.assertEqual(firmware["state"], "succeeded")
                self.assertFalse(firmware["required"])
                self.assertFalse((root / "state" / "firmware-update-required.json").exists())

    def test_manual_firmware_reflash_is_available_without_software_update(self) -> None:
        with tempfile.TemporaryDirectory() as temporary, patch.dict(
            os.environ,
            {
                "LAUNCHPAD_STATE_DIR": str(Path(temporary) / "state"),
                "LAUNCHPAD_ARTEMIS_FW_ROOT": str(Path(__file__).resolve().parents[2] / "artemis-fw"),
            },
            clear=False,
        ):
            manager = UpdateManager()
            self.assertEqual(manager.snapshot()["firmware"]["state"], "required")
            with patch("webkiosk.update_manager.threading.Thread") as thread:
                update = manager.start_firmware()
            self.assertEqual(update["firmware"]["state"], "flashing")
            thread.return_value.start.assert_called_once_with()

    def test_firmware_close_failure_prevents_flash_and_retry_succeeds(self) -> None:
        from contextlib import contextmanager
        calls = []
        @contextmanager
        def handoff():
            calls.append("release")
            if calls.count("release") == 1:
                raise RuntimeError("UART close failed")
            try:
                yield
            finally:
                calls.append("restore")
        class Process:
            stdout = io.StringIO("")
            def wait(self):
                calls.append("wait")
                return 0
        with tempfile.TemporaryDirectory() as temporary, patch.dict(os.environ, {"LAUNCHPAD_STATE_DIR": temporary, "LAUNCHPAD_ARTEMIS_FW_ROOT": str(Path(__file__).resolve().parents[2] / "artemis-fw")}):
            manager = UpdateManager(on_firmware_finished=lambda: calls.append("finished"))
            manager._firmware.update({"active": True, "required": True})
            with patch("webkiosk.update_manager.firmware_flash_exclusive", handoff), patch("webkiosk.update_manager.start_firmware_flash", return_value=Process()) as flash:
                manager._run_firmware()
                self.assertEqual(manager.snapshot()["firmware"]["state"], "failed")
                self.assertIn("UART close failed", manager.snapshot()["firmware"]["message"])
                flash.assert_not_called()
                manager._firmware["active"] = True
                manager._run_firmware()
                flash.assert_called_once()
            self.assertEqual(calls, ["release", "finished", "release", "wait", "restore", "finished"])
            self.assertEqual(manager.snapshot()["firmware"]["state"], "succeeded")

    def test_firmware_failure_and_spawn_exception_release_handoff(self) -> None:
        from contextlib import contextmanager
        events = []
        @contextmanager
        def handoff():
            events.append("acquired")
            try:
                yield
            finally:
                events.append("released")
        class FailedProcess:
            stdout = io.StringIO("Flash failed\n")
            def wait(self):
                return 1
        with tempfile.TemporaryDirectory() as temporary, patch.dict(os.environ, {"LAUNCHPAD_STATE_DIR": temporary, "LAUNCHPAD_ARTEMIS_FW_ROOT": str(Path(__file__).resolve().parents[2] / "artemis-fw")}):
            manager = UpdateManager(on_firmware_finished=lambda: events.append("finished"))
            with patch("webkiosk.update_manager.firmware_flash_exclusive", handoff), patch("webkiosk.update_manager.start_firmware_flash", side_effect=[FailedProcess(), RuntimeError("spawn failed")]):
                for message in ("Flash failed", "spawn failed"):
                    manager._firmware.update({"active": True, "required": False})
                    manager._run_firmware()
                    state = manager.snapshot()["firmware"]
                    self.assertEqual(state["state"], "failed")
                    self.assertTrue(state["required"])
                    self.assertFalse(state["active"])
                    self.assertIn(message, state["message"])
            self.assertEqual(events, ["acquired", "released", "finished"] * 2)

    def test_flasher_exit_zero_requires_a_response_before_recording_success(self) -> None:
        class Process:
            stdout = None

            def wait(self):
                return 0

        with tempfile.TemporaryDirectory() as temporary, patch.dict(os.environ, {
            "LAUNCHPAD_STATE_DIR": temporary,
            "LAUNCHPAD_ARTEMIS_FW_ROOT": str(Path(__file__).resolve().parents[2] / "artemis-fw"),
        }), patch("webkiosk.update_manager.start_firmware_flash", return_value=Process()):
            self.verify_firmware.side_effect = [RuntimeError("ACP timeout"), {}]
            manager = UpdateManager()
            manager._run_firmware()
            firmware = manager.snapshot()["firmware"]
            self.assertEqual(firmware["state"], "failed")
            self.assertTrue(firmware["required"])
            self.assertIn("ACP timeout", firmware["message"])
            self.assertTrue(UpdateManager().snapshot()["firmware"]["required"])

            manager._run_firmware()
            self.assertEqual(manager.snapshot()["firmware"]["state"], "succeeded")
            self.assertFalse(UpdateManager().snapshot()["firmware"]["required"])

    def test_firmware_identity_persists_across_slot_changes_and_failure(self) -> None:
        class Process:
            def __init__(self, code):
                self.stdout = io.StringIO("")
                self.code = code
            def wait(self):
                return self.code
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            slots = [root / "slot-a", root / "slot-b"]
            for slot in slots:
                image = slot / "stm32cube/artemis-fw/images/artemis-fw_1_0.bin"
                image.parent.mkdir(parents=True)
                image.write_bytes(b"firmware-a")
                tool = slot / "main.sh"
                tool.write_text("#!/bin/sh\n")
                tool.chmod(0o755)
            env = {"LAUNCHPAD_STATE_DIR": str(root / "shared"), "LAUNCHPAD_ARTEMIS_FW_ROOT": str(slots[0])}
            with patch.dict(os.environ, env):
                manager = UpdateManager()
                self.assertTrue(manager.snapshot()["firmware"]["required"])
                self.assertFalse(manager.snapshot()["firmware"]["identityKnown"])
                with patch("webkiosk.update_manager.start_firmware_flash", return_value=Process(0)):
                    manager._run_firmware()
                self.assertEqual(manager.snapshot()["firmware"]["state"], "succeeded")
                self.assertFalse(UpdateManager().snapshot()["firmware"]["required"])
                with patch.dict(os.environ, {"LAUNCHPAD_ARTEMIS_FW_ROOT": str(slots[1])}):
                    self.assertFalse(UpdateManager().snapshot()["firmware"]["required"])
                    (slots[1] / "stm32cube/artemis-fw/images/artemis-fw_1_0.bin").write_bytes(b"firmware-b")
                    changed = UpdateManager()
                    self.assertTrue(changed.snapshot()["firmware"]["required"])
                    with patch("webkiosk.update_manager.start_firmware_flash", return_value=Process(1)):
                        changed._run_firmware()
                    self.assertFalse(UpdateManager().snapshot()["firmware"]["identityKnown"])
                # A failed attempt invalidates the previously known identity in every slot.
                changed._identity_file().unlink()
                self.assertTrue(UpdateManager().snapshot()["firmware"]["required"])

    def test_firmware_identity_recovers_from_a_corrupt_primary_cache(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            image = root / "stm32cube/artemis-fw/images/artemis-fw_1_0.bin"
            image.parent.mkdir(parents=True)
            image.write_bytes(b"current firmware")
            tool = root / "main.sh"
            tool.write_text("#!/bin/sh\n")
            tool.chmod(0o755)
            state = root / "state"
            with patch.dict(os.environ, {
                "LAUNCHPAD_STATE_DIR": str(state),
                "LAUNCHPAD_ARTEMIS_FW_ROOT": str(root),
            }):
                manager = UpdateManager()
                digest = manager._image_digest(image)
                manager._record_firmware_identity(digest)
                manager._identity_file().write_text("truncated crash write")
                recovered = UpdateManager()
                self.assertFalse(recovered.snapshot()["firmware"]["required"])
                self.assertTrue(recovered.snapshot()["firmware"]["identityKnown"])
                self.assertEqual(json.loads(manager._identity_file().read_text())["sha256"], digest)

    def test_image_changed_during_flash_is_not_recorded(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            image = root / "stm32cube/artemis-fw/images/artemis-fw_1_0.bin"
            image.parent.mkdir(parents=True)
            image.write_bytes(b"before")
            (root / "main.sh").write_text("#!/bin/sh\n")
            (root / "main.sh").chmod(0o755)
            class Process:
                stdout = io.StringIO("")
                def wait(self):
                    image.write_bytes(b"after")
                    return 0
            with patch.dict(os.environ, {"LAUNCHPAD_STATE_DIR": str(root / "state"), "LAUNCHPAD_ARTEMIS_FW_ROOT": str(root)}):
                manager = UpdateManager()
                with patch("webkiosk.update_manager.start_firmware_flash", return_value=Process()):
                    manager._run_firmware()
                self.assertIn("changed while flashing", manager.snapshot()["firmware"]["message"])
                self.assertFalse(UpdateManager().snapshot()["firmware"]["identityKnown"])

    def test_failed_bundle_can_be_retried(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            bundle = Path(temporary) / "artemis.raucb"
            bundle.write_bytes(b"bundle")
            manager = UpdateManager()
            manager._firmware["required"] = False
            manager._bundle = bundle  # The preceding install retained this canonical candidate.
            manager._state = {"active": False, "state": "failed", "rebootRequired": False}

            with patch("webkiosk.update_manager.threading.Thread") as thread:
                update = manager.retry()

        self.assertTrue(update["active"])
        self.assertEqual(update["state"], "starting")
        self.assertEqual(update["details"][0]["message"], "Retry requested.")
        thread.return_value.start.assert_called_once_with()

    def test_restart_is_available_only_after_verified_success(self) -> None:
        manager = UpdateManager()
        with self.assertRaises(UpdateJobError):
            manager.prepare_reboot()

        manager._state = {"active": False, "state": "succeeded", "rebootRequired": True}
        update = manager.prepare_reboot()

        self.assertEqual(update["state"], "rebooting")
        self.assertFalse(update["rebootRequired"])

    def test_factory_inactive_slot_requires_evidence_before_recovery(self) -> None:
        rauc_status = {
            "available": True,
            "booted": "rootfs.0",
            "bootPrimary": "rootfs.0",
            "slots": [
                {"name": "rootfs.0", "state": "booted", "bootStatus": "good"},
                {"name": "rootfs.1", "state": "inactive", "bootStatus": "bad"},
            ],
        }
        with tempfile.TemporaryDirectory() as temp, patch("webkiosk.update_manager.rauc_slot_status", return_value=rauc_status), \
                patch("webkiosk.update_manager.UPDATE_ATTEMPT", Path(temp) / "attempt") as marker:
            self.assertIsNone(UpdateManager().snapshot()["recovery"])
            rauc_status["slots"][1]["bundleVersion"] = "1.1.1"
            self.assertIsNone(UpdateManager().snapshot()["recovery"])
            marker.write_text("invalid")
            self.assertIsNone(UpdateManager().snapshot()["recovery"])
            for index in (1, 0):
                rauc_status["booted"] = f"rootfs.{index}"
                for slot in rauc_status["slots"]:
                    slot["bootStatus"] = "good" if slot["name"] == rauc_status["booted"] else "bad"
                marker.write_text(json.dumps({"schema": 1, "target": f"rootfs.{1-index}", "bootId": "before",
                                              "version": "1.1.2", "buildId": "retry"}))
                with patch.dict(os.environ, LAUNCHPAD_BOOT_ID="before"):
                    self.assertIsNone(UpdateManager().snapshot()["recovery"])
                update = UpdateManager().snapshot()
                self.assertEqual(update["recovery"]["buildId"], "retry")
                rauc_status["slots"][1-index]["bootStatus"] = "good"
                self.assertIsNone(UpdateManager().snapshot()["recovery"])
        self.assertEqual(update["state"], "idle")
        self.assertTrue(update["recovery"]["detected"])
        self.assertEqual(update["recovery"]["bootedSlot"], "rootfs.0")
        self.assertEqual(update["recovery"]["failedSlot"], "rootfs.1")

    def test_verified_release_is_announced_once_after_healthy_boot(self) -> None:
        rauc_status = {
            "available": True,
            "booted": "rootfs.1",
            "bootPrimary": "rootfs.1",
            "slots": [
                {"name": "rootfs.0", "state": "inactive", "bootStatus": "good"},
                {"name": "rootfs.1", "state": "booted", "bootStatus": "good", "bundleVersion": "0.9.0"},
            ],
        }
        trial_status = {
            **rauc_status,
            "slots": [
                {"name": "rootfs.0", "state": "inactive", "bootStatus": "good"},
                {"name": "rootfs.1", "state": "booted", "bootStatus": "bad", "bundleVersion": "0.9.0"},
            ],
        }
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            notes = root / "release-notes.json"
            notes.write_text(
                json.dumps(
                    {
                        "schema": 1,
                        "version": "0.9.0",
                        "title": "What’s new",
                        "changes": ["Faster transfers.", "Clearer update recovery."],
                    }
                ),
                encoding="utf-8",
            )
            with patch.dict(
                os.environ,
                {"LAUNCHPAD_RELEASE_NOTES_FILE": str(notes), "LAUNCHPAD_STATE_DIR": str(root / "state")},
                clear=False,
            ):
                marker = root / "accepted-update"
                marker_patch = patch("webkiosk.update_manager.ACCEPTED_UPDATE", marker)
                marker_patch.start()
                self.addCleanup(marker_patch.stop)
                manager = UpdateManager()
                with patch("webkiosk.update_manager.rauc_slot_status", return_value=rauc_status):
                    self.assertIsNone(manager.snapshot()["release"])
                    self.assertIsNone(UpdateManager().snapshot()["release"])
                # During Houston autoboot the slot selector still points at the
                # fallback, and mark-good must wait for the real app to be ready.
                before_promotion = {**trial_status, "bootPrimary": "rootfs.0"}
                def boot_manager():
                    instance = UpdateManager()
                    instance._firmware.update(required=False, active=False, pendingAfterReboot=False)
                    return instance

                for invalid in (rauc_status, trial_status, {**before_promotion, "bootPrimary": ""},
                                {**before_promotion, "slots": [
                                    before_promotion["slots"][0],
                                    {**before_promotion["slots"][1], "bundleVersion": "older"},
                                ]}):
                    with patch("webkiosk.update_manager.rauc_slot_status", return_value=invalid):
                        self.assertIsNone(boot_manager().snapshot(houston_boot=True)["release"])
                with patch("webkiosk.update_manager.rauc_slot_status", return_value=before_promotion):
                    early = boot_manager()
                    self.assertIsNone(early.snapshot()["release"])
                    self.assertEqual(early.snapshot(houston_boot=True)["release"]["version"], "0.9.0")
                    with patch.dict(os.environ, {"LAUNCHPAD_BOOT_ID": "trial-boot"}):
                        self.assertTrue(early.claim_release_announcement()["release"])
                        self.assertIsNone(early.claim_release_announcement()["release"])
                        self.assertIsNone(boot_manager().snapshot(houston_boot=True)["release"])
                    firmware_boot = boot_manager()
                    firmware_boot._firmware["required"] = True
                    self.assertIsNone(firmware_boot.snapshot(houston_boot=True)["release"])
                marker.write_text("ordinary")
                with patch("webkiosk.update_manager.rauc_slot_status", return_value=rauc_status):
                    self.assertIsNone(UpdateManager().snapshot()["release"])
                marker.write_text("rootfs.1")
                with patch("webkiosk.update_manager.rauc_slot_status", return_value=trial_status):
                    self.assertIsNone(manager.snapshot()["release"])
                with patch("webkiosk.update_manager.rauc_slot_status", return_value=rauc_status):
                    update = manager.snapshot()
                self.assertTrue(update["release"]["detected"])
                self.assertEqual(update["release"]["version"], "0.9.0")
                self.assertEqual(update["release"]["changes"], ["Faster transfers.", "Clearer update recovery."])

                manager._firmware["required"] = False
                self.assertEqual(manager.claim_release_announcement()["release"], update["release"])
                self.assertIsNone(manager.claim_release_announcement()["release"])

                with patch("webkiosk.update_manager.rauc_slot_status", return_value=rauc_status):
                    after_restart = UpdateManager().snapshot()
                self.assertIsNone(after_restart["release"])

                with patch.dict(os.environ, {"LAUNCHPAD_BOOT_ID": "reinstalled"}), patch(
                    "webkiosk.update_manager.rauc_slot_status", return_value=rauc_status
                ):
                    self.assertIsNotNone(UpdateManager().snapshot()["release"])

                # A freshly built bundle can reuse both the filename and version.
                document = json.loads(notes.read_text())
                document.update(houstonVersion="Armstrong 2.3",
                                launchpadVersion="2.1", changes=[f"Change {i}" for i in range(12)])
                for build_id in ("build-one", "build-two"):
                    document["build_id"] = build_id
                    notes.write_text(json.dumps(document))
                    with patch("webkiosk.update_manager.rauc_slot_status", return_value=rauc_status):
                        manager = UpdateManager()
                        release = manager.snapshot()["release"]
                        self.assertEqual(release["changes"], document["changes"])
                        self.assertEqual(release["houstonVersion"], "Armstrong 2.3")
                        self.assertEqual(release["launchpadVersion"], "2.1")
                        manager._firmware["required"] = False
                        manager.dismiss_release_announcement()
                        self.assertIsNone(UpdateManager().snapshot()["release"])



if __name__ == "__main__":
    unittest.main()
