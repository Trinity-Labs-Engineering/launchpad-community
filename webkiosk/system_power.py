from __future__ import annotations

import os
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Callable


PowerRunner = Callable[..., subprocess.CompletedProcess[str]]
KioskRestart = Callable[[], None]


class SystemPowerError(RuntimeError):
    pass


class SystemPowerBusy(SystemPowerError):
    pass


def default_power_script() -> Path:
    configured = str(os.getenv("ARTEMIS_SYSTEM_POWER_SCRIPT", "")).strip()
    if configured:
        return Path(configured).expanduser().resolve()
    return (Path(__file__).resolve().parents[2] / "houston" / "bin" / "system_power.sh").resolve()


class SystemPowerManager:
    """Run OS power actions and gracefully recycle Launchpad when requested."""

    def __init__(
        self,
        *,
        script_path: Path | None = None,
        delay_seconds: float = 0.35,
        runner: PowerRunner = subprocess.run,
        restart_kiosk: KioskRestart | None = None,
    ) -> None:
        self._script_path = (script_path or default_power_script()).resolve()
        self._delay_seconds = max(0.0, delay_seconds)
        self._runner = runner
        self._restart_kiosk = restart_kiosk
        self._lock = threading.Lock()
        self._status: dict[str, Any] = {
            "action": "",
            "state": "idle",
            "message": "",
            "isRunning": False,
        }

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._status)

    def request(self, action: str) -> dict[str, Any]:
        normalized = str(action).strip().lower()
        if normalized not in {"shutdown", "restart", "restart-kiosk"}:
            raise SystemPowerError("Choose Restart Launchpad, Restart, or Shut Down.")
        if normalized == "restart-kiosk" and self._restart_kiosk is None:
            raise SystemPowerError("Launchpad restart is unavailable in this runtime.")
        if normalized != "restart-kiosk" and not self._script_path.is_file():
            raise SystemPowerError(f"System power helper is unavailable: {self._script_path}")

        if normalized == "shutdown":
            message = "Shutting down Artemis…"
        elif normalized == "restart":
            message = "Restarting Artemis…"
        else:
            message = "Restarting Launchpad…"
        with self._lock:
            if self._status.get("isRunning"):
                active = str(self._status.get("action") or "power")
                raise SystemPowerBusy(f"A system {active} request is already being processed.")
            self._status = {
                "action": normalized,
                "state": "running",
                "message": message,
                "isRunning": True,
            }

        threading.Thread(
            target=self._run,
            args=(normalized,),
            daemon=True,
            name=f"artemis-system-{normalized}",
        ).start()
        return self.snapshot()

    def _run(self, action: str) -> None:
        time.sleep(self._delay_seconds)
        if action == "restart-kiosk":
            try:
                # Do not restart artemis-kiosk.service from one of its own
                # children. That tears down Labwc and can make the resident
                # kiosk supervisor relaunch Launchpad indefinitely. The
                # supervisor already restarts main.py after a clean exit.
                assert self._restart_kiosk is not None
                self._restart_kiosk()
            except Exception as exc:
                self._set_failure(action, str(exc))
            return

        try:
            completed = self._runner(
                ["bash", str(self._script_path), action],
                cwd=str(self._script_path.parent),
                check=False,
                capture_output=True,
                text=True,
                timeout=20,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            self._set_failure(action, str(exc))
            return

        if completed.returncode != 0:
            detail = (completed.stderr or completed.stdout or "").strip()
            self._set_failure(action, detail)

    def _set_failure(self, action: str, detail: str) -> None:
        if action == "shutdown":
            message = "Unable to shut down Artemis."
        elif action == "restart":
            message = "Unable to restart Artemis."
        else:
            message = "Unable to restart Launchpad."
        if detail:
            message = f"{message} {detail}"
        with self._lock:
            self._status = {
                "action": action,
                "state": "error",
                "message": message,
                "isRunning": False,
            }
