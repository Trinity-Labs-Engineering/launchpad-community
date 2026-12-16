from __future__ import annotations

import json
import hashlib
import os
import queue
import subprocess
import tempfile
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from webkiosk.artemis_footswitch import artemis_fw_root, firmware_flash_exclusive, restart_firmware_connection
from webkiosk.data_paths import firmware_identity_files, firmware_requirement_file, launchpad_state_dir
from webkiosk.launchpad_logging import append_json_log
from webkiosk.release_document import read_document
from webkiosk.release_notes import acknowledge_release, load_release_notes, release_acknowledged
from webkiosk.usb_transfer import UsbTransferError, rauc_slot_status, rauc_update_status, start_firmware_flash, start_update_install


class UpdateJobError(RuntimeError):
    pass


ACCEPTED_UPDATE = Path("/run/artemis-accepted-update")
UPDATE_ATTEMPT = Path("/data/rauc/artemis-attempt.json")
SOFT_UPDATE_STATE_FILE = "soft-update-complete.json"


def _timestamp() -> str:
    return datetime.now(tz=timezone.utc).isoformat().replace("+00:00", "Z")


class UpdateManager:
    """Coordinate RAUC software updates and STM32 firmware flashing."""

    def __init__(
        self,
        *,
        on_finished: Callable[[], None] | None = None,
        on_firmware_finished: Callable[[], None] | None = None,
        on_soft_update_finished: Callable[[], None] | None = None,
        on_soft_update_reboot: Callable[[], None] | None = None,
        repository_root: Path | None = None,
    ) -> None:
        self._lock = threading.RLock()
        self._on_finished = on_finished
        self._on_firmware_finished = on_firmware_finished
        self._on_soft_update_finished = on_soft_update_finished
        self._on_soft_update_reboot = on_soft_update_reboot
        configured_root = str(os.getenv("ARTEMIS_REPO_ROOT", "")).strip()
        self._repository_root = (
            repository_root
            or (Path(configured_root).expanduser() if configured_root else Path(__file__).resolve().parents[3])
        ).resolve()
        self._bundle: Path | None = None
        self._boot_recovery_checked = False
        self._boot_release_checked = False
        self._boot_release_deadline = time.monotonic() + 240
        self._state: dict[str, Any] = self._idle_state()
        self._firmware: dict[str, Any] = self._initial_firmware_state()
        self._load_soft_update_completion()

    @staticmethod
    def _idle_state() -> dict[str, Any]:
        return {
            "kind": "bundle",
            "active": False,
            "state": "idle",
            "bundle": "",
            "progress": None,
            "progressAvailable": False,
            "message": "No update is running.",
            "details": [],
            "startedAt": None,
            "finishedAt": None,
            "rebootRequired": False,
            "recovery": None,
            "release": None,
            "softUpdateCompleted": False,
        }

    def snapshot(self, *, houston_boot: bool = False) -> dict[str, Any]:
        self._refresh_boot_state(houston_boot=houston_boot)
        with self._lock:
            return {
                **self._state,
                "details": [dict(item) for item in self._state.get("details", [])],
                "firmware": {
                    **self._firmware,
                    "details": [dict(item) for item in self._firmware.get("details", [])],
                },
            }

    @staticmethod
    def _boot_id() -> str:
        configured = str(os.getenv("LAUNCHPAD_BOOT_ID", "")).strip()
        if configured:
            return configured
        try:
            return Path("/proc/sys/kernel/random/boot_id").read_text(encoding="utf-8").strip()
        except OSError:
            return ""

    @staticmethod
    def _firmware_requirement_file() -> Path:
        return firmware_requirement_file()

    @staticmethod
    def _soft_update_state_file() -> Path:
        return launchpad_state_dir() / SOFT_UPDATE_STATE_FILE

    def _load_soft_update_completion(self) -> None:
        try:
            payload = json.loads(self._soft_update_state_file().read_text(encoding="utf-8"))
        except (FileNotFoundError, OSError, ValueError):
            return
        if not isinstance(payload, dict) or payload.get("schema") != 1:
            return
        source_boot_id = str(payload.get("sourceBootId") or "")
        if not source_boot_id or source_boot_id == self._boot_id():
            return
        # Transfer the completed update to the first kiosk session of this boot.
        try:
            self._soft_update_state_file().unlink()
        except OSError:
            return
        try:
            notes = read_document(self._repository_root / "RELEASE_NOTES.md")
        except (OSError, ValueError):
            notes = None
        self._boot_release_checked = True
        self._state.update(
            {
                "kind": "soft",
                "softUpdateCompleted": True,
                "release": {"detected": True, "version": notes["osVersion"], **notes} if notes else None,
                "message": "Artemis restarted after applying a soft update from Git.",
                "finishedAt": str(payload.get("completedAt") or _timestamp()),
            }
        )

    def _write_soft_update_completion(self) -> None:
        destination = self._soft_update_state_file()
        destination.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary_name = tempfile.mkstemp(prefix=".soft-update-complete.", dir=destination.parent)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as temporary:
                json.dump(
                    {
                        "schema": 1,
                        "sourceBootId": self._boot_id(),
                        "completedAt": _timestamp(),
                    },
                    temporary,
                )
                temporary.write("\n")
                temporary.flush()
                os.fsync(temporary.fileno())
            os.chmod(temporary_name, 0o600)
            os.replace(temporary_name, destination)
        finally:
            try:
                os.unlink(temporary_name)
            except FileNotFoundError:
                pass

    def dismiss_soft_update_announcement(self) -> dict[str, Any]:
        with self._lock:
            if not self._state.get("softUpdateCompleted"):
                raise UpdateJobError("There is no soft update announcement to dismiss.")
        try:
            self._soft_update_state_file().unlink()
        except FileNotFoundError:
            pass
        except OSError as exc:
            raise UpdateJobError(f"Unable to save the soft update announcement dismissal: {exc}") from exc
        with self._lock:
            self._state["softUpdateCompleted"] = False
            if self._state.get("state") == "idle":
                self._state["kind"] = "bundle"
        return self.snapshot()

    @staticmethod
    def _firmware_image() -> Path | None:
        image = artemis_fw_root() / "stm32cube" / "artemis-fw" / "images" / "artemis-fw_1_0.bin"
        return image if image.is_file() and not image.is_symlink() else None

    @staticmethod
    def _image_digest(image: Path) -> str:
        digest = hashlib.sha256()
        with image.open("rb") as source:
            for chunk in iter(lambda: source.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()

    @staticmethod
    def _identity_file() -> Path:
        return firmware_identity_files()[0]

    @staticmethod
    def _identity_backup_file() -> Path:
        return firmware_identity_files()[1]

    def _record_firmware_identity(self, digest: str | None) -> None:
        # Clear both copies before touching the STM32 so a damaged primary file
        # cannot resurrect an identity from before an interrupted flash.
        self._write_firmware_identity(self._identity_file(), digest)
        self._write_firmware_identity(self._identity_backup_file(), digest)

    @staticmethod
    def _write_firmware_identity(destination: Path, digest: str | None) -> None:
        destination.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix=".firmware-identity.", dir=destination.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as output:
                json.dump({"schema": 1, "sha256": digest}, output)
                output.write("\n")
                output.flush()
                os.fsync(output.fileno())
            os.chmod(temporary, 0o600)
            os.replace(temporary, destination)
            directory = os.open(destination.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)

    def _initial_firmware_state(self) -> dict[str, Any]:
        image = self._firmware_image()
        tool = artemis_fw_root() / "main.sh"
        available = image is not None and tool.is_file() and os.access(tool, os.X_OK)
        stored = None
        primary_identity_valid = False
        primary_explicitly_invalidated = False
        try:
            identity = json.loads(self._identity_file().read_text(encoding="utf-8"))
            candidate = identity.get("sha256") if identity.get("schema") == 1 else None
            primary_explicitly_invalidated = identity.get("schema") == 1 and candidate is None
            if isinstance(candidate, str) and len(candidate) == 64 and all(c in "0123456789abcdef" for c in candidate):
                stored = candidate
                primary_identity_valid = True
        except (OSError, ValueError, AttributeError):
            pass
        if stored is None and not primary_explicitly_invalidated:
            try:
                identity = json.loads(self._identity_backup_file().read_text(encoding="utf-8"))
                candidate = identity.get("sha256") if identity.get("schema") == 1 else None
                if isinstance(candidate, str) and len(candidate) == 64 and all(c in "0123456789abcdef" for c in candidate):
                    stored = candidate
                    # Repair the primary cache while the recovered value is
                    # known to match the currently packaged image below.
            except (OSError, ValueError, AttributeError):
                pass
        try:
            current = self._image_digest(image) if image else None
        except OSError:
            current = None
            available = False
        unknown = stored is None
        required = not current or unknown or current != stored
        if stored is not None and current == stored and not primary_identity_valid:
            try:
                self._record_firmware_identity(stored)
            except OSError:
                pass
        pending_after_reboot = False
        try:
            payload = json.loads(self._firmware_requirement_file().read_text(encoding="utf-8"))
            source = str(payload.get("sourceBootId") or "")
            pending_after_reboot = bool(source and source == self._boot_id())
        except (OSError, ValueError, AttributeError):
            pass
        if pending_after_reboot:
            required = False
            state = "pending-reboot"
            message = "Restart into the new Artemis system; its firmware will be checked after startup."
        elif required:
            state = "required"
            message = ("The flashed firmware identity is unknown. Flash the current firmware to establish it." if unknown else "The current firmware image differs from the last successfully flashed image.") if current else "The current firmware image cannot be read; firmware identity cannot be verified."
        elif available:
            state = "idle"
            message = "The current firmware image matches the last successfully flashed image."
        else:
            state = "unavailable"
            message = "No flashable Artemis firmware image is available in the current system."
        return {"available": available, "active": False, "state": state, "required": required,
                "pendingAfterReboot": pending_after_reboot, "image": image.name if image else "",
                "identityKnown": not unknown, "message": message, "details": [], "startedAt": None, "finishedAt": None}

    def _write_firmware_requirement(self) -> None:
        destination = self._firmware_requirement_file()
        destination.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary_name = tempfile.mkstemp(prefix=".firmware-update-required.", dir=destination.parent)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as temporary:
                json.dump(
                    {
                        "schema": 1,
                        "sourceBootId": self._boot_id(),
                        "bundle": self._bundle.name if self._bundle is not None else "",
                        "createdAt": _timestamp(),
                    },
                    temporary,
                )
                temporary.write("\n")
                temporary.flush()
                os.fsync(temporary.fileno())
            os.chmod(temporary_name, 0o600)
            os.replace(temporary_name, destination)
        finally:
            try:
                os.unlink(temporary_name)
            except FileNotFoundError:
                pass

        with self._lock:
            self._firmware.update(
                {
                    "state": "pending-reboot",
                    "required": False,
                    "pendingAfterReboot": True,
                    "message": "Restart into the new Artemis system; its firmware will be checked after startup.",
                }
            )

    def _clear_firmware_requirement(self) -> None:
        try:
            self._firmware_requirement_file().unlink()
        except FileNotFoundError:
            pass

    def start_firmware(self) -> dict[str, Any]:
        with self._lock:
            if self._state.get("active"):
                raise UpdateJobError("Wait for the RAUC software update to finish before flashing STM32 firmware.")
            if self._firmware.get("active"):
                raise UpdateJobError("An STM32 firmware update is already in progress.")
            if self._firmware.get("pendingAfterReboot"):
                raise UpdateJobError("Restart into the newly installed Artemis system before flashing its STM32 firmware.")
            if not self._firmware.get("available"):
                raise UpdateJobError("The current Artemis system does not contain a flashable firmware image.")
            self._firmware.update(
                {
                    "active": True,
                    "state": "flashing",
                    "message": f"Preparing to flash {self._firmware.get('image') or 'the STM32 firmware image'}…",
                    "details": [{"at": _timestamp(), "message": "Firmware reflash requested.", "source": "artemis-fw"}],
                    "startedAt": _timestamp(),
                    "finishedAt": None,
                }
            )
        try:
            threading.Thread(target=self._run_firmware, daemon=True, name="artemis-stm32-update").start()
        except Exception as exc:
            with self._lock:
                self._firmware.update({"active": False, "state": "failed", "message": str(exc), "finishedAt": _timestamp()})
            raise UpdateJobError(f"Unable to start firmware update: {exc}") from exc
        return self.snapshot()

    def _add_firmware_detail(self, message: str) -> None:
        cleaned = str(message or "").strip()
        if not cleaned:
            return
        if not cleaned.startswith(("Writing:", "Reading:")):
            append_json_log("storage", "firmware_flash_detail", bootId=self._boot_id(), message=cleaned)
        with self._lock:
            details = self._firmware.setdefault("details", [])
            if details and details[-1].get("message") == cleaned:
                return
            details.append({"at": _timestamp(), "message": cleaned, "source": "artemis-fw"})
            del details[:-14]

    def _run_firmware(self) -> None:
        try:
            with firmware_flash_exclusive():
                image = self._firmware_image()
                if image is None:
                    raise UpdateJobError("The firmware image is unavailable.")
                digest = self._image_digest(image)
                # A crash or failed flash leaves the actual device contents unknown.
                self._record_firmware_identity(None)
                with self._lock:
                    self._firmware.update({"required": True, "identityKnown": False})
                process = start_firmware_flash(digest)
                last_output = ""
                try:
                    if process.stdout is not None:
                        for line in process.stdout:
                            self._add_firmware_detail(line)
                            if line.strip():
                                last_output = line.strip()
                    result = process.wait()
                except BaseException:
                    # Never release the UART while a spawned flasher may still own it.
                    if process.poll() is None:
                        process.kill()
                    process.wait()
                    raise
                if result != 0:
                    raise UpdateJobError(last_output or f"STM32 firmware flasher exited with status {result}.")

                if self._image_digest(image) != digest:
                    raise UpdateJobError("The firmware image changed while flashing; its identity is unknown.")
                self._add_firmware_detail("Checking that the flashed firmware responds.")
                try:
                    restart_firmware_connection(timeout=0.5, retries=3)
                except Exception as exc:
                    raise UpdateJobError(f"The flashed STM32 firmware did not respond: {exc}") from exc
                self._record_firmware_identity(digest)
                self._clear_firmware_requirement()
            with self._lock:
                self._firmware.update(
                    {
                        "active": False,
                        "state": "succeeded",
                        "required": False,
                        "identityKnown": True,
                        "pendingAfterReboot": False,
                        "message": f"STM32 firmware flashed successfully from {self._firmware.get('image') or 'the current image'}.",
                        "finishedAt": _timestamp(),
                    }
                )
            self._add_firmware_detail("Firmware flashing completed successfully.")
        except Exception as exc:
            with self._lock:
                self._firmware.update(
                    {
                        "active": False,
                        "state": "failed",
                        "message": str(exc),
                        "finishedAt": _timestamp(),
                    }
                )
            self._add_firmware_detail(str(exc))
        finally:
            if self._on_firmware_finished is not None:
                self._on_firmware_finished()

    def _refresh_boot_state(self, *, houston_boot: bool = False) -> None:
        """Report a safe rollback or a verified first boot of an update."""
        with self._lock:
            check_recovery = not self._boot_recovery_checked
            check_release = not self._boot_release_checked
            accepted = None
            if check_release:
                try:
                    accepted = ACCEPTED_UPDATE.read_text().strip()
                except OSError:
                    # The health service may still be waiting for the UI to render.
                    self._boot_release_checked = time.monotonic() >= self._boot_release_deadline
                if accepted == "ordinary":
                    self._boot_release_checked = True
            check_trial = (houston_boot and not self._boot_release_checked and not accepted
                           and not self._firmware.get("required") and not self._firmware.get("active")
                           and not self._firmware.get("pendingAfterReboot"))
            if not check_recovery and not check_trial and (not accepted or self._boot_release_checked):
                return

        status = rauc_slot_status()
        booted = status.get("booted")
        slots = status.get("slots") or []
        booted_slot = next((slot for slot in slots if isinstance(slot, dict) and slot.get("name") == booted), None)
        if not status.get("available") or not booted or not booted_slot:
            with self._lock:
                self._boot_recovery_checked = True
                if time.monotonic() >= self._boot_release_deadline:
                    self._boot_release_checked = True
            return

        # On a Pi tryboot, the newly installed slot is running while the selector
        # still points to the known-good fallback. This read-only check lets
        # Houston present the notes while the independent health gate is running.
        primary = status.get("bootPrimary")
        trial = (check_trial and {booted, primary} == {"rootfs.0", "rootfs.1"}
                 and booted_slot.get("bootStatus") == "bad"
                 and any(slot.get("name") == primary and slot.get("bootStatus") == "good"
                         for slot in slots if isinstance(slot, dict)))
        release_notes = load_release_notes() if trial or (accepted and accepted != "ordinary") else None
        with self._lock:
            if check_recovery:
                self._boot_recovery_checked = True
                failed_slot = next(
                    (
                        item
                        for item in slots
                        if isinstance(item, dict)
                        and item.get("name") != booted
                        and item.get("bootStatus") == "bad"
                    ),
                    None,
                )
                if booted_slot.get("bootStatus") == "good" and failed_slot and self._state.get("state") == "idle":
                    # A factory card has a deliberately untried, bad slot.
                    # Version metadata alone is also present on some factory slots.
                    failed_name = failed_slot.get("name")
                    try:
                        attempt = json.loads(UPDATE_ATTEMPT.read_text())
                    except (OSError, ValueError):
                        attempt = None
                    matching = (isinstance(attempt, dict) and attempt.get("schema") == 1
                                and attempt.get("target") == failed_name and attempt.get("bootId")
                                and attempt.get("bootId") != self._boot_id() and attempt.get("version"))
                    if matching or failed_slot.get("installStatus") == "failed":
                        version = attempt["version"] if matching else failed_slot.get("bundleVersion", "The update")
                        self._state["recovery"] = {
                            "detected": True, "bootedSlot": booted, "failedSlot": failed_name,
                            "buildId": attempt.get("buildId", "") if matching else "",
                            "message": f"{version} did not complete on {failed_name}. Artemis is running {booted}. Check the update and try again.",
                        }
                    else:
                        self._state["inactiveSlot"] = {"name": failed_name, "bootStatus": "bad"}

            if (not accepted and not trial) or self._boot_release_checked:
                return
            if accepted and accepted != booted:
                self._boot_release_checked = True
                return
            if (not release_notes or booted_slot.get("bundleVersion") != release_notes["version"]
                    or (not trial and booted_slot.get("bootStatus") != "good")):
                self._boot_release_checked = time.monotonic() >= self._boot_release_deadline
                return
            if self._state.get("state") != "idle":
                return
            if not release_acknowledged(release_notes, self._boot_id()):
                self._state["release"] = {"detected": True, **release_notes}
            self._boot_release_checked = True

    def claim_release_announcement(self) -> dict[str, Any]:
        """Give the foreground UI the announcement once, including across kiosk restarts."""
        self._refresh_boot_state()
        with self._lock:
            release = self._state.get("release")
            if self._firmware.get("required") or self._firmware.get("active") or self._state.get("active"):
                return {"release": None, "pending": bool(release) or not self._boot_release_checked}
            if release:
                if self._state.get("softUpdateCompleted"):
                    self._state["softUpdateCompleted"] = False
                    self._state["release"] = None
                else:
                    self.dismiss_release_announcement()
            return {"release": release, "pending": not self._boot_release_checked}

    def dismiss_release_announcement(self) -> dict[str, Any]:
        with self._lock:
            if self._firmware.get("required"):
                raise UpdateJobError("Flash the required STM32 firmware before dismissing this Artemis update.")
            release = self._state.get("release")
            if not isinstance(release, dict) or not release.get("version"):
                raise UpdateJobError("There is no release announcement to dismiss.")
            try:
                acknowledge_release(release, self._boot_id())
            except OSError as exc:
                raise UpdateJobError(f"Unable to save release announcement state: {exc}") from exc
            self._state["release"] = None
            self._boot_release_checked = True
        return self.snapshot()

    def start(self, bundle: Path) -> dict[str, Any]:
        return self._start(bundle, retry=False)

    def retry(self) -> dict[str, Any]:
        with self._lock:
            if self._state.get("active"):
                raise UpdateJobError("An Artemis update is already in progress.")
            if self._state.get("state") != "failed" or self._bundle is None:
                raise UpdateJobError("There is no failed update available to retry.")
            bundle = self._bundle
        if bundle.is_symlink() or not bundle.is_file():
            raise UpdateJobError("The previous update bundle is no longer available. Select it again from Updates.")
        return self._start(bundle, retry=True)

    def prepare_reboot(self) -> dict[str, Any]:
        with self._lock:
            if self._state.get("active") or not self._state.get("rebootRequired") or self._state.get("state") != "succeeded":
                raise UpdateJobError("Restart is available only after a successful Artemis update.")
            self._state.update(
                {
                    "state": "rebooting",
                    "message": "Restarting Artemis into the installed update…",
                    "rebootRequired": False,
                }
            )
            return self.snapshot()

    def start_soft_update(self) -> dict[str, Any]:
        from webkiosk.device_tools import source_allowed, UNAVAILABLE
        if not source_allowed():
            raise UpdateJobError(UNAVAILABLE)
        update_script = self._repository_root / "update.sh"
        build_scripts = (
            self._repository_root / "src" / "houston" / "bin" / "build.sh",
            self._repository_root / "src" / "launchpad" / "bin" / "build.sh",
        )
        missing = [path for path in (update_script, *build_scripts) if not path.is_file()]
        if missing:
            raise UpdateJobError(f"Soft update helper is unavailable: {missing[0]}")
        with self._lock:
            if self._state.get("active"):
                raise UpdateJobError("An Artemis update is already in progress.")
            if self._firmware.get("active"):
                raise UpdateJobError("Wait for STM32 firmware flashing to finish before starting a soft update.")
            if self._firmware.get("required") or self._firmware.get("pendingAfterReboot"):
                raise UpdateJobError("Complete the pending Artemis update before starting a soft update.")
            self._bundle = None
            self._state = {
                "id": uuid.uuid4().hex,
                "kind": "soft",
                "active": True,
                "state": "starting",
                "bundle": "Git soft update",
                "progress": None,
                "progressAvailable": False,
                "message": "Preparing to update Artemis source from Git…",
                "details": [{"at": _timestamp(), "message": "Soft update requested.", "source": "artemis"}],
                "startedAt": _timestamp(),
                "finishedAt": None,
                "rebootRequired": False,
                "recovery": None,
                "release": None,
                "softUpdateCompleted": False,
            }
        threading.Thread(target=self._run_soft_update, daemon=True, name="artemis-soft-update").start()
        return self.snapshot()

    def _run_soft_update_command(self, command: list[str], *, state: str, message: str, source: str) -> None:
        with self._lock:
            self._state.update({"state": state, "message": message})
        self._add_detail(message, source="artemis")
        environment = os.environ.copy()
        from webkiosk.device_tools import source_allowed, UNAVAILABLE
        if not source_allowed():
            raise UpdateJobError(UNAVAILABLE)
        environment.setdefault("GIT_TERMINAL_PROMPT", "0")
        environment.setdefault("GIT_SSH_COMMAND", "ssh -o BatchMode=yes")
        process = subprocess.Popen(
            command,
            cwd=str(self._repository_root),
            env=environment,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        if process.stdout is not None:
            for line in process.stdout:
                self._add_detail(line, source=source)
        result = process.wait()
        if result != 0:
            with self._lock:
                details = list(self._state.get("details", []))
            detail = str(details[-1].get("message") if details else "").strip()
            raise UpdateJobError(detail or f"{message.rstrip('…')} failed with exit status {result}.")

    def _run_soft_update(self) -> None:
        try:
            self._run_soft_update_command(
                ["bash", str(self._repository_root / "update.sh")],
                state="updating",
                message="Pulling Artemis submodule updates from Git…",
                source="git",
            )
            self._run_soft_update_command(
                ["bash", str(self._repository_root / "src" / "houston" / "bin" / "build.sh")],
                state="building",
                message="Rebuilding Houston…",
                source="houston",
            )
            self._run_soft_update_command(
                ["bash", str(self._repository_root / "src" / "launchpad" / "bin" / "build.sh")],
                state="building",
                message="Rebuilding Launchpad…",
                source="launchpad",
            )
            self._write_soft_update_completion()
            with self._lock:
                self._state.update(
                    {
                        "active": True,
                        "state": "rebooting",
                        "message": "Soft update installed successfully. Restarting Artemis…",
                        "finishedAt": _timestamp(),
                    }
                )
            self._add_detail("Soft update installed successfully; restart requested.", source="artemis")
            if self._on_soft_update_reboot is None:
                raise UpdateJobError("The system restart helper is unavailable.")
            self._on_soft_update_reboot()
        except (OSError, subprocess.SubprocessError, UpdateJobError) as exc:
            with self._lock:
                self._state.update(
                    {
                        "active": False,
                        "state": "failed",
                        "message": str(exc),
                        "finishedAt": _timestamp(),
                    }
                )
            self._add_detail(str(exc), source="artemis")
        finally:
            if self._on_soft_update_finished is not None:
                self._on_soft_update_finished()

    def _start(self, bundle: Path, *, retry: bool) -> dict[str, Any]:
        with self._lock:
            if self._state.get("active"):
                raise UpdateJobError("An Artemis update is already in progress.")
            if self._firmware.get("active"):
                raise UpdateJobError("Wait for STM32 firmware flashing to finish before installing a software update.")
            if self._firmware.get("required"):
                raise UpdateJobError("Complete the required STM32 firmware update before installing another software update.")
            if self._firmware.get("pendingAfterReboot"):
                raise UpdateJobError("Restart into the installed Artemis system before starting another software update.")
            self._bundle = bundle
            self._state = {
                "id": uuid.uuid4().hex,
                "kind": "bundle",
                "active": True,
                "state": "starting",
                "bundle": bundle.name,
                "progress": None,
                "progressAvailable": False,
                "message": "Preparing signed update bundle…",
                "details": [{"at": _timestamp(), "message": "Retry requested." if retry else "Update requested.", "source": "artemis"}],
                "startedAt": _timestamp(),
                "finishedAt": None,
                "rebootRequired": False,
                "recovery": None,
                "release": None,
                "softUpdateCompleted": False,
            }
        threading.Thread(target=self._run, args=(bundle,), daemon=True, name="artemis-rauc-update").start()
        return self.snapshot()

    def _add_detail(self, message: str, *, source: str, percent: int | None = None) -> None:
        cleaned = str(message or "").strip()
        if not cleaned:
            return
        with self._lock:
            details = self._state.setdefault("details", [])
            previous = details[-1] if details else {}
            if previous.get("message") == cleaned and previous.get("percent") == percent:
                return
            item: dict[str, Any] = {"at": _timestamp(), "message": cleaned, "source": source}
            if percent is not None:
                item["percent"] = percent
            details.append(item)
            del details[:-14]

    def _apply_rauc_progress(self) -> None:
        status = rauc_update_status()
        if not status.get("available") or status.get("operation") != "installing":
            return
        message = str(status.get("progressMessage") or "Installing update…")
        percent = status.get("percent")
        if not isinstance(percent, int):
            return
        with self._lock:
            if not self._state.get("active"):
                return
            self._state.update(
                {
                    "state": "installing",
                    "progress": percent,
                    "progressAvailable": True,
                    "message": message,
                }
            )
        self._add_detail(message, source="rauc", percent=percent)

    def _apply_output(self, output: queue.SimpleQueue[str]) -> None:
        while True:
            try:
                line = output.get_nowait()
            except queue.Empty:
                return
            cleaned = line.strip()
            if cleaned:
                self._add_detail(cleaned, source="installer")

    def _run(self, bundle: Path) -> None:
        output: queue.SimpleQueue[str] = queue.SimpleQueue()
        process = None
        try:
            process = start_update_install(bundle)

            def collect_output() -> None:
                if process is None or process.stdout is None:
                    return
                for line in process.stdout:
                    output.put(line)

            threading.Thread(target=collect_output, daemon=True, name="artemis-rauc-output").start()
            with self._lock:
                self._state.update({"state": "installing", "message": "RAUC is verifying the signed bundle…"})
            self._add_detail("RAUC installer started.", source="artemis")

            while process.poll() is None:
                self._apply_output(output)
                self._apply_rauc_progress()
                time.sleep(0.35)

            self._apply_output(output)
            result = process.wait()
            final_rauc = rauc_update_status()
            if result == 0:
                try:
                    self._write_firmware_requirement()
                except OSError as exc:
                    message = f"The system update was installed, but the required post-reboot firmware step could not be saved: {exc}"
                    with self._lock:
                        self._state.update(
                            {
                                "active": False,
                                "state": "failed",
                                "message": message,
                                "finishedAt": _timestamp(),
                                "rebootRequired": False,
                            }
                        )
                    self._add_detail(message, source="artemis")
                    return
                with self._lock:
                    self._state.update(
                        {
                            "active": False,
                            "state": "succeeded",
                            "progress": 100,
                            "progressAvailable": True,
                            "message": "Update installed successfully. Restart Artemis to check its firmware.",
                            "finishedAt": _timestamp(),
                            "rebootRequired": True,
                        }
                    )
                self._add_detail("Installation completed successfully.", source="rauc", percent=100)
            else:
                message = str(final_rauc.get("lastError") or "").strip()
                if not message:
                    details = self.snapshot().get("details", [])
                    message = str(details[-1].get("message") if details else "RAUC rejected the update bundle.")
                with self._lock:
                    self._state.update(
                        {
                            "active": False,
                            "state": "failed",
                            "message": message,
                            "finishedAt": _timestamp(),
                            "rebootRequired": False,
                        }
                    )
                self._add_detail(message, source="rauc")
        except UsbTransferError as exc:
            with self._lock:
                self._state.update(
                    {
                        "active": False,
                        "state": "failed",
                        "message": str(exc),
                        "finishedAt": _timestamp(),
                        "rebootRequired": False,
                    }
                )
            self._add_detail(str(exc), source="artemis")
        finally:
            self._apply_output(output)
            if self._on_finished is not None:
                self._on_finished()
