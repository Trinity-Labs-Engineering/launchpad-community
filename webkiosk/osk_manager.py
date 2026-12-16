from __future__ import annotations

import os
from pathlib import Path
import select
import subprocess
from dataclasses import dataclass
from threading import Lock


_LOCK = Lock()
_SYSTEM_OSK_PROCESS: subprocess.Popen[bytes] | None = None


@dataclass(frozen=True)
class OskResult:
    ok: bool
    message: str


def _is_process_alive(process: subprocess.Popen[bytes] | None) -> bool:
    return process is not None and process.poll() is None


def show_system_osk() -> OskResult:
    with _LOCK:
        return _show_system_osk()


def _show_system_osk() -> OskResult:
    global _SYSTEM_OSK_PROCESS
    if _is_process_alive(_SYSTEM_OSK_PROCESS):
        return OskResult(True, "System on-screen keyboard is already running.")

    script = Path(__file__).resolve().parents[1] / "recovery" / "system_keyboard.py"
    try:
        process = subprocess.Popen(
            ["/usr/bin/python3", str(script), str(os.getpid()), "--show"],
            stdout=subprocess.PIPE,
            start_new_session=True,
        )
    except OSError as exc:
        return OskResult(False, f"Unable to start the keyboard: {exc}")

    assert process.stdout is not None
    with process.stdout as output:
        if select.select([output], [], [], 3)[0] and output.readline() == b"ready\n":
            _SYSTEM_OSK_PROCESS = process
            return OskResult(True, "Started system on-screen keyboard.")
    process.kill()
    process.wait()
    return OskResult(False, "The Wayland keyboard could not open.")


def hide_system_osk() -> OskResult:
    with _LOCK:
        return _hide_system_osk()


def _hide_system_osk() -> OskResult:
    global _SYSTEM_OSK_PROCESS
    if not _is_process_alive(_SYSTEM_OSK_PROCESS):
        _SYSTEM_OSK_PROCESS = None
        return OskResult(True, "System on-screen keyboard is not running.")

    assert _SYSTEM_OSK_PROCESS is not None
    try:
        _SYSTEM_OSK_PROCESS.terminate()
        try:
            _SYSTEM_OSK_PROCESS.wait(timeout=2.0)
        except subprocess.TimeoutExpired:
            _SYSTEM_OSK_PROCESS.kill()
            _SYSTEM_OSK_PROCESS.wait(timeout=2.0)
    except Exception as exc:
        return OskResult(False, f"Unable to stop system on-screen keyboard: {exc}")
    finally:
        _SYSTEM_OSK_PROCESS = None
    return OskResult(True, "Stopped system on-screen keyboard.")
