from __future__ import annotations

import json
import os
import shlex
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

from webkiosk.data_paths import DEFAULT_USER_FILES_ROOT, user_files_root


DEFAULT_HELPER = Path("/usr/local/sbin/artemis-usb-transfer")


class UsbTransferError(RuntimeError):
    pass


def _helper_path() -> Path:
    value = str(os.getenv("LAUNCHPAD_USB_TRANSFER_HELPER", "")).strip()
    return Path(value).expanduser() if value else DEFAULT_HELPER


def _feature_disabled() -> bool:
    return str(os.getenv("ARTEMIS_USB_TRANSFER_ENABLED", "")).strip().lower() in {"0", "false", "no", "off", "disabled"}


def _command(action: str, *arguments: str) -> list[str]:
    helper = _helper_path()
    command = [str(helper), action, *arguments]
    if os.geteuid() != 0 and os.getenv("LAUNCHPAD_USB_TRANSFER_NO_SUDO", "").strip().lower() not in {
        "1",
        "true",
        "yes",
        "on",
    }:
        command[:0] = ["sudo", "-n"]
    return command


def _parse_status(output: str) -> dict[str, Any]:
    values: dict[str, str] = {}
    for line in output.splitlines():
        key, separator, value = line.partition("=")
        if separator and key.strip():
            values[key.strip().lower()] = value.strip()

    mode = values.get("mode", "unavailable").lower()
    available = values.get("available", "1" if mode in {"local", "usb"} else "0") in {"1", "true", "yes"}
    installed = values.get("installed", "1") in {"1", "true", "yes"}
    local_mounted = values.get("local_mounted", "1" if mode == "local" else "0") in {"1", "true", "yes"}
    return {
        "available": available,
        "installed": installed,
        "mode": mode,
        "localMounted": local_mounted,
        "hostConnected": values.get("host_connected", "0") in {"1", "true", "yes"},
        "mountPoint": values.get("mount_point", str(user_files_root())),
        "backingFile": values.get("backing_file", ""),
        "message": values.get("message", "USB data transfer is ready." if available else "USB data transfer is not installed."),
    }


def status() -> dict[str, Any]:
    helper = _helper_path()
    if not helper.is_file():
        root = user_files_root()
        local_mounted = root.is_dir() and (_feature_disabled() or root != DEFAULT_USER_FILES_ROOT or os.path.ismount(root))
        return {
            "available": False,
            "installed": False,
            "mode": "local" if local_mounted else "unavailable",
            "localMounted": local_mounted,
            "hostConnected": False,
            "mountPoint": str(root),
            "backingFile": "",
            "message": "USB data transfer is unavailable on this development system.",
        }

    try:
        completed = subprocess.run(
            _command("status"),
            check=False,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise UsbTransferError(f"Unable to read USB transfer status: {exc}") from exc

    if completed.returncode != 0:
        message = (completed.stderr or completed.stdout).strip() or "USB transfer status failed."
        raise UsbTransferError(message)
    return _parse_status(completed.stdout)


def run_action(action: str, *, timeout: float = 45) -> dict[str, Any]:
    if action not in {"enable", "disable"}:
        raise ValueError(f"Unsupported USB transfer action: {action}")
    try:
        completed = subprocess.run(
            _command(action),
            check=False,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise UsbTransferError(f"Unable to {action} USB data transfer: {exc}") from exc

    if completed.returncode != 0:
        message = (completed.stderr or completed.stdout).strip() or f"Unable to {action} USB data transfer."
        raise UsbTransferError(message)
    next_status = status()
    message = (completed.stdout or "").strip().splitlines()
    if message and "=" not in message[-1]:
        next_status["message"] = message[-1]
    return next_status


def install_update(bundle: Path, *, timeout: float = 1800) -> str:
    try:
        completed = subprocess.run(
            _command("install-update", str(bundle)),
            check=False,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise UsbTransferError(f"Unable to install update bundle: {exc}") from exc

    output = "\n".join(part.strip() for part in (completed.stdout, completed.stderr) if part and part.strip()).strip()
    if completed.returncode != 0:
        raise UsbTransferError(output or "RAUC rejected the update bundle.")
    return output or f"Installed {bundle.name}. Reboot to use the updated system."


def start_update_install(bundle: Path) -> subprocess.Popen[str]:
    """Start RAUC through the restricted helper without blocking the API server."""
    try:
        return subprocess.Popen(
            _command("install-update", str(bundle)),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )
    except OSError as exc:
        raise UsbTransferError(f"Unable to start the update installer: {exc}") from exc


def start_firmware_flash(image_digest: str) -> subprocess.Popen[str]:
    """Start the fixed artemis-fw flashing tool through the root helper."""
    try:
        return subprocess.Popen(
            _command("flash-firmware-bin", image_digest),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )
    except OSError as exc:
        raise UsbTransferError(f"Unable to start the STM32 firmware updater: {exc}") from exc


def _parse_key_values(output: str) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in output.splitlines():
        key, separator, value = line.partition("=")
        if separator and key.strip():
            values[key.strip().lower()] = value.strip()
    return values


def _parse_busctl_string(value: str) -> str:
    try:
        parts = shlex.split(value)
    except ValueError:
        return ""
    return parts[1] if len(parts) >= 2 and parts[0] == "s" else ""


def rauc_update_status() -> dict[str, Any]:
    """Read RAUC's authoritative D-Bus progress tuple via the root helper."""
    try:
        completed = subprocess.run(
            _command("update-status"),
            check=False,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return {"available": False, "message": f"Unable to read RAUC progress: {exc}"}

    if completed.returncode != 0:
        message = (completed.stderr or completed.stdout).strip() or "RAUC progress is unavailable."
        return {"available": False, "message": message}

    values = _parse_key_values(completed.stdout)
    available = values.get("available", "0") in {"1", "true", "yes"}
    result: dict[str, Any] = {
        "available": available,
        "message": values.get("message", "RAUC progress is unavailable."),
        "operation": _parse_busctl_string(values.get("operation", "")),
        "lastError": _parse_busctl_string(values.get("last_error", "")),
    }
    if not available:
        return result

    try:
        progress = shlex.split(values.get("progress", ""))
        if len(progress) >= 4 and progress[0] == "(isi)":
            result["percent"] = max(0, min(100, int(progress[1])))
            result["progressMessage"] = progress[2]
            result["depth"] = max(0, int(progress[3]))
        else:
            result["message"] = "RAUC returned an unrecognised progress value."
    except (TypeError, ValueError):
        result["message"] = "RAUC returned an invalid progress value."
    return result


def rauc_slot_status() -> dict[str, Any]:
    """Return the small, UI-safe part of RAUC's persistent A/B slot status."""
    try:
        completed = subprocess.run(
            _command("rauc-slot-status"),
            check=False,
            capture_output=True,
            text=True,
            timeout=8,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return {"available": False, "message": f"Unable to read RAUC slot status: {exc}"}

    if completed.returncode != 0:
        message = (completed.stderr or completed.stdout).strip() or "RAUC slot status is unavailable."
        return {"available": False, "message": message}
    try:
        payload = json.loads(completed.stdout)
    except (TypeError, ValueError):
        return {"available": False, "message": "RAUC returned invalid slot status."}
    if not isinstance(payload, dict):
        return {"available": False, "message": "RAUC returned invalid slot status."}

    slots: list[dict[str, str]] = []
    raw_slots = payload.get("slots")
    if isinstance(raw_slots, list):
        for item in raw_slots:
            if not isinstance(item, dict):
                continue
            for name, raw_slot in item.items():
                if not isinstance(name, str) or not isinstance(raw_slot, dict):
                    continue
                if raw_slot.get("class") != "rootfs":
                    continue
                slot = {
                    "name": name,
                    "state": str(raw_slot.get("state") or ""),
                    "bootStatus": str(raw_slot.get("boot_status") or ""),
                }
                slot_status = raw_slot.get("slot_status")
                bundle = slot_status.get("bundle") if isinstance(slot_status, dict) else None
                version = bundle.get("version") if isinstance(bundle, dict) else None
                if isinstance(version, str) and version.strip():
                    slot["bundleVersion"] = version.strip()
                if isinstance(slot_status, dict) and slot_status.get("status") == "failed":
                    slot["installStatus"] = "failed"
                slots.append(slot)
    return {
        "available": True,
        "booted": str(payload.get("booted") or ""),
        "bootPrimary": str(payload.get("boot_primary") or ""),
        "slots": slots,
    }


def storage_status() -> dict[str, int]:
    """Read aggregate storage totals from the root helper, never protected paths."""
    try:
        completed = subprocess.run(
            _command("storage-status"),
            check=False,
            capture_output=True,
            text=True,
            timeout=20,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise UsbTransferError(f"Unable to read storage status: {exc}") from exc
    if completed.returncode != 0:
        message = (completed.stderr or completed.stdout).strip() or "Storage status failed."
        raise UsbTransferError(message)

    values = _parse_key_values(completed.stdout)
    result: dict[str, int] = {}
    for key, value in values.items():
        try:
            parsed = int(value)
        except ValueError as exc:
            raise UsbTransferError("Storage status returned an invalid size.") from exc
        if parsed < 0:
            raise UsbTransferError("Storage status returned an invalid size.")
        result[key] = parsed
    required = {
        "user_total", "user_used", "user_available", "user_downloads", "user_recordings", "user_updates", "user_imports", "user_other",
        "data_total", "data_used", "data_available", "data_transfer_image", "data_app", "data_logs", "data_system", "data_settings", "data_other",
    }
    if not required.issubset(result):
        raise UsbTransferError("Storage status is incomplete.")
    return result


def request_update_reboot(*, delay: float = 0.75) -> None:
    """Schedule the privileged reboot after the HTTP response has been sent."""
    def worker() -> None:
        time.sleep(max(0.0, delay))
        try:
            subprocess.Popen(
                _command("reboot"),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        except OSError:
            # The HTTP handler has already acknowledged the request; a failed
            # spawn is best surfaced in the Launchpad journal.
            return

    threading.Thread(target=worker, daemon=True, name="artemis-update-reboot").start()
