#!/usr/bin/env python3
from __future__ import annotations

import argparse
import ipaddress
import json
import mimetypes
import os
import queue
import sys
import signal
import shutil
import subprocess
import threading
import time
import uuid
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, unquote, urlparse
from urllib.request import Request, urlopen
from webkiosk.startup_timing import startup_event, startup_span

if __name__ == "__main__":
    startup_event("python.imports", "started")

from webkiosk.device_tools import DeviceTools, source_allowed, UNAVAILABLE
from webkiosk.terminal import TerminalManager, terminal_available
from webkiosk.packages import package_catalog, package_command, requires_password

from webkiosk.artemis_footswitch import (
    FOOTSWITCH_EVENT_METHOD,
    firmware_serial_port,
    ping_firmware,
    stop_footswitch_listener,
    subscribe_footswitch_events,
)
from webkiosk.audio_bringup import (
    apply_launchpad_firmware_leds,
    apply_launchpad_firmware_audio_route,
    browser_audio_env,
    ensure_jack_server,
    ensure_launchpad_audio_bringup,
    ensure_startup_jack_server,
    get_master_volume,
    get_webkiosk_audio_mode,
    recover_launchpad_firmware_state,
    set_master_volume,
    set_webkiosk_audio_mode,
)
from webkiosk.app_catalog import APP_BY_ID, HOUSTON_VERSION, OS_VERSION, ROOT_DIR, VERSION, ApplicationSpec, installed_app_specs, resolve_first_available_command, visible_app_catalog
from webkiosk.audio_routing import disconnect_houston_guitarix_routes, start_browser_audio_monitor
from webkiosk.build_hash import build_hash
from webkiosk.data_paths import chromium_profile_dir, ensure_houston_user_dirs, houston_data_dir, houston_root, launchpad_log_dir, pending_crash_report_file, user_files_root
from webkiosk.download_routing import download_normalizer_busy, start_download_normalizer
from webkiosk.file_manager import FILE_MANAGER, FileManagerError, FileManagerLocked
from webkiosk.launchpad_logging import append_json_log, prune_logs
from webkiosk.midi_navigation import midi_map_payload
from webkiosk.osk_manager import hide_system_osk, show_system_osk
from webkiosk.process_runner import groovebox_runtime_ready, houston_runtime_ready, launch_application, open_kiosk_url, read_houston_loading_status, run_script_action
from webkiosk.settings import claim_houston_boot_launch, load_footswitch_uart_enabled, load_houston_launch_at_boot, save_footswitch_uart_enabled, save_houston_launch_at_boot
from webkiosk.storage_report import storage_report
from webkiosk import led_calibration, device_language, display_brightness
from webkiosk.system_power import SystemPowerBusy, SystemPowerError, SystemPowerManager
from webkiosk.online_updates import OnlineUpdateManager, OnlineUpdateError, installed_version
from webkiosk.update_manager import UpdateJobError, UpdateManager
from webkiosk.ssh_access import action as ssh_access_action
from webkiosk.settings import load_nam_mode, save_nam_mode
from webkiosk import audio_buffer
from webkiosk.usb_transfer import UsbTransferError, request_update_reboot, run_action as run_usb_transfer_action, status as usb_transfer_status
from webkiosk.user_archive import UserArchiveError, create_archive, delete_archives, finish_factory_reset, list_archives, rename_archive, reset_houston_data, restore_archive
from webkiosk.website_catalog import (
    DEFAULT_LAUNCHPAD_URL,
    WebsiteSpec,
    build_launchpad_kiosk_command,
    favorite_status,
    find_website,
    launchpad_browser_running,
    normalize_website_url,
    remove_favorite_website,
    resolve_chromium,
    save_favorite_website,
    terminate_launchpad_browser,
    website_catalog,
)
from webkiosk.wifi_manager import connect_wifi, disconnect_wifi, current_wifi_status, forget_all_wifi, forget_wifi, internet_connection_status, wifi_ip_address, wifi_snapshot
from webkiosk.wifi_portal import open_wifi_portal


if __name__ == "__main__":
    startup_event("python.imports", "finished")


DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8764
UI_DIST_DIR = Path(os.getenv("LAUNCHPAD_UI_DIST") or ROOT_DIR / "ui" / "dist")
HOUSTON_LAUNCH_DELAY_SECONDS = float(os.getenv("LAUNCHPAD_HOUSTON_LAUNCH_DELAY_SECONDS", "0.15"))
HOUSTON_LAUNCH_TIMEOUT_SECONDS = float(os.getenv("LAUNCHPAD_HOUSTON_LAUNCH_TIMEOUT_SECONDS", "30"))
GROOVEBOX_LAUNCH_DELAY_SECONDS = float(os.getenv("LAUNCHPAD_GROOVEBOX_LAUNCH_DELAY_SECONDS", "0.15"))
GROOVEBOX_LAUNCH_TIMEOUT_SECONDS = float(os.getenv("LAUNCHPAD_GROOVEBOX_LAUNCH_TIMEOUT_SECONDS", "60"))
CHROMIUM_REUSE_EXIT_SECONDS = 5.0
FIRMWARE_HEARTBEAT_SECONDS = max(1.0, float(os.getenv("LAUNCHPAD_FIRMWARE_HEARTBEAT_SECONDS", "5")))
FIRMWARE_HEARTBEAT_TIMEOUT_SECONDS = max(
    0.05,
    float(os.getenv("LAUNCHPAD_FIRMWARE_HEARTBEAT_TIMEOUT_SECONDS", "0.25")),
)
FIRMWARE_HEARTBEAT_RETRIES = max(0, int(os.getenv("LAUNCHPAD_FIRMWARE_HEARTBEAT_RETRIES", "1")))
RUNTIME_HEARTBEAT_TIMEOUT_SECONDS = max(
    5.0,
    float(os.getenv("LAUNCHPAD_RUNTIME_HEARTBEAT_TIMEOUT_SECONDS", "12")),
)
WEBKIOSK_HEARTBEAT_TIMEOUT_SECONDS = max(
    30.0,
    float(os.getenv("LAUNCHPAD_WEBKIOSK_HEARTBEAT_TIMEOUT_SECONDS", "60")),
)
RUNTIME_WATCHDOG_INTERVAL_SECONDS = max(
    0.25,
    float(os.getenv("LAUNCHPAD_RUNTIME_WATCHDOG_INTERVAL_SECONDS", "1")),
)
RUNTIME_STARTUP_GRACE_SECONDS = {
    "launchpad": max(5.0, float(os.getenv("LAUNCHPAD_UI_STARTUP_GRACE_SECONDS", "20"))),
    "webkiosk": max(30.0, float(os.getenv("LAUNCHPAD_WEBKIOSK_STARTUP_GRACE_SECONDS", "45"))),
    "houston": max(5.0, float(os.getenv("LAUNCHPAD_HOUSTON_UI_STARTUP_GRACE_SECONDS", "30"))),
}


def runtime_heartbeat_timeout(runtime: str) -> float:
    # Third-party sites can legitimately occupy their renderer for much longer
    # than Artemis-controlled UIs. Keep the fast recovery threshold for
    # Launchpad/Houston without treating ordinary website work as a crash.
    return WEBKIOSK_HEARTBEAT_TIMEOUT_SECONDS if runtime == "webkiosk" else RUNTIME_HEARTBEAT_TIMEOUT_SECONDS


class LaunchpadServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, server_address: tuple[str, int], handler_class: type[BaseHTTPRequestHandler], *, static_dir: Path) -> None:
        self.device_tools = DeviceTools()
        self.terminal = TerminalManager()
        self.package_session = TerminalManager()
        super().__init__(server_address, handler_class)
        self.static_dir = static_dir
        # Keep the source graph stable for this process. A Launchpad restart
        # creates a new server and picks up any commits pulled onto the device.
        with startup_span("source-fingerprint"):
            self.build_hash = build_hash()
        self.open_system_after_handoff = threading.Event()
        self.browser_process: subprocess.Popen[bytes] | None = None
        self.browser_session_reused = False
        self.shutdown_requested = threading.Event()
        # Set only by the local terminal's explicit debug-mode handoff. The
        # outer Wayland supervisor interprets the resulting non-zero exit as a
        # request to run the native recovery terminal once.
        self.native_recovery_requested = threading.Event()
        self.houston_boot_active = False
        self.houston_boot_release = False
        self.repair_pending = threading.Event()
        self.houston_exited = threading.Event()
        self.ui_ready = threading.Event()
        self.ui_ready_lock = threading.Lock()
        self.ui_ready_at: float | None = None
        self.instance_id = uuid.uuid4().hex
        try:
            self.boot_id = Path("/proc/sys/kernel/random/boot_id").read_text(encoding="utf-8").strip()
        except OSError:
            self.boot_id = ""
        self.footswitch_condition = threading.Condition()
        self.footswitch_events: list[dict[str, Any]] = []
        self.footswitch_latest_sequence = 0
        self.footswitch_unsubscribe: Callable[[], None] | None = None
        self.footswitch_stream_subscriptions = 0
        self.footswitch_listener_generation = 0
        self.footswitch_uart_enabled = load_footswitch_uart_enabled()
        self.footswitch_handoff_suspended = False
        self.footswitch_handoff_owner = ""
        self.firmware_heartbeat_wakeup = threading.Event()
        self.firmware_heartbeat_thread: threading.Thread | None = None
        self.firmware_responding: bool | None = None
        self.firmware_heartbeat_checked_at = 0.0
        self.firmware_heartbeat_error = ""
        self.firmware_heartbeat_recoveries = 0
        self.runtime_condition = threading.Condition()
        self.latest_houston_start = 0.0
        self.runtime_expected = ""
        self.runtime_label = ""
        self.runtime_expected_at = 0.0
        self.runtime_heartbeat_at: float | None = None
        self.launchpad_heartbeat_at: float | None = None
        self.runtime_recovering = False
        self.runtime_watchdog_wakeup = threading.Event()
        self.runtime_watchdog_thread: threading.Thread | None = None
        self.browser_downloads: dict[int, dict[str, Any]] = {}
        self.browser_download_telemetry_at = 0.0
        self.browser_events: list[dict[str, Any]] = []
        self.storage_lock = threading.RLock()
        self.storage_changed = threading.Condition(self.storage_lock)
        self.houston_maintenance_lock = threading.Lock()
        self.houston_maintenance_notice = None
        self.storage_consumers: set[str] = set()
        # The Wayland kiosk wrapper supervises this process. Asking it to
        # recycle Launchpad is safe; restarting the whole systemd service from
        # within its own child process is not.
        self.power_manager = SystemPowerManager(restart_kiosk=self.request_shutdown_soon)
        self.update_manager = UpdateManager(
            on_finished=self.complete_bundle_install,
            on_firmware_finished=self.complete_firmware_update,
            on_soft_update_finished=lambda: self.complete_storage_consumer("update:soft"),
            on_soft_update_reboot=lambda: request_update_reboot(delay=1.25),
        )

        self.online_updates = OnlineUpdateManager(on_finished=lambda: self.complete_storage_consumer("update:download"))

    def complete_bundle_install(self) -> None:
        try:
            update = self.update_manager.snapshot()
            if update["state"] == "succeeded":
                self.online_updates.installed_bundle(update["bundle"])
        finally:
            self.complete_storage_consumer("update:rauc")

    def expect_runtime(self, runtime: str, label: str = "") -> None:
        runtime = str(runtime).strip().lower()
        if runtime not in RUNTIME_STARTUP_GRACE_SECONDS:
            return
        with self.runtime_condition:
            if runtime == "houston":
                self.latest_houston_start = time.time()
            self.runtime_expected = runtime
            self.runtime_label = str(label or runtime.title())[:120]
            self.runtime_expected_at = time.monotonic()
            self.runtime_heartbeat_at = None
            self.runtime_recovering = False
            self.runtime_condition.notify_all()
        self.runtime_watchdog_wakeup.set()
        append_json_log(
            "launchpad",
            "runtime_watch_started",
            runtime=runtime,
            label=self.runtime_label,
            startupGraceSeconds=RUNTIME_STARTUP_GRACE_SECONDS[runtime],
            heartbeatTimeoutSeconds=runtime_heartbeat_timeout(runtime),
        )

    def claim_handoff_page(self) -> dict[str, str]:
        with self.runtime_condition:
            if self.open_system_after_handoff.is_set():
                self.open_system_after_handoff.clear()
                return {"page": "system"}
        return {}

    def report_runtime_heartbeat(self, runtime: str, *, ui_ready: bool = False) -> bool:
        runtime = str(runtime).strip().lower()
        with self.runtime_condition:
            now = time.monotonic()
            if runtime == "launchpad":
                self.launchpad_heartbeat_at = now
            if runtime != self.runtime_expected or self.runtime_recovering:
                return False
            self.runtime_heartbeat_at = now
            self.runtime_condition.notify_all()
        if ui_ready and runtime == "houston" and not self.ui_ready.is_set():
            self.report_ui_ready(self.instance_id, houston=True)
        return True

    def runtime_watchdog_payload(self) -> dict[str, Any]:
        with self.runtime_condition:
            now = time.monotonic()
            last_seen = self.runtime_heartbeat_at or self.runtime_expected_at
            return {
                "expected": self.runtime_expected,
                "label": self.runtime_label,
                "recovering": self.runtime_recovering,
                "heartbeatSeen": self.runtime_heartbeat_at is not None,
                "secondsSinceHeartbeat": max(0.0, now - last_seen) if last_seen else 0.0,
            }

    def report_browser_event(self, event: str, fields: dict[str, Any]) -> None:
        """Track download lifecycle outside the page renderer.

        Chromium's downloads API lives in the extension worker, so it remains
        authoritative while a Tone3000 tab is busy assembling a large pack.
        """
        now = time.monotonic()
        cleaned_event = str(event or "")[:80]
        with self.runtime_condition:
            if cleaned_event == "downloads_snapshot":
                active: dict[int, dict[str, Any]] = {}
                values = fields.get("activeDownloads")
                for item in values if isinstance(values, list) else []:
                    if not isinstance(item, dict):
                        continue
                    try:
                        download_id = int(item.get("id"))
                    except (TypeError, ValueError):
                        continue
                    active[download_id] = {
                        "id": download_id,
                        "filename": str(item.get("filename") or "")[-240:],
                        "bytesReceived": max(0, int(item.get("bytesReceived") or 0)),
                        "totalBytes": max(0, int(item.get("totalBytes") or 0)),
                        "paused": bool(item.get("paused")),
                    }
                self.browser_downloads = dict(list(active.items())[:32])
                self.browser_download_telemetry_at = now
            elif cleaned_event == "download_created":
                try:
                    download_id = int(fields.get("id"))
                except (TypeError, ValueError):
                    download_id = -1
                if download_id >= 0:
                    self.browser_downloads[download_id] = {
                        "id": download_id,
                        "filename": str(fields.get("filename") or "")[-240:],
                        "bytesReceived": 0,
                        "totalBytes": 0,
                        "paused": False,
                    }
                    self.browser_download_telemetry_at = now
            elif cleaned_event == "download_changed":
                try:
                    download_id = int(fields.get("id"))
                except (TypeError, ValueError):
                    download_id = -1
                state = str(fields.get("state") or "")
                if state in {"complete", "interrupted"}:
                    self.browser_downloads.pop(download_id, None)
                if download_id >= 0:
                    self.browser_download_telemetry_at = now

            if cleaned_event != "runtime_heartbeat":
                event_fields = {
                    key: value for key, value in fields.items()
                    if key in {"id", "filename", "state", "error", "mime", "url", "routedFilename", "source", "activeDownloads"}
                }
                if cleaned_event == "downloads_snapshot":
                    event_fields["activeDownloads"] = [dict(item) for item in self.browser_downloads.values()]
                self.browser_events.append({"at": time.time(), "event": cleaned_event, "fields": event_fields})
                del self.browser_events[:-24]

    def active_browser_downloads_snapshot(self, *, now: float | None = None) -> list[dict[str, Any]]:
        checked_at = time.monotonic() if now is None else float(now)
        with self.runtime_condition:
            # A dead extension worker cannot suppress recovery forever.
            if checked_at - self.browser_download_telemetry_at > 45.0:
                return []
            return [dict(item) for item in self.browser_downloads.values()]

    def _crash_diagnostics(self, runtime: str) -> dict[str, Any]:
        with self.runtime_condition:
            events = [dict(item) for item in self.browser_events]
            downloads = [dict(item) for item in self.browser_downloads.values()]
        browser = self.browser_process
        diagnostics: dict[str, Any] = {
            "browser": {
                "pid": browser.pid if browser is not None else None,
                "returncode": browser.poll() if browser is not None else None,
            },
            "versions": {"Launchpad": VERSION, "Houston": HOUSTON_VERSION},
            "activeDownloads": downloads,
            "recentBrowserEvents": events,
        }
        logs = {"chromiumLogTail": launchpad_log_dir() / "chromium.log"}
        if runtime == "houston":
            directory = houston_data_dir() / "logs" / "houston"
            logs["houstonBackendLog"] = Path(os.getenv("HOUSTON_BACKEND_LOG", directory / "backend.log"))
            logs["houstonStartupLog"] = Path(os.getenv("HOUSTON_STARTUP_LOG", directory / "startup.log"))
        for field, path in logs.items():
            try:
                with path.expanduser().open("rb") as source:
                    size = source.seek(0, os.SEEK_END)
                    source.seek(max(0, size - 16384))
                    diagnostics[field] = source.read(16384).decode("utf-8", errors="replace")
            except OSError as exc:
                diagnostics[field] = f"Log unavailable: {exc}"
        return diagnostics

    def pending_crash_report(self) -> dict[str, Any] | None:
        try:
            payload = json.loads(pending_crash_report_file().read_text(encoding="utf-8"))
        except (OSError, ValueError, json.JSONDecodeError):
            return None
        if not isinstance(payload, dict) or not payload.get("id"):
            return None
        occurred = payload.get("occurredAt")
        if isinstance(occurred, (float, int)):
            # Older reports predate boot IDs. Linux uptime places those on
            # the same timeline as the wall-clock incident timestamp.
            boot_start = time.time() - time.clock_gettime(time.CLOCK_BOOTTIME)
            previous_boot = (payload["bootId"] != self.boot_id if payload.get("bootId") and self.boot_id
                             else occurred < boot_start)
            payload["earlierSession"] = previous_boot or occurred < self.latest_houston_start
        return payload

    def write_crash_report(self, *, runtime: str, reason: str, detail: str = "") -> dict[str, Any]:
        label = self.runtime_label or runtime.title()
        if reason == "browser_exited":
            message = "The browser exited unexpectedly, so Artemis restarted Launchpad without rebooting."
        elif reason == "webkiosk_unresponsive_after_download":
            message = "The website viewer stopped responding after a download. Artemis preserved the diagnostic details and restarted Launchpad without rebooting."
        elif runtime == "houston":
            message = "Houston stopped responding, so Artemis closed it and returned to Launchpad without rebooting."
        elif runtime == "webkiosk":
            message = "The website viewer stopped responding, so Artemis restarted Launchpad without rebooting."
        else:
            message = "Launchpad stopped responding and was restarted automatically without rebooting Artemis."
        report = {
            "id": uuid.uuid4().hex,
            "runtime": runtime,
            "app": label,
            "reason": str(reason or "runtime_unresponsive")[:120],
            "message": message,
            "detail": str(detail or "")[:4000],
            "occurredAt": time.time(),
            "bootId": self.boot_id,
            "diagnostics": self._crash_diagnostics(runtime),
        }
        path = pending_crash_report_file()
        try:
            # Keep the first undismissed report visible across repeated
            # failures; every later report is still appended to the event log.
            pending = self.pending_crash_report()
            if pending is None or pending.get("earlierSession"):
                path.parent.mkdir(parents=True, exist_ok=True)
                temporary = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
                temporary.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
                os.replace(temporary, path)
        except OSError as exc:
            append_json_log("launchpad", "crash_report_write_failed", runtime=runtime, error=str(exc))
        append_json_log("launchpad", "runtime_recovery_started", **report)
        return report

    def dismiss_crash_report(self, report_id: str) -> bool:
        report = self.pending_crash_report()
        if report is None or str(report.get("id")) != str(report_id):
            return False
        try:
            pending_crash_report_file().unlink()
        except FileNotFoundError:
            pass
        except OSError:
            return False
        append_json_log("launchpad", "crash_report_dismissed", reportId=report_id)
        return True

    def _start_houston_recovery(self) -> None:
        script = Path(os.getenv("LAUNCHPAD_HOUSTON_RETURN_SCRIPT", str(ROOT_DIR.parent / "houston" / "bin" / "return_to_launchpad.sh"))).expanduser()
        if not script.is_file():
            append_json_log("launchpad", "houston_recovery_missing", script=str(script))
            return
        log_path = launchpad_log_dir().expanduser() / "runtime-recovery.log"
        try:
            log_path.parent.mkdir(parents=True, exist_ok=True)
            with open(log_path, "ab", buffering=0) as log:
                subprocess.Popen(
                    [str(script)],
                    cwd=str(script.parent.parent),
                    env=os.environ.copy(),
                    stdout=log,
                    stderr=log,
                    start_new_session=True,
                )
        except OSError as exc:
            append_json_log("launchpad", "houston_recovery_launch_failed", script=str(script), error=str(exc))

    def request_runtime_recovery(self, runtime: str, *, reason: str, detail: str = "", expected_lease: tuple[float, float | None] | None = None) -> dict[str, Any] | None:
        runtime = str(runtime).strip().lower()
        # Installing an Artemis update is more important than recovering a
        # stalled renderer. Update jobs can legitimately starve the UI long
        # enough to trip the watchdog, and recycling Launchpad at that point
        # risks interrupting the installer. All update entry points register a
        # storage consumer before starting their worker, so use that lifecycle
        # as the hard recovery interlock (including the small startup window
        # before the update manager publishes its active state).
        with self.storage_lock:
            if any(owner.startswith("update:") for owner in self.storage_consumers):
                return None
            with self.runtime_condition:
                if runtime != self.runtime_expected or self.runtime_recovering:
                    return None
                if expected_lease is not None and expected_lease != (self.runtime_expected_at, self.runtime_heartbeat_at):
                    return None
                self.runtime_recovering = True
                self.runtime_condition.notify_all()
        report = self.write_crash_report(runtime=runtime, reason=reason, detail=detail)
        if runtime == "houston":
            self._start_houston_recovery()
        else:
            self.request_shutdown()
        return report

    def recover_browser_exit(self, *, pid: int | None, returncode: int | None, runtime_seconds: float) -> bool:
        """Record an unexpected browser exit and recycle the kiosk after updates finish."""
        with self.storage_lock:
            if any(owner.startswith("update:") for owner in self.storage_consumers):
                return False
            with self.runtime_condition:
                if self.shutdown_requested.is_set():
                    return True
                runtime = self.runtime_expected or "launchpad"
                already_recovering = self.runtime_recovering
                self.runtime_recovering = True
        detail = (f"Chromium process pid={pid} exited with return code {returncode} "
                  f"after {runtime_seconds:.1f} seconds. Browser diagnostics: "
                  f"{launchpad_log_dir().expanduser() / 'chromium.log'}.")
        if already_recovering:
            append_json_log("browser", "unexpected_browser_exit_during_recovery", pid=pid, returncode=returncode, detail=detail)
        else:
            self.write_crash_report(runtime=runtime, reason="browser_exited", detail=detail)
        self.request_shutdown()
        return True

    def check_runtime_watchdog_once(self, *, now: float | None = None) -> bool:
        checked_at = time.monotonic() if now is None else float(now)
        with self.storage_lock:
            update_active = any(owner.startswith("update:") for owner in self.storage_consumers)
        with self.runtime_condition:
            runtime = self.runtime_expected
            if not runtime or self.runtime_recovering or self.shutdown_requested.is_set():
                return False
            if runtime == "webkiosk" and download_normalizer_busy():
                if self.runtime_heartbeat_at is None:
                    self.runtime_expected_at = checked_at
                else:
                    self.runtime_heartbeat_at = checked_at
                return False
            if runtime == "webkiosk" and self.active_browser_downloads_snapshot(now=checked_at):
                # Do not terminate Chromium in the middle of a browser-owned
                # transfer merely because Tone3000's renderer is busy building
                # the pack. The extension worker independently proves that the
                # browser and download are still alive.
                if self.runtime_heartbeat_at is None:
                    self.runtime_expected_at = checked_at
                else:
                    self.runtime_heartbeat_at = checked_at
                return False
            if update_active:
                # Give the rendered UI a full heartbeat/startup grace period
                # after the update releases the interlock instead of firing on
                # heartbeat time that elapsed while installation was active.
                if self.runtime_heartbeat_at is None:
                    self.runtime_expected_at = checked_at
                else:
                    self.runtime_heartbeat_at = checked_at
                return False
            heartbeat_at = self.runtime_heartbeat_at
            lease = (self.runtime_expected_at, heartbeat_at)
            baseline = heartbeat_at if heartbeat_at is not None else self.runtime_expected_at
            timeout = runtime_heartbeat_timeout(runtime) if heartbeat_at is not None else RUNTIME_STARTUP_GRACE_SECONDS[runtime]
            if checked_at - baseline <= timeout:
                return False
        # A website handoff can be abandoned before the browser navigates. If
        # Launchpad is still sending heartbeats, restore its lease instead of
        # reporting the absent website as a renderer crash.
        with self.storage_lock, self.runtime_condition:
            launchpad_at = self.launchpad_heartbeat_at
            if (runtime == "webkiosk" and heartbeat_at is None
                    and self.runtime_expected == runtime and self.runtime_heartbeat_at is None
                    and (self.runtime_expected_at, self.runtime_heartbeat_at) == lease
                    and not self.runtime_recovering and launchpad_at is not None
                    and launchpad_at >= self.runtime_expected_at
                    and 0 <= checked_at - launchpad_at < RUNTIME_HEARTBEAT_TIMEOUT_SECONDS):
                self.complete_storage_consumers_with_prefix("website:")
                self.expect_runtime("launchpad", "Launchpad")
                self.runtime_heartbeat_at = launchpad_at
                return False
        reason = "heartbeat_lost" if heartbeat_at is not None else "ui_did_not_start"
        browser = self.browser_process
        browser_state = (f" Chromium pid={browser.pid}, returncode={browser.poll()}." if browser is not None
                         else " Chromium process status unavailable.")
        wall_now = time.time()
        recent_download = next((item for item in reversed(self.browser_events)
                                if str(item.get("event", "")).startswith("download")
                                and 0 <= wall_now - float(item.get("at") or 0) <= 300), None)
        if runtime == "webkiosk" and recent_download is not None:
            reason = "webkiosk_unresponsive_after_download"
        detail = (f"No rendered {runtime} heartbeat was received for {checked_at - baseline:.1f} seconds."
                  f"{browser_state} Browser diagnostics: {launchpad_log_dir().expanduser() / 'chromium.log'}.")
        if recent_download is not None:
            detail += f" Last download event: {json.dumps(recent_download, default=str)[:1200]}."
        return self.request_runtime_recovery(runtime, reason=reason, detail=detail, expected_lease=lease) is not None

    def start_runtime_watchdog(self) -> None:
        if self.runtime_watchdog_thread is not None and self.runtime_watchdog_thread.is_alive():
            return

        def monitor() -> None:
            while not self.shutdown_requested.is_set():
                self.runtime_watchdog_wakeup.clear()
                self.check_runtime_watchdog_once()
                self.runtime_watchdog_wakeup.wait(RUNTIME_WATCHDOG_INTERVAL_SECONDS)

        self.runtime_watchdog_thread = threading.Thread(
            target=monitor,
            name="launchpad-runtime-watchdog",
            daemon=True,
        )
        self.runtime_watchdog_thread.start()

    def stop_runtime_watchdog(self) -> None:
        self.runtime_watchdog_wakeup.set()
        thread = self.runtime_watchdog_thread
        self.runtime_watchdog_thread = None
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=2.0)

    def report_ui_ready(self, instance_id: str, *, houston: bool = False) -> bool:
        """Accept a painted UI only for this server, never a stale browser page."""
        with self.ui_ready_lock:
            if houston != self.houston_boot_active or instance_id != self.instance_id or self.shutdown_requested.is_set():
                return False
            if not self.ui_ready.is_set():
                self.ui_ready_at = time.monotonic()
                self.ui_ready.set()
                startup_event("ui.rendered", "ready", instanceId=self.instance_id)
                if boot_attempt := os.getenv("ARTEMIS_KIOSK_BOOT_ATTEMPT_FILE"):
                    try:
                        Path(boot_attempt).unlink(missing_ok=True)
                    except OSError as exc:
                        print(f"Cannot clear kiosk boot attempt: {exc}", file=sys.stderr)
        with self.runtime_condition:
            expected = self.runtime_expected
        if expected == "":
            self.expect_runtime("launchpad", "Launchpad")
        return True

    def ui_readiness_payload(self) -> dict[str, Any]:
        with self.ui_ready_lock:
            ready = self.ui_ready.is_set() and not self.shutdown_requested.is_set()
            if self.browser_process is not None and self.browser_process.poll() is not None:
                ready = False
            if self.browser_session_reused and not launchpad_browser_running():
                ready = False
            elapsed = time.monotonic() - self.ui_ready_at if ready and self.ui_ready_at is not None else 0.0
            return {
                "ok": True,
                "ready": ready,
                "instanceId": self.instance_id,
                "pid": os.getpid(),
                "bootId": self.boot_id,
                "readyForSeconds": max(0.0, elapsed),
                "readyAtMonotonicSeconds": self.ui_ready_at if ready else None,
            }

    def begin_storage_consumer(self, owner: str) -> None:
        with self.storage_lock:
            self.storage_consumers.add(str(owner))

    def complete_storage_consumer(self, owner: str) -> None:
        with self.storage_lock:
            self.storage_consumers.discard(str(owner))
            self.storage_changed.notify_all()

    def complete_storage_consumers_with_prefix(self, prefix: str) -> None:
        with self.storage_lock:
            self.storage_consumers = {owner for owner in self.storage_consumers if not owner.startswith(prefix)}

    def complete_firmware_update(self) -> None:
        self.complete_footswitch_handoff()
        self.complete_storage_consumer("update:firmware")

    def footswitch_uart_active(self) -> bool:
        with self.footswitch_condition:
            return self.footswitch_uart_enabled and not self.footswitch_handoff_suspended and not self.shutdown_requested.is_set()

    def footswitch_status_payload(self) -> dict[str, Any]:
        with self.footswitch_condition:
            enabled = self.footswitch_uart_enabled
            suspended = self.footswitch_handoff_suspended
            owner = self.footswitch_handoff_owner
            listener_active = self.footswitch_unsubscribe is not None or self.footswitch_stream_subscriptions > 0
            generation = self.footswitch_listener_generation
            responding = self.firmware_responding
            checked_at = self.firmware_heartbeat_checked_at
            heartbeat_error = self.firmware_heartbeat_error
            heartbeat_recoveries = self.firmware_heartbeat_recoveries

        if not enabled:
            mode = "disabled"
            message = "Footswitch UART disabled."
        elif suspended:
            mode = "handoff"
            message = f"{owner or 'Another app'} owns footswitch UART."
        elif responding is False:
            mode = "recovering"
            message = "Firmware is not responding; reconnecting the footswitch UART."
        elif listener_active:
            mode = "active"
            message = "Footswitch UART active."
        else:
            mode = "ready"
            message = "Footswitch UART ready."

        return {
            "enabled": enabled,
            "active": enabled and not suspended,
            "suspended": suspended,
            "listenerActive": listener_active,
            "mode": mode,
            "message": message,
            "owner": owner,
            "port": firmware_serial_port(),
            "generation": generation,
            "firmwareResponding": responding,
            "heartbeat": {
                "checkedAt": checked_at,
                "error": heartbeat_error,
                "recoveries": heartbeat_recoveries,
                "intervalSeconds": FIRMWARE_HEARTBEAT_SECONDS,
            },
        }

    def set_footswitch_uart_enabled(self, enabled: bool) -> dict[str, Any]:
        save_footswitch_uart_enabled(bool(enabled))
        with self.footswitch_condition:
            self.footswitch_uart_enabled = bool(enabled)
            self.footswitch_condition.notify_all()
        self.firmware_heartbeat_wakeup.set()

        if not enabled:
            if not self.footswitch_handoff_suspended:
                apply_launchpad_firmware_leds(enabled=False)
            self.release_footswitch()
        elif not self.footswitch_handoff_suspended:
            apply_launchpad_firmware_leds()
        return self.footswitch_status_payload()

    def begin_footswitch_handoff(self, owner: str) -> dict[str, Any]:
        with self.footswitch_condition:
            self.footswitch_handoff_suspended = True
            self.footswitch_handoff_owner = owner
            self.footswitch_condition.notify_all()
        self.firmware_heartbeat_wakeup.set()

        if self.footswitch_uart_enabled and not self.houston_boot_active:
            apply_launchpad_firmware_leds(enabled=False)
        self.release_footswitch()
        return self.footswitch_status_payload()

    def complete_footswitch_handoff(self) -> dict[str, Any]:
        with self.footswitch_condition:
            self.footswitch_handoff_suspended = False
            self.footswitch_handoff_owner = ""
            self.footswitch_condition.notify_all()
        self.firmware_heartbeat_wakeup.set()
        if self.footswitch_uart_enabled and not self.shutdown_requested.is_set():
            led_result = apply_launchpad_firmware_leds()
            if not led_result.ok:
                append_json_log("footswitch", "launchpad_led_restore_failed", error=led_result.message)
        return self.footswitch_status_payload()

    def check_firmware_heartbeat(self) -> bool | None:
        """PING firmware; hardware-reset and restore Launchpad state on failure."""

        if not self.footswitch_uart_active():
            return None

        try:
            ping_firmware(
                timeout=FIRMWARE_HEARTBEAT_TIMEOUT_SECONDS,
                retries=FIRMWARE_HEARTBEAT_RETRIES,
            )
        except Exception as first_error:
            with self.footswitch_condition:
                was_responding = self.firmware_responding
                self.firmware_responding = False
                self.firmware_heartbeat_checked_at = time.time()
                self.firmware_heartbeat_error = str(first_error)
                self.footswitch_condition.notify_all()
            if was_responding is not False:
                append_json_log(
                    "footswitch",
                    "firmware_heartbeat_unavailable",
                    port=firmware_serial_port(),
                    error=str(first_error),
                )

            try:
                recovery = recover_launchpad_firmware_state(reason="heartbeat")
                if not recovery.ok:
                    raise RuntimeError(recovery.message)
            except Exception as recovery_error:
                with self.footswitch_condition:
                    self.firmware_heartbeat_checked_at = time.time()
                    self.firmware_heartbeat_error = str(recovery_error)
                    self.footswitch_condition.notify_all()
                append_json_log(
                    "footswitch",
                    "firmware_heartbeat_recovery_failed",
                    port=firmware_serial_port(),
                    initialError=str(first_error),
                    error=str(recovery_error),
                )
                return False

            with self.footswitch_condition:
                self.firmware_responding = True
                self.firmware_heartbeat_checked_at = time.time()
                self.firmware_heartbeat_error = ""
                self.firmware_heartbeat_recoveries += 1
                recoveries = self.firmware_heartbeat_recoveries
                self.footswitch_condition.notify_all()
            append_json_log(
                "footswitch",
                "firmware_heartbeat_recovered",
                port=firmware_serial_port(),
                recoveries=recoveries,
                hardwareReset=bool(recovery.reset.get("hardwareReset")),
                routeRestored=recovery.route.ok,
                volumeRestored=recovery.volume.ok,
                ledsRestored=recovery.leds.ok,
            )
            return True

        with self.footswitch_condition:
            recovered = self.firmware_responding is False
            self.firmware_responding = True
            self.firmware_heartbeat_checked_at = time.time()
            self.firmware_heartbeat_error = ""
            self.footswitch_condition.notify_all()
        if recovered:
            append_json_log(
                "footswitch",
                "firmware_heartbeat_online",
                port=firmware_serial_port(),
            )
        return True

    def bootstrap_firmware_uart(self) -> bool | None:
        """Run Houston's reset/settle/PING sequence without blocking startup."""

        if not self.footswitch_uart_active():
            return None

        try:
            recovery = recover_launchpad_firmware_state(reason="startup", force_reset=True)
            if not recovery.ok:
                raise RuntimeError(recovery.message)
        except Exception as error:
            with self.footswitch_condition:
                self.firmware_responding = False
                self.firmware_heartbeat_checked_at = time.time()
                self.firmware_heartbeat_error = str(error)
                self.footswitch_condition.notify_all()
            append_json_log(
                "footswitch",
                "firmware_startup_bootstrap_failed",
                port=firmware_serial_port(),
                error=str(error),
            )
            return False

        with self.footswitch_condition:
            self.firmware_responding = True
            self.firmware_heartbeat_checked_at = time.time()
            self.firmware_heartbeat_error = ""
            self.firmware_heartbeat_recoveries += 1
            recoveries = self.firmware_heartbeat_recoveries
            self.footswitch_condition.notify_all()
        append_json_log(
            "footswitch",
            "firmware_startup_bootstrap_ready",
            port=firmware_serial_port(),
            recoveries=recoveries,
            hardwareReset=bool(recovery.reset.get("hardwareReset")),
            routeRestored=recovery.route.ok,
            volumeRestored=recovery.volume.ok,
            ledsRestored=recovery.leds.ok,
        )
        return True

    def start_firmware_heartbeat(self, *, bootstrap: bool = True) -> None:
        if self.firmware_heartbeat_thread is not None and self.firmware_heartbeat_thread.is_alive():
            return

        def monitor() -> None:
            startup = bootstrap
            while not self.shutdown_requested.is_set():
                self.firmware_heartbeat_wakeup.clear()
                if startup:
                    self.bootstrap_firmware_uart()
                    startup = False
                else:
                    self.check_firmware_heartbeat()
                self.firmware_heartbeat_wakeup.wait(FIRMWARE_HEARTBEAT_SECONDS)

        self.firmware_heartbeat_thread = threading.Thread(
            target=monitor,
            name="launchpad-firmware-heartbeat",
            daemon=True,
        )
        self.firmware_heartbeat_thread.start()

    def stop_firmware_heartbeat(self) -> None:
        self.firmware_heartbeat_wakeup.set()
        thread = self.firmware_heartbeat_thread
        self.firmware_heartbeat_thread = None
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=2.0)

    def wait_for_footswitch_state_change(self, timeout_seconds: float) -> None:
        with self.footswitch_condition:
            self.footswitch_condition.wait(timeout=max(0.0, timeout_seconds))

    def current_footswitch_listener_generation(self) -> int:
        with self.footswitch_condition:
            return self.footswitch_listener_generation

    def register_footswitch_stream_subscription(self) -> None:
        with self.footswitch_condition:
            self.footswitch_stream_subscriptions += 1
            self.footswitch_condition.notify_all()

    def unregister_footswitch_stream_subscription(self) -> None:
        with self.footswitch_condition:
            self.footswitch_stream_subscriptions = max(0, self.footswitch_stream_subscriptions - 1)
            self.footswitch_condition.notify_all()

    def midi_input_active(self) -> bool:
        return not self.footswitch_handoff_suspended and not self.shutdown_requested.is_set() and self.footswitch_uart_enabled

    def ensure_footswitch_events(self) -> bool:
        if not self.midi_input_active():
            return False

        if self.footswitch_unsubscribe is not None:
            return True

        def publish(event: dict[str, Any]) -> None:
            with self.footswitch_condition:
                sequence = int(event.get("sequence") or 0)
                self.footswitch_latest_sequence = max(self.footswitch_latest_sequence, sequence)
                self.footswitch_events.append(dict(event))
                self.footswitch_events = self.footswitch_events[-100:]
                self.footswitch_condition.notify_all()

        self.footswitch_unsubscribe = subscribe_footswitch_events(publish, include_uart=self.footswitch_uart_enabled)
        return True

    def poll_footswitch_event(self, after_sequence: int, timeout_seconds: float) -> dict[str, Any] | None:
        deadline = time.monotonic() + max(0.0, min(timeout_seconds, 30.0))
        with self.footswitch_condition:
            while not self.shutdown_requested.is_set():
                for event in self.footswitch_events:
                    sequence = int(event.get("sequence") or 0)
                    if sequence > after_sequence:
                        return dict(event)

                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return None
                self.footswitch_condition.wait(timeout=remaining)

        return None

    def request_shutdown(self) -> None:
        if self.shutdown_requested.is_set():
            return
        self.shutdown_requested.set()
        self.terminal.close()
        self.package_session.close()
        self.firmware_heartbeat_wakeup.set()
        self.runtime_watchdog_wakeup.set()
        self.release_footswitch()

        def stop() -> None:
            time.sleep(0.15)
            browser = self.browser_process
            if browser is not None and browser.poll() is None:
                browser.terminate()
            terminate_launchpad_browser()
            self.shutdown()

        # Browser cleanup must outlive the HTTP/server threads. In particular,
        # native debug mode sets shutdown_requested immediately; a daemon
        # cleanup thread can otherwise be discarded as main() returns, leaving
        # the old Chromium kiosk covering the recovery layer surface.
        threading.Thread(target=stop, name="launchpad-shutdown", daemon=False).start()

    def server_close(self) -> None:
        self.terminal.close()
        self.package_session.close()
        super().server_close()

    def release_footswitch(self) -> None:
        with self.footswitch_condition:
            self.footswitch_stream_subscriptions = 0
            self.footswitch_listener_generation += 1
            self.footswitch_condition.notify_all()
        if self.footswitch_unsubscribe is not None:
            try:
                self.footswitch_unsubscribe()
            except Exception:
                pass
            self.footswitch_unsubscribe = None
        try:
            stop_footswitch_listener()
        except Exception:
            pass

    def request_shutdown_soon(self, delay_seconds: float = 0.15) -> None:
        def stop() -> None:
            time.sleep(max(0.0, delay_seconds))
            self.request_shutdown()

        threading.Thread(target=stop, daemon=True).start()

    def request_native_recovery(self) -> bool:
        """Request a one-shot handoff from React Launchpad to native recovery."""
        with self.storage_lock:
            if self.shutdown_requested.is_set():
                return False
            if any(owner.startswith("update:") for owner in self.storage_consumers):
                return False
            if self.power_manager.snapshot().get("isRunning"):
                return False
            script = Path(os.getenv(
                "LAUNCHPAD_NATIVE_RECOVERY_SCRIPT",
                str(ROOT_DIR / "start_recovery_terminal.sh"),
            )).expanduser()
            if not script.is_file() or not os.access(script, os.X_OK):
                raise OSError(f"Native recovery launcher is unavailable: {script}")
            check = subprocess.run(
                [str(script), "--check"],
                cwd=str(ROOT_DIR),
                env=os.environ.copy(),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                timeout=8,
                check=False,
            )
            if check.returncode != 0:
                detail = (check.stdout or "Native recovery runtime check failed.").strip()
                raise OSError(detail[-1200:])
            log_path = launchpad_log_dir().expanduser() / "recovery-terminal.log"
            log_path.parent.mkdir(parents=True, exist_ok=True)
            with open(log_path, "ab", buffering=0) as log:
                process = subprocess.Popen(
                    [str(script), "--wait-for-pid", str(os.getpid())],
                    cwd=str(ROOT_DIR),
                    env=os.environ.copy(),
                    stdout=log,
                    stderr=log,
                    start_new_session=True,
                )
            self.native_recovery_requested.set()
        append_json_log(
            "launchpad",
            "native_recovery_requested",
            source="terminal_debug_mode",
            pid=process.pid,
            script=str(script),
        )
        return True


def _json_default(value: Any) -> Any:
    if isinstance(value, Path):
        return str(value)
    raise TypeError(f"Object of type {type(value).__name__} is not JSON serializable")


def app_payload(app: ApplicationSpec) -> dict[str, Any]:
    installed = app.standard or resolve_first_available_command(app) is not None
    return {
        "appId": app.app_id,
        **({"version": HOUSTON_VERSION} if app.app_id == "houston" and HOUSTON_VERSION else {}),
        "title": app.title,
        "description": app.description,
        "iconLetter": app.icon_letter,
        "iconPrimary": app.icon_primary,
        "iconAccent": app.icon_accent,
        "standard": app.standard,
        "uninstallSupported": not app.standard and app.uninstall_supported,
        "installed": installed,
        "installNote": app.install_note,
    }


def website_payload(website: WebsiteSpec) -> dict[str, str]:
    return {
        "websiteId": website.website_id,
        "title": website.title,
        "description": website.description,
        "url": website.url,
        "iconLetter": website.icon_letter,
        "iconPrimary": website.icon_primary,
        "iconAccent": website.icon_accent,
    }


def audio_volume_payload() -> dict[str, Any]:
    result = get_master_volume()
    return {
        "ok": result.ok,
        "message": result.message,
        "volume": result.volume,
        "muted": result.muted,
        "mode": get_webkiosk_audio_mode(),
    }


def launchpad_ip_address() -> str:
    return wifi_ip_address()


def cpu_temperature_payload() -> dict[str, Any]:
    """Return the hottest available CPU thermal-zone reading in Celsius."""
    temperatures: list[float] = []
    try:
        thermal_paths = Path("/sys/class/thermal").glob("thermal_zone*/temp")
        for path in thermal_paths:
            try:
                value = float(path.read_text(encoding="utf-8").strip())
            except (OSError, ValueError):
                continue
            temperatures.append(value / 1000.0 if abs(value) > 500 else value)
    except OSError:
        pass
    return {"ok": True, "temperatureC": max(temperatures) if temperatures else None}


def catalog_payload(server: LaunchpadServer | None = None) -> dict[str, Any]:
    return {
        "version": VERSION,
        "instanceId": server.instance_id if server is not None else None,
        "ipAddress": launchpad_ip_address(),
        "osVersion": OS_VERSION,
        "buildHash": server.build_hash if server is not None else build_hash(),
        "footswitch": server.footswitch_status_payload() if server is not None else None,
        "houstonLaunchAtBoot": load_houston_launch_at_boot(),
        "apps": [
            {"appId": "shuttle", "title": "Shuttle", "description": "Pair a remote controller on your network.",
             "iconLetter": "S", "iconPrimary": "#429c99", "iconAccent": "#ffffff", "standard": True,
             "installed": True, "installNote": "Choose Pair to display your QR code and eight-digit pairing code."},
            *(app_payload(app) for app in installed_app_specs()),
        ],
        "installerApps": [
            app_payload(app)
            for app in visible_app_catalog()
            if app.app_id in {"houston", "terminal"}
        ],
        "websites": [website_payload(website) for website in website_catalog()],
    }


class LaunchpadRequestHandler(BaseHTTPRequestHandler):
    server: LaunchpadServer
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:
        if os.getenv("LAUNCHPAD_HTTP_LOGS", "").strip():
            super().log_message(format, *args)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if (self._is_protected_api_path(parsed.path) and not self._is_local_ui_request()
                and not self._is_houston_system_request(parsed.path)
                and not (parsed.path == "/api/usb-transfer" and self.headers.get("Origin") and self._is_trusted_local_runtime_request())):
            self.send_error_json(HTTPStatus.FORBIDDEN, "Protected controls are available only to the local Launchpad UI.")
            return
        if parsed.path == "/api/health":
            self.send_json({"ok": True, "version": VERSION})
            return
        if parsed.path == "/api/ui-ready":
            self.send_json(self.server.ui_readiness_payload())
            return
        if parsed.path == "/api/recovery/status":
            self.send_json({
                "ok": True,
                "report": self.server.pending_crash_report(),
                "maintenance": self.server.houston_maintenance_notice,
                "watchdog": self.server.runtime_watchdog_payload(),
            })
            return
        if parsed.path == "/api/catalog":
            self.send_json(catalog_payload(self.server))
            return
        if parsed.path == "/api/packages":
            try:
                self.send_json({"ok": True, "packages": package_catalog()})
            except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
                self.send_error_json(HTTPStatus.SERVICE_UNAVAILABLE, f"Unable to load AppMan packages: {exc}")
            return
        if parsed.path == "/api/apps/houston/loading-status":
            self.send_json(read_houston_loading_status())
            return
        if parsed.path == "/api/wifi/status":
            self.send_json(current_wifi_status(include_signal=True) if parsed.query == "signal=1" else current_wifi_status())
            return
        if parsed.path == "/api/wifi":
            self.send_json(wifi_snapshot())
            return
        if parsed.path == "/api/wifi/ip":
            ip_address = launchpad_ip_address()
            self.send_json({
                "ok": bool(ip_address),
                "ipAddress": ip_address,
                "message": "Wi-Fi IP address refreshed." if ip_address else "Wi-Fi is connected but an IP address is not available yet.",
            })
            return
        if parsed.path == "/api/audio/volume":
            self.send_json(audio_volume_payload())
            return
        if parsed.path == "/api/footswitch/status":
            self.send_json({"ok": True, "footswitch": self.server.footswitch_status_payload()})
            return
        if parsed.path == "/api/midi/map":
            self.send_json({"ok": True, "midiMap": midi_map_payload()})
            return
        if parsed.path == "/api/system/ssh":
            try:
                self.send_json({"ok": True, "ssh": ssh_access_action("status")})
            except RuntimeError as exc:
                self.send_error_json(HTTPStatus.BAD_REQUEST, str(exc))
            return
        if parsed.path == "/api/system/temperature":
            self.send_json(cpu_temperature_payload())
            return
        if parsed.path == "/api/system/houston-settings":
            def usage(path: Path) -> dict[str, int] | None:
                try:
                    disk = shutil.disk_usage(path)
                    return {"total": disk.total, "used": disk.used}
                except OSError:
                    return None

            archives = None
            user_volume = None
            try:
                self._require_application_storage()
                user_volume = usage(user_files_root())
                archives = list_archives()
            except (FileManagerError, OSError):
                pass
            self.send_json({
                "ok": True,
                "artemisVersion": installed_version(),
                "launchpadVersion": VERSION,
                "storage": {"userVolume": user_volume, "dataPartition": usage(houston_root())},
                "archives": archives,
            })
            return
        if parsed.path == "/api/system/nam-mode":
            self.send_json({"ok": True, "mode": load_nam_mode()})
            return
        if parsed.path == "/api/system/audio-buffer":
            self.send_json(audio_buffer.snapshot())
            return
        if parsed.path == "/api/usb-transfer":
            self.handle_usb_transfer_status()
            return
        if parsed.path == "/api/files/storage":
            self.handle_storage_report()
            return

        if parsed.path == "/api/storage/archives":
            self.handle_archive_list()
            return
        if parsed.path == "/api/updates/online":
            self.send_json({"ok": True, "online": self.server.online_updates.snapshot()})
            return
        if parsed.path == "/api/updates/status":
            self.handle_update_status()
            return
        if parsed.path == "/api/system/keyboard-layout":
            self.send_json({"layout": device_language.read_keyboard_layout()})
            return
        if parsed.path == "/api/system/language":
            self.send_json({"language": device_language.read_language()})
            return
        if parsed.path == "/api/system/led-calibration":
            self.send_json(led_calibration.snapshot())
            return
        if parsed.path == "/api/system/power":
            status = self.server.power_manager.snapshot()
            self.send_json({"ok": status.get("state") != "error", **status})
            return
        if parsed.path == "/api/files/asset-library":
            self.handle_asset_library(parsed.query)
            return
        if parsed.path == "/api/files/samples":
            self.handle_samples(copy=False)
            return
        if parsed.path == "/api/files/audio-library":
            self.handle_audio_library()
            return
        if parsed.path == "/api/files":
            self.handle_file_list(parsed.query)
            return
        if parsed.path == "/api/footswitch/events":
            self.handle_footswitch_events()
            return
        if parsed.path == "/api/footswitch/poll":
            self.handle_footswitch_poll(parsed.query)
            return
        self.serve_static(parsed.path)

    def do_HEAD(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/api/health":
            data = json.dumps({"ok": True, "version": VERSION}).encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            return
        self.serve_static(parsed.path, head_only=True)

    def do_OPTIONS(self) -> None:
        parsed = urlparse(self.path)
        if (self._is_protected_api_path(parsed.path) and not self._is_local_ui_request()
                and not self._is_houston_system_request(parsed.path)):
            self.send_error_json(HTTPStatus.FORBIDDEN, "Protected controls are available only to the local Launchpad UI.")
            return
        self.send_response(HTTPStatus.NO_CONTENT)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, HEAD, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Private-Network", "true")
        self.send_header("Access-Control-Max-Age", "86400")
        self.end_headers()

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path.startswith("/api/terminal/"):
            self.handle_terminal_action(parsed.path.rsplit("/", 1)[-1])
            return
        if parsed.path.startswith("/api/package-session/"):
            self.handle_terminal_action(parsed.path.rsplit("/", 1)[-1], package=True)
            return
        path_parts = [part for part in parsed.path.split("/") if part]
        if (self._is_protected_api_path(parsed.path) and not self._is_local_ui_request()
                and not self._is_houston_system_request(parsed.path)):
            self.send_error_json(HTTPStatus.FORBIDDEN, "Protected controls are available only to the local Launchpad UI.")
            return
        body = self.read_json_body()

        if len(path_parts) == 4 and path_parts[:2] == ["api", "device-tools"]:
            if (not self._is_local_ui_request() or
                    self.headers.get("Origin") != "http://" + self.headers.get("Host", "") or
                    self.headers.get_content_type() != "application/json"):
                self.send_error_json(HTTPStatus.FORBIDDEN, "Open this tool on the Launchpad touchscreen.")
                return
            try:
                self.send_json(self.server.device_tools.request(*path_parts[2:], body, self.reserve_tool_storage))
            except (ValueError, RuntimeError, OSError, subprocess.SubprocessError) as exc:
                self.send_error_json(HTTPStatus.CONFLICT, str(exc))
            return

        if path_parts == ["api", "updates", "recovery"]:
            host = self.headers.get("Host", "")
            if (not self._is_local_ui_request() or self.headers.get_content_type() != "application/json"
                    or host not in {f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"}
                    or self.headers.get("Origin") != f"http://{host}"):
                self.send_error_json(HTTPStatus.FORBIDDEN, "Use the Artemis touchscreen.")
                return
            self.handle_recovery_action(body)
            return

        if path_parts == ["api", "recovery", "heartbeat"]:
            runtime = str(body.get("runtime") or "").strip().lower()
            if runtime == "launchpad" and str(body.get("instanceId") or "") != self.server.instance_id:
                self.send_error_json(HTTPStatus.CONFLICT, "This heartbeat belongs to an old Launchpad instance.")
                return
            if runtime == "houston" and not self._is_trusted_local_runtime_request():
                self.send_error_json(HTTPStatus.FORBIDDEN, "Houston recovery heartbeats must come from a local application.")
                return
            accepted = self.server.report_runtime_heartbeat(runtime, ui_ready=body.get("uiReady") is True)
            destination = self.server.claim_handoff_page() if accepted and runtime == "launchpad" else {}
            self.send_json({"ok": accepted, "accepted": accepted, **destination}, status=HTTPStatus.OK if accepted else HTTPStatus.CONFLICT)
            return

        if path_parts == ["api", "recovery", "crash"]:
            if not self._is_trusted_local_runtime_request():
                self.send_error_json(HTTPStatus.FORBIDDEN, "Crash recovery requests must come from a local application.")
                return
            runtime = str(body.get("runtime") or "").strip().lower()
            report = self.server.request_runtime_recovery(
                runtime,
                reason=str(body.get("reason") or "render_error"),
                detail=str(body.get("detail") or ""),
            )
            if report is None:
                self.send_error_json(HTTPStatus.CONFLICT, "This runtime is not currently active or is already recovering.")
                return
            self.send_json({"ok": True, "report": report, "message": report["message"]})
            return

        if path_parts == ["api", "recovery", "dismiss"]:
            report_id = str(body.get("reportId") or "")
            if not report_id or not self.server.dismiss_crash_report(report_id):
                self.send_error_json(HTTPStatus.CONFLICT, "This crash report is no longer pending.")
                return
            self.send_json({"ok": True, "message": "Crash report dismissed."})
            return

        if path_parts == ["api", "audio", "ensure"]:
            firmware_result = apply_launchpad_firmware_audio_route()
            jack_result = ensure_jack_server()
            result = start_browser_audio_monitor()
            ok = firmware_result.ok and result.ok and jack_result.ok
            message = " ".join(
                stage.message for stage in (firmware_result, jack_result, result) if stage.message
            )
            self.send_json({
                "ok": ok,
                "message": message.strip(),
                "mode": get_webkiosk_audio_mode(),
                "connectionsMade": result.connections_made,
                "firmware": firmware_result.__dict__,
                "jack": jack_result.__dict__,
            })
            return

        if path_parts == ["api", "audio", "restore-launchpad"]:
            graph_result = disconnect_houston_guitarix_routes()
            firmware_result = apply_launchpad_firmware_audio_route()
            self.send_json({
                "ok": graph_result.ok and firmware_result.ok,
                "mode": get_webkiosk_audio_mode(),
                "graph": graph_result.__dict__,
                "firmware": firmware_result.__dict__,
            }, status=HTTPStatus.OK if graph_result.ok and firmware_result.ok else HTTPStatus.SERVICE_UNAVAILABLE)
            if self.server.repair_pending.is_set():
                self.server.repair_pending.clear()
                self.server.request_shutdown_soon()
            return

        if path_parts == ["api", "audio", "volume"]:
            raw_volume = body.get("volume")
            volume = None
            if raw_volume is not None:
                try:
                    volume = int(raw_volume)
                except (TypeError, ValueError):
                    self.send_error_json(HTTPStatus.BAD_REQUEST, "Audio volume must be a number from 0 to 100.")
                    return
            muted = body.get("muted")
            if muted is not None and not isinstance(muted, bool):
                muted = str(muted).strip().lower() in {"1", "true", "yes", "on"}
            mode_result = None
            if "mode" in body:
                mode_result = set_webkiosk_audio_mode(body.get("mode"))
                if not mode_result.ok:
                    self.send_json(
                        {
                            **audio_volume_payload(),
                            "ok": False,
                            "message": mode_result.message,
                            "mode": mode_result.mode,
                        },
                        status=HTTPStatus.BAD_REQUEST,
                    )
                    return
            result = set_master_volume(volume=volume, muted=muted if isinstance(muted, bool) else None)
            message = " ".join(
                part for part in (mode_result.message if mode_result is not None else "", result.message) if part
            )
            self.send_json(
                {
                    "ok": result.ok,
                    "message": message,
                    "volume": result.volume,
                    "muted": result.muted,
                    "mode": mode_result.mode if mode_result is not None else get_webkiosk_audio_mode(),
                },
                status=HTTPStatus.OK if result.ok else HTTPStatus.BAD_REQUEST,
            )
            return

        if path_parts == ["api", "kiosk", "open"]:
            try:
                url = normalize_website_url(body.get("url"))
                # Favorites omit fragments for identity; navigation must keep them.
                fragment = urlparse(str(body.get("url") or "").strip()).fragment
                if fragment:
                    url += "#" + fragment
            except ValueError as exc:
                self.send_error_json(HTTPStatus.BAD_REQUEST, str(exc))
                return
            website = WebsiteSpec(
                website_id="external", title=urlparse(url).hostname or "Website",
                description="", url=url, icon_letter="", icon_primary="", icon_accent="",
            )
            self.open_website(website, native_link=True)
            return

        if path_parts == ["api", "kiosk", "home"]:
            self.server.complete_storage_consumers_with_prefix("website:")
            self.server.expect_runtime("launchpad", "Launchpad")
            append_json_log(
                "webkiosk",
                "return_home_requested",
                source=str(body.get("source") or "overlay"),
                url=str(body.get("url") or ""),
            )
            self.send_json({"ok": True, "url": DEFAULT_LAUNCHPAD_URL, "message": "Returning to Launchpad."})
            return

        if path_parts == ["api", "websites", "favorite"]:
            try:
                action = str(body.get("action") or "status")
                if action == "add":
                    website, added = save_favorite_website(
                        body.get("url"),
                        body.get("title"),
                    )
                    append_json_log(
                        "webkiosk",
                        "website_favorite_added" if added else "website_favorite_exists",
                        url=website.url,
                        website=website.website_id,
                    )
                    self.send_json(
                        {
                            "ok": True,
                            "favorited": True,
                            "added": added,
                            "message": "Added to Websites." if added else "Already available in Websites.",
                            "website": website_payload(website),
                        }
                    )
                    return
                if action == "remove":
                    website, removed = remove_favorite_website(body.get("url"))
                    still_favorited = website is not None and not removed
                    if website is not None:
                        append_json_log(
                            "webkiosk",
                            "website_favorite_removed" if removed else "website_favorite_builtin",
                            url=website.url,
                            website=website.website_id,
                        )
                    self.send_json(
                        {
                            "ok": True,
                            "favorited": still_favorited,
                            "removed": removed,
                            "message": (
                                "Removed from Websites."
                                if removed
                                else "This website is built into Websites."
                                if website is not None
                                else "Website was not in Websites."
                            ),
                            "website": website_payload(website) if website is not None else None,
                        }
                    )
                    return
                if action == "status":
                    is_favorite, website = favorite_status(body.get("url"))
                    self.send_json(
                        {
                            "ok": True,
                            "favorited": is_favorite,
                            "website": website_payload(website) if website is not None else None,
                        }
                    )
                    return
                raise ValueError("Unknown website favorite action.")
            except (OSError, ValueError) as exc:
                self.send_error_json(HTTPStatus.BAD_REQUEST, str(exc))
                return

        if path_parts == ["api", "log"]:
            category = str(body.get("category") or "webkiosk")
            event = str(body.get("event") or "client_event")
            fields = body.get("fields")
            if category == "webkiosk-extension" and isinstance(fields, dict):
                self.server.report_browser_event(event, fields)
                if event == "downloads_snapshot":
                    # High-frequency progress is retained in the bounded crash
                    # context above; do not turn it into synchronous disk-log
                    # traffic while the system is already moving a large pack.
                    self.send_json({"ok": True})
                    return
            # These messages have demonstrably crossed from the top-frame
            # content script into Launchpad, so they are an authoritative
            # renderer-liveness signal even if the dedicated heartbeat request
            # is blocked by a browser networking policy.
            if category == "webkiosk-extension" and isinstance(fields, dict) and fields.get("topFrame") is True:
                self.server.report_runtime_heartbeat("webkiosk")
                if event == "runtime_heartbeat":
                    self.send_json({"ok": True})
                    return
            append_json_log(category, event, **(fields if isinstance(fields, dict) else {}))
            self.send_json({"ok": True})
            return

        if path_parts == ["api", "osk", "show"]:
            result = show_system_osk()
            self.send_json({"ok": result.ok, "message": result.message}, status=HTTPStatus.OK if result.ok else HTTPStatus.BAD_REQUEST)
            return

        if path_parts == ["api", "osk", "hide"]:
            result = hide_system_osk()
            self.send_json({"ok": result.ok, "message": result.message}, status=HTTPStatus.OK if result.ok else HTTPStatus.BAD_REQUEST)
            return


        if path_parts == ["api", "wifi", "connect"]:
            result = connect_wifi(str(body.get("ssid", "")), str(body.get("password", "")))
            self.send_json(result, status=HTTPStatus.OK if result.get("ok") else HTTPStatus.BAD_REQUEST)
            return

        if parsed.path == "/api/wifi/portal":
            wifi = current_wifi_status()
            if not wifi.get("connected"):
                message = "Connect to the venue Wi-Fi first." if wifi.get("ok") else wifi["message"]
                self.send_error_json(HTTPStatus.CONFLICT, message)
                return
            ok, message = open_wifi_portal()
            self.send_json({"ok": ok, "message": message}, status=HTTPStatus.OK if ok else HTTPStatus.SERVICE_UNAVAILABLE)
            return

        if path_parts == ["api", "wifi", "disconnect"]:
            result = disconnect_wifi()
            self.send_json(result, status=HTTPStatus.OK if result.get("ok") else HTTPStatus.BAD_REQUEST)
            return

        if path_parts == ["api", "wifi", "forget"]:
            result = forget_wifi(str(body.get("ssid", "")))
            self.send_json(result, status=HTTPStatus.OK if result.get("ok") else HTTPStatus.BAD_REQUEST)
            return

        if path_parts == ["api", "ui", "ready"]:
            if not self.server.report_ui_ready(str(body.get("instanceId") or "")):
                self.send_error_json(HTTPStatus.CONFLICT, "Reload Launchpad before reporting UI readiness.")
                return
            self.server.complete_storage_consumers_with_prefix("website:")
            self.send_json({**self.server.ui_readiness_payload(), **self.server.claim_handoff_page()})
            return

        if path_parts == ["api", "apps", "houston", "launch-at-boot"]:
            enabled = body.get("enabled")
            if not isinstance(enabled, bool):
                self.send_error_json(HTTPStatus.BAD_REQUEST, "The Houston boot setting requires a boolean enabled value.")
                return
            try:
                save_houston_launch_at_boot(enabled)
            except OSError as exc:
                self.send_error_json(HTTPStatus.BAD_REQUEST, f"Unable to save Houston boot setting: {exc}")
                return
            self.send_json({"ok": True, "enabled": enabled, "message": "Houston will launch after the next device boot." if enabled else "Houston will no longer launch at boot."})
            return

        if path_parts == ["api", "footswitch", "uart"]:
            self.handle_footswitch_uart_toggle(body)
            return

        if path_parts == ["api", "footswitch", "handoff", "complete"]:
            if body.get("page") == "system" and self._is_local_ui_request():
                self.server.open_system_after_handoff.set()
            self.server.expect_runtime("launchpad", "Launchpad")
            status = self.server.complete_footswitch_handoff()
            self.send_json({"ok": True, "message": status["message"], "footswitch": status})
            return

        if path_parts in (["api", "system", "ssh", "enable"], ["api", "system", "ssh", "disable"],
                         ["api", "system", "ssh", "setup-password"]):
            if path_parts[-1] == "setup-password" and not self._is_local_ui_request():
                self.send_error_json(HTTPStatus.FORBIDDEN, "Use Launchpad on this device.")
                return
            try:
                password = body.get("password", "")
                if not isinstance(password, str):
                    raise ValueError("Invalid password.")
                self.send_json({"ok": True, "ssh": ssh_access_action(path_parts[-1], password)})
            except (RuntimeError, ValueError) as exc:
                self.send_error_json(HTTPStatus.BAD_REQUEST, str(exc))
            return

        if parsed.path == "/api/system/houston-settings":
            action = body.get("action")
            if action not in ("archive", "restore", "houston-reset", "factory-reset") or body.get("confirmed") is not True:
                self.send_error_json(HTTPStatus.BAD_REQUEST, "Choose and confirm a storage operation.")
                return
            self.handle_houston_maintenance(action, body)
            return

        if parsed.path == "/api/system/nam-mode":
            try:
                mode = body.get("mode")
                save_nam_mode(mode)
                self.send_json({"ok": True, "mode": mode})
            except ValueError as exc:
                self.send_error_json(HTTPStatus.BAD_REQUEST, str(exc))
            except OSError:
                self.send_error_json(HTTPStatus.INTERNAL_SERVER_ERROR, "Unable to save NAM mode.")
            return
        if path_parts == ["api", "system", "audio-buffer"]:
            try:
                with self.server.storage_lock:
                    if any(owner.startswith(("app:", "website:")) for owner in self.server.storage_consumers):
                        self.send_error_json(HTTPStatus.CONFLICT, "Close the running application before changing the JACK buffer.")
                        return
                    status = audio_buffer.save(body.get("frames"))
                self.send_json(status)
            except RuntimeError as exc:
                self.send_error_json(HTTPStatus.SERVICE_UNAVAILABLE, str(exc))
            except ValueError as exc:
                self.send_error_json(HTTPStatus.BAD_REQUEST, str(exc))
            except OSError:
                self.send_error_json(HTTPStatus.INTERNAL_SERVER_ERROR, "Unable to save JACK buffer size.")
            return

        if path_parts in (["api", "usb-transfer", "enable"], ["api", "usb-transfer", "disable"]):
            self.handle_usb_transfer_action(path_parts[-1])
            return

        if path_parts == ["api", "files", "samples", "import"]:
            self.handle_samples(copy=True)
            return
        if path_parts == ["api", "files", "mkdir"]:
            self.handle_file_mutation("mkdir", body)
            return

        if path_parts == ["api", "files", "rename"]:
            self.handle_file_mutation("rename", body)
            return

        if path_parts == ["api", "files", "move"]:
            self.handle_file_mutation("move", body)
            return

        if path_parts == ["api", "files", "delete"]:
            self.handle_file_mutation("delete", body)
            return

        if path_parts == ["api", "files", "trash", "empty"]:
            self.handle_empty_trash()
            return

        if path_parts == ["api", "storage", "archive"]:
            self.handle_archive_create(body)
            return

        if path_parts == ["api", "storage", "archive", "rename"]:
            self.handle_archive_rename(body)
            return

        if path_parts == ["api", "storage", "archive", "delete"]:
            self.handle_archive_delete(body)
            return

        if path_parts == ["api", "storage", "restore"]:
            self.handle_archive_restore(body)
            return

        if path_parts in (["api", "storage", "factory-reset"], ["api", "storage", "delete-houston-data"]):
            self.handle_factory_reset(full=path_parts[-1] == "factory-reset")
            return

        if path_parts in (["api", "updates", "online", "boot-check"], ["api", "updates", "online", "check"], ["api", "updates", "online", "download"], ["api", "updates", "online", "cancel"]):
            self.handle_online_update(path_parts[-1])
            return
        if path_parts in (["api", "updates", "bundles"], ["api", "updates", "usb", "prepare"]):
            self.handle_saved_update_bundles(body)
            return
        if path_parts == ["api", "updates", "install"]:
            self.handle_update_install(body)
            return

        if path_parts == ["api", "updates", "retry"]:
            self.handle_update_retry()
            return

        if path_parts == ["api", "updates", "soft"]:
            self.handle_soft_update()
            return

        if path_parts == ["api", "updates", "firmware", "flash"]:
            self.handle_firmware_flash()
            return

        if path_parts == ["api", "updates", "release-notes", "claim"]:
            try:
                self.send_json({"ok": True, **self.server.update_manager.claim_release_announcement()})
            except UpdateJobError as exc:
                self.send_error_json(HTTPStatus.CONFLICT, str(exc))
            return

        if path_parts == ["api", "updates", "release-notes", "dismiss"]:
            self.handle_release_notes_dismiss()
            return

        if path_parts == ["api", "system", "reboot"]:
            self.handle_update_reboot()
            return

        if path_parts == ["api", "system", "keyboard-layout"]:
            try:
                device_language.save_keyboard_layout(body.get("layout"))
                self.send_json({"layout": body["layout"]})
            except ValueError as exc:
                self.send_error_json(HTTPStatus.BAD_REQUEST, str(exc))
            except OSError as exc:
                self.send_error_json(HTTPStatus.SERVICE_UNAVAILABLE, str(exc))
            return

        if path_parts == ["api", "system", "language"]:
            try:
                device_language.save_language(body.get("language"))
                self.send_json({"language": body["language"]})
            except ValueError as exc:
                self.send_error_json(HTTPStatus.BAD_REQUEST, str(exc))
            except OSError as exc:
                self.send_error_json(HTTPStatus.SERVICE_UNAVAILABLE, str(exc))
            return

        if path_parts == ["api", "system", "led-calibration"]:
            if body.get("action") != "save-palette" and not self.server.footswitch_uart_active():
                self.send_error_json(HTTPStatus.CONFLICT, "Enable UART and close other apps before calibrating LEDs.")
                return
            update = self.server.update_manager.snapshot()
            if update.get("active") or (update.get("firmware") or {}).get("active") or self.server.power_manager.snapshot().get("isRunning"):
                self.send_error_json(HTTPStatus.CONFLICT, "LED calibration is unavailable during updates or power actions.")
                return
            try:
                self.send_json(led_calibration.apply(body.get("action"), body.get("whiteBalance"), body.get("pattern", "palette"), body.get("colors"), body.get("palette"), body.get("profileName"), body.get("paletteMode")))
            except ValueError as exc:
                self.send_error_json(HTTPStatus.BAD_REQUEST, str(exc))
            except Exception as exc:
                self.send_error_json(HTTPStatus.SERVICE_UNAVAILABLE, f"Unable to calibrate LEDs: {exc}")
            return

        if path_parts == ["api", "system", "power"]:
            self.handle_system_power(body)
            return

        if len(path_parts) == 4 and path_parts[:2] == ["api", "apps"]:
            self.handle_app_action(path_parts[2], path_parts[3])
            return

        if len(path_parts) == 4 and path_parts[:2] == ["api", "websites"] and path_parts[3] == "open":
            self.handle_website_open(path_parts[2])
            return

        self.send_error_json(HTTPStatus.NOT_FOUND, "Unknown API endpoint.")

    def read_json_body(self) -> dict[str, Any]:
        raw_length = self.headers.get("Content-Length", "0")
        try:
            length = max(0, int(raw_length))
        except ValueError:
            length = 0
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        try:
            parsed = json.loads(raw.decode("utf-8"))
        except Exception:
            return {}
        return parsed if isinstance(parsed, dict) else {}

    def reserve_tool_storage(self):
        owner = f"app:device-tool:{uuid.uuid4().hex}"
        with self.server.storage_lock:
            if (self.server.shutdown_requested.is_set() or self.server.storage_consumers
                    or self.server.power_manager.snapshot().get("isRunning")):
                raise ValueError("Close active content and wait for system operations before continuing.")
            self._require_application_storage()
            self.server.begin_storage_consumer(owner)
        return lambda: self.server.complete_storage_consumer(owner)

    def handle_terminal_action(self, action: str, *, package: bool = False) -> None:
        # A PTY requires an explicit same-origin browser request. In particular,
        # reject missing Origin, DNS rebinding Hosts and same-site sibling ports.
        origin = self.headers.get("Origin", "")
        host = self.headers.get("Host", "")
        allowed_hosts = {f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}", f"[::1]:{self.server.server_port}"}
        if not self._is_local_ui_request() or host not in allowed_hosts or origin != f"http://{host}":
            title = "AppMan" if package else "Terminal"
            self.send_error_json(HTTPStatus.FORBIDDEN, f"{title} requires the local Launchpad origin.")
            return
        if not package and not terminal_available():
            self.send_error_json(HTTPStatus.FORBIDDEN, "Terminal is available only when Launchpad runs as dev.")
            return
        manager = self.server.package_session if package else self.server.terminal
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length < 0 or length > 262144:
                raise ValueError("Terminal request is too large.")
            if self.headers.get_content_type() != "application/json":
                raise ValueError("Terminal requests require JSON.")
            body = self.read_json_body()
            if action == "start":
                program = package_command(body.get("key"), body.get("action")) if package else ()
                if not package or requires_password(body.get("key"), body.get("action")):
                    info = ssh_access_action("status")
                    if info.get("passwordConfigured") is False:
                        self.send_json({"ok": False, "devicePasswordRequired": True,
                                        "message": "Set a device password first."}, status=HTTPStatus.CONFLICT)
                        return
                with self.server.storage_lock:
                    if self.server.shutdown_requested.is_set() or self.server.storage_consumers or self.server.power_manager.snapshot().get("isRunning"):
                        title = "AppMan" if package else "Terminal"
                        raise ValueError(f"Close active content and wait for system operations before opening {title}.")
                    self._require_application_storage()
                    owner = "app:package" if package else f"app:terminal:{uuid.uuid4().hex}"
                    self.server.begin_storage_consumer(owner)
                    try:
                        session_id = manager.start(body.get("cols", 80), body.get("rows", 24), program=program,
                            on_finished=lambda: self.server.complete_storage_consumer(owner))
                    except Exception:
                        self.server.complete_storage_consumer(owner)
                        raise
                self.send_json({"ok": True, "sessionId": session_id})
                return
            session = manager.get(body.get("sessionId", ""))
            if action == "poll":
                self.send_json(session.poll(body.get("after", 0)))
                return
            if action == "input":
                session.write(body.get("data", ""))
            elif action == "resize":
                session.resize(body.get("cols"), body.get("rows"))
            elif action == "close":
                session.close()
            elif action == "debug-mode" and not package:
                if not self.server.request_native_recovery():
                    self.send_error_json(
                        HTTPStatus.CONFLICT,
                        "Native debug mode is unavailable during an update, power action, or shutdown.",
                    )
                    return
                self.send_json({
                    "ok": True,
                    "message": "Closing React Launchpad and opening the native recovery terminal.",
                })
                self.server.request_shutdown_soon()
                return
            else:
                raise ValueError("Unknown terminal action.")
            self.send_json({"ok": True})
        except FileManagerError as exc:
            self._send_file_error(exc)
        except (ValueError, OSError, RuntimeError) as exc:
            self.send_error_json(HTTPStatus.BAD_REQUEST, str(exc))

    def send_json(self, payload: dict[str, Any], *, status: HTTPStatus = HTTPStatus.OK) -> None:
        data = json.dumps(payload, default=_json_default).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        if not urlparse(self.path).path.startswith(("/api/terminal/", "/api/package-session/", "/api/device-tools/")):
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Private-Network", "true")
        self.end_headers()
        self.wfile.write(data)

    def send_error_json(self, status: HTTPStatus, message: str) -> None:
        self.send_json({"ok": False, "message": message}, status=status)

    @staticmethod
    def _is_protected_api_path(path: str) -> bool:
        return (
            path.startswith(("/api/terminal/", "/api/package-session/", "/api/device-tools/"))
            or path in ("/api/wifi/disconnect", "/api/wifi/portal")
            or path == "/api/packages"
            or path == "/api/kiosk/open"
            or path == "/api/files"
            or path.startswith("/api/files/")
            or path == "/api/usb-transfer"
            or path.startswith("/api/usb-transfer/")
            or path == "/api/files/storage"
            or path == "/api/storage/archives"
            or path == "/api/storage/archive"
            or path.startswith("/api/storage/archive/")
            or path == "/api/storage/restore"
            or path in ("/api/storage/factory-reset", "/api/storage/delete-houston-data")
            or path == "/api/updates/online"
            or path.startswith("/api/updates/online/")
            or path == "/api/updates/install"
            or path == "/api/updates/retry"
            or path == "/api/updates/soft"
            or path == "/api/updates/firmware/flash"
            or path == "/api/updates/status"
            or path in ("/api/updates/release-notes/dismiss", "/api/updates/release-notes/claim")
            or path == "/api/system/reboot"
            or path in ("/api/system/led-calibration", "/api/system/language", "/api/system/keyboard-layout")
            or path == "/api/system/ssh"
            or path.startswith("/api/system/ssh/")
            or path == "/api/system/temperature"
            or path == "/api/system/houston-settings"
            or path == "/api/system/nam-mode"
            or path == "/api/system/audio-buffer"
            or path == "/api/system/power"
            or path == "/api/ui/ready"
            or path == "/api/recovery/status"
            or path == "/api/recovery/dismiss"
            or path == "/api/audio/restore-launchpad"
            or path == "/api/apps/houston/launch-at-boot"
        )

    def _is_houston_system_request(self, path: str) -> bool:
        return (
            path in ("/api/system/houston-settings", "/api/system/keyboard-layout",
                     "/api/updates/release-notes/claim",
                     "/api/updates/online", "/api/updates/online/boot-check")
            and bool(self.headers.get("Origin"))
            and self.headers.get("Sec-Fetch-Site") != "cross-site"
            and self._is_trusted_local_runtime_request()
        )

    def _is_local_ui_request(self) -> bool:
        try:
            if not ipaddress.ip_address(str(self.client_address[0])).is_loopback:
                return False
        except ValueError:
            return False
        fetch_site = str(self.headers.get("Sec-Fetch-Site") or "").strip().lower()
        if fetch_site == "cross-site":
            return False
        origin = str(self.headers.get("Origin") or "").strip()
        if not origin:
            return True
        parsed = urlparse(origin)
        if parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "localhost", "::1"}:
            return False
        try:
            port = parsed.port or 80
        except ValueError:
            return False
        return port == self.server.server_port

    def _is_trusted_local_runtime_request(self) -> bool:
        try:
            if not ipaddress.ip_address(str(self.client_address[0])).is_loopback:
                return False
        except ValueError:
            return False
        origin = str(self.headers.get("Origin") or "").strip()
        if not origin:
            return True
        parsed = urlparse(origin)
        if parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "localhost", "::1"}:
            return False
        try:
            allowed_ports = {self.server.server_port}
            try:
                allowed_ports.add(int(os.getenv("HOUSTON_UI_PORT", "5173")))
            except ValueError:
                pass
            return (parsed.port or 80) in allowed_ports
        except ValueError:
            return False

    def _usb_status(self) -> dict[str, Any]:
        try:
            return usb_transfer_status()
        except UsbTransferError as exc:
            raise FileManagerLocked(str(exc)) from exc

    def _require_local_user_files(self) -> dict[str, Any]:
        status = self._usb_status()
        if status.get("mode") == "usb" or not status.get("localMounted"):
            raise FileManagerLocked("Files are connected to the USB host. Eject them on the host, then disable USB data transfer.")
        return status

    def _require_application_storage(self) -> dict[str, Any]:
        status = self._usb_status()
        if status.get("mode") == "usb" or (status.get("installed") and not status.get("localMounted")):
            raise FileManagerLocked("Files are connected to the USB host. Eject them on the host, then disable USB data transfer.")
        return status

    def _send_file_error(self, exc: FileManagerError) -> None:
        try:
            status = HTTPStatus(exc.status)
        except ValueError:
            status = HTTPStatus.BAD_REQUEST
        self.send_error_json(status, str(exc))

    def _device_storage_consumers(self) -> set[str]:
        """Houston stores live scenes on /data. The USB helper checks open transfer files at unmount."""
        owners = self.server.storage_consumers
        if self.headers.get("X-Artemis-Device-View") == "houston" and self._is_local_ui_request():
            return {owner for owner in owners if not owner.startswith("app:houston:")}
        return owners

    def handle_usb_transfer_status(self) -> None:
        try:
            status = self._usb_status()
        except FileManagerError as exc:
            self._send_file_error(exc)
            return
        self.send_json({"ok": True, "usb": status})

    def handle_usb_transfer_action(self, action: str) -> None:
        with self.server.storage_lock:
            consumers = self._device_storage_consumers()
            if action == "enable" and consumers:
                owners = ", ".join(sorted(consumers))
                self.send_error_json(HTTPStatus.CONFLICT, f"Close active Artemis content before USB transfer ({owners}).")
                return
            try:
                status = run_usb_transfer_action(action)
            except UsbTransferError as exc:
                self.send_error_json(HTTPStatus.CONFLICT, str(exc))
                return
        append_json_log("storage", f"usb_transfer_{action}", mode=status.get("mode"), localMounted=status.get("localMounted"))
        self.send_json({"ok": True, "message": status.get("message", "USB transfer state updated."), "usb": status})

    def handle_asset_library(self, query: str) -> None:
        kind = (parse_qs(query).get("kind") or [""])[0]
        with self.server.storage_lock:
            try:
                status = self._require_local_user_files()
                payload = FILE_MANAGER.asset_library(kind)
            except FileManagerError as exc:
                self._send_file_error(exc)
                return
            except OSError as exc:
                self.send_error_json(HTTPStatus.CONFLICT, f"Unable to read the library: {exc}")
                return
        self.send_json({**payload, "usb": status})

    def handle_samples(self, *, copy: bool) -> None:
        from webkiosk.samples import sample_library
        with self.server.storage_lock:
            try:
                if copy:
                    status = self._require_local_user_files()
                    if status.get("mode") != "local":
                        raise FileManagerLocked("Finish USB transfer before importing samples.")
                payload = sample_library(copy=copy)
            except FileManagerError as exc:
                self._send_file_error(exc)
                return
            except (OSError, ValueError, RuntimeError) as exc:
                self.send_error_json(HTTPStatus.CONFLICT, f"Samples unavailable. {exc}")
                return
        self.send_json(payload)

    def handle_audio_library(self) -> None:
        with self.server.storage_lock:
            try:
                status = self._require_local_user_files()
                payload = FILE_MANAGER.audio_library()
            except FileManagerError as exc:
                self._send_file_error(exc)
                return
            except OSError as exc:
                self.send_error_json(HTTPStatus.CONFLICT, f"Unable to read recordings: {exc}")
                return
        self.send_json({**payload, "usb": status})

    def handle_file_list(self, query: str) -> None:
        params = parse_qs(query)
        category = (params.get("category") or [""])[0]
        path = (params.get("path") or [""])[0]
        with self.server.storage_lock:
            try:
                status = self._usb_status()
                if FILE_MANAGER.requires_user_files_volume(category):
                    status = self._require_local_user_files()
                payload = FILE_MANAGER.list(category, path)
            except FileManagerError as exc:
                self._send_file_error(exc)
                return
            except OSError as exc:
                self.send_error_json(HTTPStatus.CONFLICT, f"Unable to read files: {exc}")
                return
        payload["usb"] = status
        self.send_json(payload)

    def handle_file_mutation(self, action: str, body: dict[str, Any]) -> None:
        category = body.get("category", "")
        with self.server.storage_lock:
            consumers = self._device_storage_consumers() if action == "delete" and category == "updates" else self.server.storage_consumers
            if consumers:
                owners = ", ".join(sorted(consumers))
                self.send_error_json(HTTPStatus.CONFLICT, f"Close active Artemis content before changing files ({owners}).")
                return
            try:
                status = self._usb_status()
                if FILE_MANAGER.requires_user_files_volume(category):
                    status = self._require_local_user_files()
                if action == "mkdir":
                    target = FILE_MANAGER.mkdir(category, body.get("directory", ""), body.get("name", ""))
                elif action == "rename":
                    target = FILE_MANAGER.rename(category, body.get("path", ""), body.get("name", ""))
                elif action == "move":
                    target = FILE_MANAGER.move(category, body.get("path", ""), body.get("targetDirectory", ""))
                elif action == "delete":
                    deleting_updates = FILE_MANAGER.policy(category).category_id == "updates"
                    if deleting_updates:
                        self._require_update_available()
                        if self.server.online_updates.snapshot().get("active"):
                            raise OnlineUpdateError("Wait for the update check or download to finish.")
                    raw_paths = body.get("paths")
                    if raw_paths is None:
                        raw_paths = [body.get("path", "")]
                    target = FILE_MANAGER.delete_many(
                        category,
                        raw_paths,
                        confirm_referenced=body.get("confirmReferenced") is True,
                    )
                    if deleting_updates:
                        self.server.online_updates.reconcile_saved_bundle(FILE_MANAGER.policy("updates").root)
                else:
                    raise FileManagerError("Unknown file operation.")
            except OnlineUpdateError as exc:
                self.send_error_json(HTTPStatus.CONFLICT, str(exc))
                return
            except FileManagerError as exc:
                self._send_file_error(exc)
                return
            except OSError as exc:
                self.send_error_json(HTTPStatus.CONFLICT, f"Unable to complete file operation: {exc}")
                return

        paths = body.get("paths") if action == "delete" else None
        append_json_log(
            "storage",
            f"file_{action}",
            category=str(category),
            path=str(body.get("path", "")),
            paths=paths if isinstance(paths, list) else None,
            target=str(target),
        )
        if action == "delete" and isinstance(target, list):
            count = len(target)
            message = f"Deleted {count} item{'s' if count != 1 else ''}."
            self.send_json({"ok": True, "message": message, "deletedCount": count, "usb": status})
            return
        self.send_json({"ok": True, "message": f"File {action} complete.", "usb": status})

    def handle_storage_report(self) -> None:
        with self.server.storage_lock:
            try:
                status = self._require_local_user_files()
                payload = storage_report()
            except FileManagerError as exc:
                self._send_file_error(exc)
                return
            except UsbTransferError as exc:
                self.send_error_json(HTTPStatus.CONFLICT, str(exc))
                return
            except OSError as exc:
                self.send_error_json(HTTPStatus.CONFLICT, f"Unable to read storage usage: {exc}")
                return
        payload["usb"] = status
        self.send_json(payload)

    def _require_storage_maintenance_ready(self) -> dict[str, Any]:
        if self.server.storage_consumers:
            owners = ", ".join(sorted(self.server.storage_consumers))
            raise UserArchiveError(f"Close active Artemis content before changing storage ({owners}).")
        return self._require_local_user_files()

    def handle_archive_list(self) -> None:
        with self.server.storage_lock:
            try:
                status = self._require_local_user_files()
                archives = list_archives()
            except FileManagerError as exc:
                self._send_file_error(exc)
                return
        self.send_json({"ok": True, "archives": archives, "usb": status})

    def handle_archive_create(self, body: dict[str, Any]) -> None:
        with self.server.storage_lock:
            try:
                status = self._require_storage_maintenance_ready()
                archive = create_archive(body.get("name"))
            except FileManagerError as exc:
                self._send_file_error(exc)
                return
            except OSError as exc:
                self.send_error_json(HTTPStatus.CONFLICT, f"Unable to archive Artemis data: {exc}")
                return
        append_json_log("storage", "archive_created", archive=archive["name"], size=archive["size"])
        self.send_json({"ok": True, "message": f"Archive saved to the USB transfer drive as {archive['name']}.", "archive": archive, "usb": status})

    def handle_archive_rename(self, body: dict[str, Any]) -> None:
        with self.server.storage_lock:
            try:
                status = self._require_local_user_files()
                archive = rename_archive(body.get("archive"), body.get("name"))
            except FileManagerError as exc:
                self._send_file_error(exc)
                return
        append_json_log("storage", "archive_renamed", archive=archive["name"])
        self.send_json({"ok": True, "message": f"Archive renamed to {archive['name']}.", "archive": archive, "usb": status})

    def handle_archive_delete(self, body: dict[str, Any]) -> None:
        with self.server.storage_lock:
            try:
                status = self._require_local_user_files()
                count = delete_archives(body.get("archives"))
            except FileManagerError as exc:
                self._send_file_error(exc)
                return
        append_json_log("storage", "archives_deleted", count=count)
        self.send_json({"ok": True, "message": f"Deleted {count} archive{'s' if count != 1 else ''}.", "deletedCount": count, "usb": status})

    def handle_archive_restore(self, body: dict[str, Any]) -> None:
        with self.server.storage_lock:
            try:
                status = self._require_storage_maintenance_ready()
                mode = body.get("mode", "restore")
                if mode not in {"restore", "merge", "inspect"}:
                    raise UserArchiveError("Unknown archive operation.")
                archive = restore_archive(body.get("archive"), merge=mode == "merge", inspect=mode == "inspect", flatten=body.get("flatten") is True)
            except FileManagerError as exc:
                self._send_file_error(exc)
                return
            except OSError as exc:
                self.send_error_json(HTTPStatus.CONFLICT, f"Unable to restore Artemis data: {exc}")
                return
        append_json_log("storage", f"archive_{mode}", archive=archive["name"])
        self.send_json({"ok": True, "message": f"{'Checked' if mode == 'inspect' else 'Merged' if mode == 'merge' else 'Restored'} Artemis data from {archive['name']}.", "archive": archive, "usb": status})

    def handle_houston_maintenance(self, action: str, body: dict[str, Any]) -> None:
        if not self.server.houston_maintenance_lock.acquire(blocking=False):
            self.send_error_json(HTTPStatus.CONFLICT, "A storage operation is already running.")
            return
        def notice(message: str, *, failed: bool = False) -> None:
            self.server.houston_maintenance_notice = {"id": uuid.uuid4().hex, "message": message, "failed": failed}

        try:
            with self.server.storage_lock:
                owners = set(self.server.storage_consumers)
                if len(owners) != 1 or not next(iter(owners)).startswith("app:houston:"):
                    raise UserArchiveError("Houston must be the only running application.")
                self._require_local_user_files()
                if action == "restore" and not any(a["name"] == body.get("archive") for a in list_archives()):
                    raise UserArchiveError("The selected archive is unavailable.")
            port = int(os.getenv("HOUSTON_API_PORT", "8765"))
            shutdown = Request(f"http://127.0.0.1:{port}/rpc", data=b'{"method":"system.shutdown"}',
                               headers={"Content-Type": "application/json"})
            with urlopen(shutdown, timeout=10) as response:
                result = json.load(response)
            if result.get("ok") is not True:
                raise UserArchiveError(result.get("error") or "Houston could not close.")
            notice("Closing Houston for storage maintenance…")
            with self.server.storage_changed:
                if not self.server.storage_changed.wait_for(lambda: owners.isdisjoint(self.server.storage_consumers), timeout=20):
                    raise UserArchiveError("Houston is still running. Storage operation cancelled.")
                self._require_storage_maintenance_ready()
                if action == "archive":
                    notice("Creating Houston archive…")
                    archive = create_archive("Houston")
                    message = f"Archive saved as {archive['name']}."
                elif action == "restore":
                    notice("Restoring Houston archive…")
                    archive = restore_archive(body["archive"], flatten=body.get("flatten") is True)
                    message = f"Restored {archive['name']}."
                else:
                    notice("Resetting Houston data…")
                    self._reset_data(full=action == "factory-reset")
                    message = "Houston data reset complete."
            notice(message)
            append_json_log("storage", action, message=message)
            if action == "factory-reset":
                self.server.request_shutdown_soon()
        except (FileManagerError, OSError, RuntimeError, ValueError) as exc:
            notice(str(exc), failed=True)
            self.send_error_json(HTTPStatus.CONFLICT, str(exc))
            return
        finally:
            self.server.houston_maintenance_lock.release()
        self.send_json({"ok": True, "message": message})

    def _reset_data(self, *, full: bool) -> None:
        if full:
            ssh = ssh_access_action("reset")
            if not ssh.get("available"):
                raise RuntimeError("SSH reset is unavailable on this system.")
            forget_all_wifi()
        reset_houston_data(full=full)
        if full:
            config_root = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
            finish_factory_reset(config_root)

    def handle_factory_reset(self, *, full: bool) -> None:
        with self.server.storage_lock:
            try:
                status = self._require_storage_maintenance_ready()
                self._reset_data(full=full)
            except FileManagerError as exc:
                self._send_file_error(exc)
                return
            except (OSError, RuntimeError) as exc:
                self.send_error_json(HTTPStatus.CONFLICT, f"Unable to complete {'factory reset' if full else 'Houston data deletion'}: {exc}")
                return
        append_json_log("storage", "factory_reset" if full else "houston_data_deleted")
        if full:
            self.server.request_shutdown_soon()
        self.send_json({"ok": True, "message": "Factory reset started. Launchpad is restarting to clear browser data." if full else "Houston data deleted.", "usb": status})

    def handle_empty_trash(self) -> None:
        with self.server.storage_lock:
            if self.server.storage_consumers:
                owners = ", ".join(sorted(self.server.storage_consumers))
                self.send_error_json(HTTPStatus.CONFLICT, f"Close active Artemis content before emptying trash ({owners}).")
                return
            try:
                status = self._require_local_user_files()
                reclaimed = FILE_MANAGER.empty_trash()
            except FileManagerError as exc:
                self._send_file_error(exc)
                return
            except OSError as exc:
                self.send_error_json(HTTPStatus.CONFLICT, f"Unable to empty trash: {exc}")
                return
        append_json_log("storage", "trash_emptied", reclaimedBytes=reclaimed)
        self.send_json({"ok": True, "message": "Trash emptied.", "reclaimedBytes": reclaimed, "usb": status})

    def _require_update_available(self) -> None:
        update = self.server.update_manager.snapshot()
        firmware = update.get("firmware") or {}
        if update.get("active") or update.get("rebootRequired") or firmware.get("active") or firmware.get("required") or firmware.get("pendingAfterReboot"):
            raise OnlineUpdateError("Finish the current update, restart and firmware steps first.")

    def handle_saved_update_bundles(self, body: dict[str, Any]) -> None:
        with self.server.storage_lock:
            try:
                self._require_update_available()
                self._require_local_user_files()
                if self.server.online_updates.snapshot().get("active") or self._device_storage_consumers():
                    raise OnlineUpdateError("Storage is busy. Try again when the current operation finishes.")
                bundles = FILE_MANAGER.saved_update_bundles(str(body.get("previousPath") or ""))
                self.server.online_updates.reconcile_saved_bundle(FILE_MANAGER.policy("updates").root)
            except FileManagerError as exc:
                self._send_file_error(exc)
                return
            except (OnlineUpdateError, OSError) as exc:
                self.send_error_json(HTTPStatus.CONFLICT, str(exc))
                return
        first = {key: bundles[0][key] for key in ("path", "name")} if bundles else None
        self.send_json({"ok": True, "bundles": bundles, "bundle": first})

    def handle_recovery_action(self, body: dict[str, Any]) -> None:
        from webkiosk import recovery
        action = body.get("action")
        try:
            if action == "inspect":
                self.send_json({"ok": True, **recovery.rollback_target()})
                return
            if action not in ("rollback", "browser", "rebuild") or body.get("confirmed") is not True:
                raise ValueError("Confirm the recovery action first.")
            with self.server.storage_lock:
                update = self.server.update_manager.snapshot()
                if (self._device_storage_consumers() or self.server.online_updates.snapshot().get("active")
                        or update.get("active") or update.get("rebootRequired")
                        or (update.get("firmware") or {}).get("active")):
                    raise RuntimeError("Finish the active operation before recovery.")
                self._require_local_user_files()
                self.server.begin_storage_consumer("update:recovery")
            try:
                if action == "rollback":
                    message = recovery.rollback(body.get("target"))
                elif action == "browser":
                    message = recovery.fresh_profile()
                else:
                    message = recovery.rebuild()
            finally:
                self.server.complete_storage_consumer("update:recovery")
            if action != "rollback" and not self.server.houston_boot_active:
                # A normal Apps launch leaves an existing Chromium behind
                # Houston. Pick up staged assets after the audio handoff.
                self.server.repair_pending.set()
            self.send_json({"ok": True, "message": message})
        except (FileManagerError, RuntimeError, ValueError, OSError, subprocess.SubprocessError) as exc:
            self.send_error_json(HTTPStatus.CONFLICT, str(exc))

    def handle_online_update(self, action: str) -> None:
        with self.server.storage_lock:
            try:
                if action == "boot-check":
                    result = self.server.online_updates.check(only_if_idle=True)
                elif action == "cancel":
                    result = self.server.online_updates.cancel()
                else:
                    self._require_update_available()
                    self._require_local_user_files()
                    if self._device_storage_consumers():
                        raise OnlineUpdateError("Close active Artemis content before checking for or downloading an update.")
                    if action == "check":
                        result = self.server.online_updates.check()
                    else:
                        self.server.begin_storage_consumer("update:download")
                        try:
                            result = self.server.online_updates.start(FILE_MANAGER.policy("updates").root)
                        except Exception:
                            self.server.complete_storage_consumer("update:download")
                            raise
            except (OnlineUpdateError, FileManagerError, OSError) as exc:
                self.send_error_json(HTTPStatus.CONFLICT, str(exc))
                return
        self.send_json({"ok": True, "online": result}, status=HTTPStatus.ACCEPTED)

    def handle_update_status(self) -> None:
        self.send_json({"ok": True, "update": self.server.update_manager.snapshot()})

    def handle_update_install(self, body: dict[str, Any]) -> None:
        with self.server.storage_lock:
            consumers = self._device_storage_consumers()
            if consumers:
                owners = ", ".join(sorted(consumers))
                self.send_error_json(HTTPStatus.CONFLICT, f"Close active Artemis content before installing an update ({owners}).")
                return
            try:
                self._require_local_user_files()
                bundle = FILE_MANAGER.update_bundle(body.get("path", ""))
            except FileManagerError as exc:
                self._send_file_error(exc)
                return
            except OSError as exc:
                self.send_error_json(HTTPStatus.CONFLICT, f"Unable to read update bundle: {exc}")
                return
            self.server.begin_storage_consumer("update:rauc")
            try:
                update = self.server.update_manager.start(bundle)
            except UpdateJobError as exc:
                self.server.complete_storage_consumer("update:rauc")
                self.send_error_json(HTTPStatus.CONFLICT, str(exc))
                return
        append_json_log("storage", "update_bundle_started", bundle=str(bundle), updateId=update.get("id", ""))
        self.send_json(
            {
                "ok": True,
                "message": "Update installation started. Artemis will show verified RAUC progress.",
                "update": update,
            },
            status=HTTPStatus.ACCEPTED,
        )

    def handle_update_retry(self) -> None:
        with self.server.storage_lock:
            consumers = self._device_storage_consumers()
            if consumers:
                owners = ", ".join(sorted(consumers))
                self.send_error_json(HTTPStatus.CONFLICT, f"Close active Artemis content before retrying an update ({owners}).")
                return
            self.server.begin_storage_consumer("update:rauc")
            try:
                update = self.server.update_manager.retry()
            except UpdateJobError as exc:
                self.server.complete_storage_consumer("update:rauc")
                self.send_error_json(HTTPStatus.CONFLICT, str(exc))
                return
        append_json_log("storage", "update_bundle_retry", updateId=update.get("id", ""), bundle=update.get("bundle", ""))
        self.send_json(
            {
                "ok": True,
                "message": "Retrying the signed Artemis update bundle.",
                "update": update,
            },
            status=HTTPStatus.ACCEPTED,
        )

    def handle_soft_update(self) -> None:
        if not source_allowed():
            self.send_error_json(HTTPStatus.CONFLICT, UNAVAILABLE)
            return
        with self.server.storage_lock:
            if self.server.storage_consumers:
                owners = ", ".join(sorted(self.server.storage_consumers))
                self.send_error_json(HTTPStatus.CONFLICT, f"Close active Artemis content before starting a soft update ({owners}).")
                return
            self.server.begin_storage_consumer("update:soft")
            try:
                update = self.server.update_manager.start_soft_update()
            except UpdateJobError as exc:
                self.server.complete_storage_consumer("update:soft")
                self.send_error_json(HTTPStatus.CONFLICT, str(exc))
                return
        append_json_log("storage", "soft_update_started", updateId=update.get("id", ""))
        self.send_json(
            {
                "ok": True,
                "message": "Soft update started. Artemis will pull, rebuild, and restart automatically.",
                "update": update,
            },
            status=HTTPStatus.ACCEPTED,
        )

    def handle_firmware_flash(self) -> None:
        with self.server.storage_lock:
            if self.server.storage_consumers:
                owners = ", ".join(sorted(self.server.storage_consumers))
                self.send_error_json(HTTPStatus.CONFLICT, f"Close active Artemis content before flashing STM32 firmware ({owners}).")
                return
            self.server.begin_footswitch_handoff("Firmware updater")
            self.server.begin_storage_consumer("update:firmware")
            try:
                update = self.server.update_manager.start_firmware()
            except Exception as exc:
                self.server.complete_footswitch_handoff()
                self.server.complete_storage_consumer("update:firmware")
                self.send_error_json(HTTPStatus.CONFLICT, str(exc))
                return
        firmware = update.get("firmware") if isinstance(update.get("firmware"), dict) else {}
        append_json_log("storage", "firmware_flash_started", image=firmware.get("image", ""), required=firmware.get("required", False))
        self.send_json(
            {
                "ok": True,
                "message": "STM32 firmware flashing started. Keep Artemis powered on.",
                "update": update,
            },
            status=HTTPStatus.ACCEPTED,
        )

    def handle_release_notes_dismiss(self) -> None:
        try:
            current = self.server.update_manager.snapshot()
            soft_update = bool(current.get("softUpdateCompleted") and not current.get("release"))
            if soft_update:
                update = self.server.update_manager.dismiss_soft_update_announcement()
            else:
                update = self.server.update_manager.dismiss_release_announcement()
        except UpdateJobError as exc:
            self.send_error_json(HTTPStatus.CONFLICT, str(exc))
            return
        append_json_log("storage", "update_announcement_dismissed")
        message = "Soft update announcement acknowledged." if soft_update else "Release notes acknowledged."
        self.send_json({"ok": True, "message": message, "update": update})

    def handle_update_reboot(self) -> None:
        with self.server.storage_lock:
            try:
                update = self.server.update_manager.prepare_reboot()
            except UpdateJobError as exc:
                self.send_error_json(HTTPStatus.CONFLICT, str(exc))
                return
        append_json_log("storage", "update_reboot_requested", updateId=update.get("id", ""))
        request_update_reboot()
        self.send_json({"ok": True, "message": "Restarting Artemis…", "update": update}, status=HTTPStatus.ACCEPTED)

    def handle_system_power(self, body: dict[str, Any]) -> None:
        action = str(body.get("action") or "").strip().lower()
        with self.server.storage_lock:
            if "app:package" in self.server.storage_consumers:
                self.send_error_json(HTTPStatus.CONFLICT, "Wait for AppMan to finish before using power controls.")
                return
            update = self.server.update_manager.snapshot()
            firmware = update.get("firmware") if isinstance(update.get("firmware"), dict) else {}
            if update.get("active") or firmware.get("active") or self.server.online_updates.snapshot().get("active"):
                self.send_error_json(HTTPStatus.CONFLICT, "Power controls are unavailable while an Artemis update is in progress.")
                return
            try:
                status = self.server.power_manager.request(action)
            except SystemPowerBusy as exc:
                self.send_error_json(HTTPStatus.CONFLICT, str(exc))
                return
            except SystemPowerError as exc:
                self.send_error_json(HTTPStatus.BAD_REQUEST, str(exc))
                return

        append_json_log("system", "power_requested", action=action)
        self.send_json({"ok": True, **status}, status=HTTPStatus.ACCEPTED)

    def send_sse_event(self, event_name: str, payload: dict[str, Any]) -> None:
        data = json.dumps(payload, default=_json_default)
        frame = f"event: {event_name}\ndata: {data}\n\n".encode("utf-8")
        self.wfile.write(frame)
        self.wfile.flush()

    def handle_footswitch_uart_toggle(self, body: dict[str, Any]) -> None:
        raw_enabled = body.get("enabled")
        if isinstance(raw_enabled, bool):
            enabled = raw_enabled
        elif raw_enabled is None:
            enabled = not bool(self.server.footswitch_status_payload().get("enabled"))
        else:
            enabled = str(raw_enabled).strip().lower() not in {"0", "false", "no", "off"}

        try:
            status = self.server.set_footswitch_uart_enabled(enabled)
        except Exception as exc:
            self.send_error_json(HTTPStatus.BAD_REQUEST, f"Unable to update footswitch UART setting: {exc}")
            return

        self.send_json({"ok": True, "message": status["message"], "footswitch": status})

    def handle_footswitch_events(self) -> None:
        events: queue.Queue[dict[str, Any]] = queue.Queue()
        unsubscribe: Callable[[], None] | None = None
        stream_registered = False
        observed_generation = self.server.current_footswitch_listener_generation()
        next_keepalive = time.monotonic() + 15

        def close_subscription() -> None:
            nonlocal unsubscribe, stream_registered
            if unsubscribe is not None:
                unsubscribe()
                unsubscribe = None
            if stream_registered:
                self.server.unregister_footswitch_stream_subscription()
                stream_registered = False

        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "keep-alive")
        self.send_header("X-Accel-Buffering", "no")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.close_connection = False

        try:
            self.wfile.write(b": launchpad footswitch stream\n\n")
            self.wfile.flush()
            while not self.server.shutdown_requested.is_set():
                current_generation = self.server.current_footswitch_listener_generation()
                if current_generation != observed_generation:
                    close_subscription()
                    observed_generation = current_generation

                if not self.server.midi_input_active():
                    close_subscription()
                    self.send_sse_event("footswitch-status", {"ok": True, "footswitch": self.server.footswitch_status_payload()})
                    self.server.wait_for_footswitch_state_change(15)
                    continue

                if unsubscribe is None:
                    try:
                        unsubscribe = subscribe_footswitch_events(events.put, include_uart=self.server.footswitch_uart_enabled)
                        self.server.register_footswitch_stream_subscription()
                        stream_registered = True
                        observed_generation = self.server.current_footswitch_listener_generation()
                    except Exception as exc:
                        self.send_sse_event(
                            "footswitch-status",
                            {
                                "ok": False,
                                "message": f"Footswitch listener unavailable: {exc}",
                                "footswitch": self.server.footswitch_status_payload(),
                            },
                        )
                        self.server.wait_for_footswitch_state_change(3)
                        continue

                try:
                    payload = events.get(timeout=1)
                except queue.Empty:
                    self.server.wait_for_footswitch_state_change(0.25)
                    if time.monotonic() >= next_keepalive:
                        self.wfile.write(b": keepalive\n\n")
                        self.wfile.flush()
                        next_keepalive = time.monotonic() + 15
                    continue

                self.send_sse_event(
                    "footswitch",
                    {
                        "ok": True,
                        "method": FOOTSWITCH_EVENT_METHOD,
                        "params": payload,
                    },
                )
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            close_subscription()

    def handle_footswitch_poll(self, query: str) -> None:
        params = parse_qs(query)
        try:
            after_sequence = int((params.get("after") or ["0"])[0])
        except (TypeError, ValueError):
            after_sequence = 0
        try:
            timeout_seconds = float((params.get("timeout") or ["25"])[0])
        except (TypeError, ValueError):
            timeout_seconds = 25.0

        try:
            active = self.server.ensure_footswitch_events()
        except Exception as exc:
            append_json_log("footswitch", "poll_listener_error", afterSequence=after_sequence, timeoutSeconds=timeout_seconds, error=str(exc))
            self.send_error_json(HTTPStatus.SERVICE_UNAVAILABLE, f"Footswitch listener unavailable: {exc}")
            return

        if not active:
            append_json_log("footswitch", "poll_inactive_wait", afterSequence=after_sequence, timeoutSeconds=timeout_seconds, status=self.server.footswitch_status_payload())
            self.server.wait_for_footswitch_state_change(max(0.0, min(timeout_seconds, 30.0)))
            try:
                active = self.server.ensure_footswitch_events()
            except Exception as exc:
                append_json_log("footswitch", "poll_listener_error", afterSequence=after_sequence, timeoutSeconds=timeout_seconds, error=str(exc))
                self.send_error_json(HTTPStatus.SERVICE_UNAVAILABLE, f"Footswitch listener unavailable: {exc}")
                return

            if not active:
                append_json_log("footswitch", "poll_inactive", afterSequence=after_sequence, timeoutSeconds=timeout_seconds, status=self.server.footswitch_status_payload())
                self.send_json({
                    "ok": True,
                    "method": FOOTSWITCH_EVENT_METHOD,
                    "event": None,
                    "nextSequence": max(after_sequence, self.server.footswitch_latest_sequence),
                    "footswitch": self.server.footswitch_status_payload(),
                })
                return

        event = self.server.poll_footswitch_event(after_sequence, timeout_seconds)
        next_sequence = int(event.get("sequence") or after_sequence) if event is not None else max(
            after_sequence,
            self.server.footswitch_latest_sequence,
        )
        if event is not None:
            append_json_log("footswitch", "poll_event", afterSequence=after_sequence, nextSequence=next_sequence, footswitchEvent=event)
        elif os.getenv("LAUNCHPAD_FOOTSWITCH_POLL_TRACE", "").strip().lower() in {"1", "true", "yes", "on"}:
            append_json_log("footswitch", "poll_timeout", afterSequence=after_sequence, nextSequence=next_sequence)
        self.send_json({
            "ok": True,
            "method": FOOTSWITCH_EVENT_METHOD,
            "event": event,
            "nextSequence": next_sequence,
        })

    def handle_app_action(self, app_id: str, action: str) -> None:
        if app_id == "terminal":
            self.send_error_json(HTTPStatus.BAD_REQUEST, "Open Terminal through the local Launchpad terminal UI.")
            return
        app = APP_BY_ID.get(app_id)
        if app is None:
            self.send_error_json(HTTPStatus.NOT_FOUND, f"Unknown application: {app_id}")
            return

        if action == "launch":
            storage_owner = f"app:{app.app_id}:{time.monotonic_ns()}"
            with self.server.storage_lock:
                active_update = next((owner for owner in self.server.storage_consumers if owner.startswith("update:")), "")
                if active_update:
                    self.send_error_json(HTTPStatus.CONFLICT, f"Wait for the Artemis update to finish ({active_update}).")
                    return
                active_app = next(
                    (owner for owner in self.server.storage_consumers if owner.startswith(f"app:{app.app_id}:")),
                    "",
                )
                if active_app:
                    self.send_error_json(HTTPStatus.CONFLICT, f"{app.title} is already starting or running.")
                    return
                try:
                    self._require_application_storage()
                except FileManagerError as exc:
                    self._send_file_error(exc)
                    return
                self.server.begin_storage_consumer(storage_owner)

            def complete_app_handoff(_returncode: int | None) -> None:
                self.server.complete_storage_consumer(storage_owner)
                if app.app_id in {"houston", "groovebox"}:
                    self.server.complete_footswitch_handoff()
                if app.app_id == "houston":
                    self.server.houston_exited.set()

            if app.app_id == "houston":
                self.server.begin_footswitch_handoff("Houston")
                ok, message = launch_application(
                    app,
                    delay_seconds=HOUSTON_LAUNCH_DELAY_SECONDS,
                    on_exit=complete_app_handoff,
                    boot_release=self.server.houston_boot_active and self.server.houston_boot_release,
                    ready_probe=houston_runtime_ready,
                    startup_timeout_seconds=HOUSTON_LAUNCH_TIMEOUT_SECONDS,
                )
                if not ok:
                    self.server.complete_storage_consumer(storage_owner)
                    self.server.complete_footswitch_handoff()
                else:
                    self.server.expect_runtime("houston", "Houston")
            elif app.app_id == "groovebox":
                jack_result = ensure_jack_server()
                firmware_result = apply_launchpad_firmware_audio_route()
                if not jack_result.ok or not firmware_result.ok:
                    self.server.complete_storage_consumer(storage_owner)
                    failures = [
                        stage.message for stage in (jack_result, firmware_result) if not stage.ok
                    ]
                    ok = False
                    message = "Cannot launch Groovebox: " + " ".join(failures)
                else:
                    self.server.begin_footswitch_handoff("Groovebox")
                    ok, message = launch_application(
                        app,
                        delay_seconds=GROOVEBOX_LAUNCH_DELAY_SECONDS,
                        on_exit=complete_app_handoff,
                        ready_probe=groovebox_runtime_ready,
                        startup_timeout_seconds=GROOVEBOX_LAUNCH_TIMEOUT_SECONDS,
                    )
                    if not ok:
                        self.server.complete_storage_consumer(storage_owner)
                        self.server.complete_footswitch_handoff()
            else:
                ok, message = launch_application(app, on_exit=complete_app_handoff)
                if not ok:
                    self.server.complete_storage_consumer(storage_owner)
        elif action in {"install", "update", "uninstall"}:
            if app.standard and action in {"update", "uninstall"}:
                self.send_error_json(
                    HTTPStatus.BAD_REQUEST,
                    f"{app.title} updates are managed by the Artemis system, and removing {app.title} is not supported.",
                )
                return
            if action == "uninstall" and not app.uninstall_supported:
                self.send_error_json(HTTPStatus.BAD_REQUEST, f"Launchpad cannot uninstall {app.title}.")
                return
            ok, message = run_script_action(app, action)
        else:
            self.send_error_json(HTTPStatus.NOT_FOUND, f"Unknown application action: {action}")
            return
        self.send_json({"ok": ok, "message": message, "catalog": catalog_payload(self.server)}, status=HTTPStatus.OK if ok else HTTPStatus.BAD_REQUEST)


    def handle_website_open(self, website_id: str) -> None:
        website = find_website(website_id)
        if website is None:
            self.send_error_json(HTTPStatus.NOT_FOUND, f"Unknown website: {website_id}")
            return
        self.open_website(website)

    def open_website(self, website: WebsiteSpec, *, native_link: bool = False) -> None:
        connectivity = internet_connection_status()
        if not connectivity.get("ok"):
            append_json_log(
                "webkiosk",
                "website_launch_blocked_offline",
                website=website.website_id,
                url=website.url,
                message=str(connectivity.get("message") or ""),
            )
            self.send_json(
                {
                    "ok": False,
                    "offline": True,
                    "message": str(connectivity.get("message") or "Connect Artemis to Wi-Fi before opening a website."),
                },
                status=HTTPStatus.SERVICE_UNAVAILABLE,
            )
            return
        storage_owner = f"website:{website.website_id}"
        with self.server.storage_lock:
            active_update = next((owner for owner in self.server.storage_consumers if owner.startswith("update:")), "")
            if active_update:
                self.send_error_json(HTTPStatus.CONFLICT, f"Wait for the Artemis update to finish ({active_update}).")
                return
            try:
                self._require_application_storage()
            except FileManagerError as exc:
                self._send_file_error(exc)
                return
            self.server.complete_storage_consumers_with_prefix("website:")
            self.server.begin_storage_consumer(storage_owner)
        jack_result = ensure_jack_server()
        firmware_result = apply_launchpad_firmware_audio_route()
        audio_result = start_browser_audio_monitor()
        audio_ok = firmware_result.ok and jack_result.ok and audio_result.ok
        audio_message = " ".join(
            stage.message for stage in (firmware_result, jack_result, audio_result) if stage.message
        )
        if native_link:
            ok, message = open_kiosk_url(website.url)
            if not ok:
                self.server.complete_storage_consumer(storage_owner)
                self.send_error_json(HTTPStatus.SERVICE_UNAVAILABLE, message)
                return
        self.server.expect_runtime("webkiosk", website.title)
        self.send_json({
            "ok": True,
            "url": website.url,
            "message": f"Opening {website.title}. {audio_message.strip()}",
            "audio": {
                "ok": audio_ok,
                "message": audio_message.strip(),
                "connectionsMade": audio_result.connections_made,
                "mode": get_webkiosk_audio_mode(),
                "firmware": firmware_result.__dict__,
                "jack": jack_result.__dict__,
            },
        })

    def serve_static(self, request_path: str, *, head_only: bool = False) -> None:
        static_dir = self.server.static_dir
        if not static_dir.exists():
            self.send_error(HTTPStatus.SERVICE_UNAVAILABLE, "Launchpad UI has not been built.")
            return

        clean_path = unquote(request_path).split("?", 1)[0].lstrip("/")
        requested = (static_dir / clean_path).resolve() if clean_path else static_dir / "index.html"
        if not str(requested).startswith(str(static_dir.resolve())):
            self.send_error(HTTPStatus.FORBIDDEN)
            return
        if requested.is_dir():
            requested = requested / "index.html"
        if not requested.exists():
            requested = static_dir / "index.html"
        if not requested.exists():
            self.send_error(HTTPStatus.NOT_FOUND)
            return

        content_type = mimetypes.guess_type(str(requested))[0] or "application/octet-stream"
        data = requested.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        if requested.name == "index.html":
            if "device" in parse_qs(urlparse(self.path).query):
                port = int(os.environ.get("HOUSTON_UI_PORT", "5173"))
                self.send_header("Content-Security-Policy", f"frame-ancestors 'self' http://127.0.0.1:{port} http://localhost:{port}")
            self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if not head_only:
            self.wfile.write(data)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Launch the Artemis Launchpad React kiosk.")
    parser.add_argument("--host", default=os.getenv("LAUNCHPAD_HOST", DEFAULT_HOST))
    parser.add_argument("--port", type=int, default=int(os.getenv("LAUNCHPAD_PORT", str(DEFAULT_PORT))))
    parser.add_argument("--no-kiosk", action="store_true", help="Serve the React app without launching Chromium.")
    return parser.parse_args()


def launch_chromium(url: str) -> subprocess.Popen[bytes] | None:
    chromium_bin = resolve_chromium()
    if chromium_bin is None:
        print("Launchpad could not find chromium, chromium-browser, or google-chrome.", flush=True)
        return None

    # A browser surviving an interrupted shutdown may be unresponsive or may
    # have been started without kiosk flags. Chromium's profile handoff cannot
    # reconfigure that process, so replace only Launchpad's browser at startup.
    terminate_launchpad_browser()
    command = build_launchpad_kiosk_command(chromium_bin, url)
    env = os.environ.copy()
    audio_env = browser_audio_env()
    env.update(audio_env)
    log_dir = launchpad_log_dir().expanduser()
    log_dir.mkdir(parents=True, exist_ok=True)
    chromium_log_path = log_dir / "chromium.log"
    append_json_log("browser", "launch_chromium", command=command, audioEnv=audio_env, cwd=str(ROOT_DIR), logPath=str(chromium_log_path))
    try:
        with open(chromium_log_path, "ab", buffering=0) as chromium_log:
            chromium_log.write(f"\n[{time.strftime('%Y-%m-%d %H:%M:%S')}] Launching: {' '.join(command)}\n".encode("utf-8", errors="replace"))
            process = subprocess.Popen(
                command,
                cwd=str(ROOT_DIR),
                env=env,
                stdout=chromium_log,
                stderr=chromium_log,
                start_new_session=True,
            )
    except Exception as exc:
        append_json_log("browser", "launch_chromium_error", command=command, error=str(exc))
        return None
    append_json_log("browser", "chromium_started", pid=process.pid, logPath=str(chromium_log_path))

    def watch_chromium_exit() -> None:
        returncode = process.wait()
        append_json_log("browser", "chromium_exited", pid=process.pid, returncode=returncode, logPath=str(chromium_log_path))

    threading.Thread(target=watch_chromium_exit, daemon=True).start()
    return process


def install_signal_handlers(server: LaunchpadServer) -> None:
    def _quit(_signum: int, _frame: object | None) -> None:
        server.request_shutdown()

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(sig, _quit)
        except Exception:
            continue


def start_initial_audio_bringup() -> threading.Thread:
    """Initialize optional hardware without delaying the recovery UI."""

    def run() -> None:
        try:
            with startup_span("audio.bringup"):
                audio_results = ensure_launchpad_audio_bringup()
        except Exception as exc:
            append_json_log("launchpad", "audio_bringup_error", error=str(exc))
            print(f"Launchpad audio initialization failed: {exc}", flush=True)
            return

        for result in audio_results:
            append_json_log("launchpad", "audio_stage", stage=result.stage, ok=result.ok, message=result.message, detail=result.detail)
            print(f"Launchpad audio {result.stage}: {result.message}" + (f" {result.detail}" if result.detail else ""), flush=True)

    thread = threading.Thread(target=run, name="launchpad-audio-bringup", daemon=True)
    thread.start()
    return thread


def run_houston_boot_session(server: LaunchpadServer) -> bool:
    """Return true if Houston started and owned the hardware during this boot."""
    try:
        if not claim_houston_boot_launch():
            return False
        update = server.update_manager.snapshot(houston_boot=True)
        firmware = update.get("firmware") or {}
        if (update.get("active")
                or update.get("rebootRequired") or firmware.get("active")
                or firmware.get("required") or firmware.get("pendingAfterReboot")):
            return False

        if server.shutdown_requested.is_set():
            return False
        # JACK starts independently of the kiosk on managed devices.
        with startup_span("audio.jack"):
            jack = ensure_startup_jack_server()
        append_json_log("launchpad", "audio_stage", stage=jack.stage, ok=jack.ok, message=jack.message, detail=jack.detail)
        if server.shutdown_requested.is_set():
            return False
        host = server.server_address[0]
        if host in {"0.0.0.0", "::"}:
            host = DEFAULT_HOST
        server.houston_exited.clear()
        server.houston_boot_release = bool(update.get("release"))
        server.houston_boot_active = True
        request = Request(
            f"http://{host}:{server.server_port}/api/apps/houston/launch",
            data=b"{}",
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(request, timeout=HOUSTON_LAUNCH_TIMEOUT_SECONDS + 10) as response:
            result = json.load(response)
        append_json_log("launchpad", "houston_boot_launch", ok=result.get("ok"), message=result.get("message"))
        if result.get("ok"):
            while not server.houston_exited.wait(0.25):
                if server.shutdown_requested.is_set():
                    break
            return True
    except Exception as exc:
        append_json_log("launchpad", "houston_boot_launch_error", error=str(exc))
        print(f"Houston boot launch failed: {exc}", flush=True)
    finally:
        if server.houston_boot_active:
            with server.ui_ready_lock:
                server.houston_boot_active = False
                server.ui_ready.clear()
                server.ui_ready_at = None
    return False


def start_boot_session(server: LaunchpadServer, *, kiosk: bool) -> None:
    # The direct session returns when Houston releases the hardware.
    houston_started = kiosk and run_houston_boot_session(server)
    if not server.shutdown_requested.is_set():
        server.start_firmware_heartbeat(bootstrap=not houston_started)
        start_initial_audio_bringup()


def complete_pending_browser_reset() -> None:
    marker = houston_root().parent / ".factory-reset-browser-pending"
    if not marker.exists():
        return
    # Keep the marker on failure so the next startup retries cleanup.
    terminate_launchpad_browser()
    profile = chromium_profile_dir()
    if profile.is_symlink():
        profile.unlink()
    elif profile.exists():
        shutil.rmtree(profile)
    marker.unlink()


def main() -> int:
    args = parse_args()
    url = f"http://{args.host}:{args.port}/"
    if args.host == DEFAULT_HOST and args.port == DEFAULT_PORT:
        url = DEFAULT_LAUNCHPAD_URL

    complete_pending_browser_reset()
    with startup_span("state-directories"):
        ensure_houston_user_dirs()
    with startup_span("display-brightness"):
        display_brightness.restore_display_brightness()
    with startup_span("log-maintenance"):
        prune_logs()
    with startup_span("http-server"):
        server = LaunchpadServer((args.host, args.port), LaunchpadRequestHandler, static_dir=UI_DIST_DIR)
    os.environ["LAUNCHPAD_PORT"] = str(server.server_port)
    start_download_normalizer(server.storage_lock)
    install_signal_handlers(server)

    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server_thread.start()
    server.start_runtime_watchdog()
    startup_event("http-listening", "ready")
    print(f"Launchpad serving {url}", flush=True)
    start_boot_session(server, kiosk=not args.no_kiosk)

    browser_launch_failed = False
    if not args.no_kiosk and not server.shutdown_requested.is_set():
        # Houston may have staged offline repairs while its embedded updater
        # was using this server. Switch only when opening the standalone UI.
        from webkiosk import recovery, website_catalog
        repaired = recovery.runtime() / "current"
        if (repaired / "ui/dist/index.html").is_file():
            server.static_dir = (repaired / "ui/dist").resolve()
            website_catalog.KIOSK_DISMISS_EXTENSION_DIR = repaired / "webkiosk/dismiss_extension"
        if (recovery.runtime() / "browser").is_dir():
            os.environ["LAUNCHPAD_CHROMIUM_PROFILE_DIR"] = str((recovery.runtime() / "browser").resolve())
        # Start supervision before Chromium paints so a startup-time white
        # screen is recoverable even if the React readiness callback never ran.
        server.expect_runtime("launchpad", "Launchpad")
        browser_started_at = time.monotonic()
        with startup_span("chromium-launch"):
            server.browser_process = launch_chromium(url)
        browser = server.browser_process
        if browser is None:
            browser_launch_failed = True
            append_json_log("browser", "launch_chromium_unavailable", url=url)
            server.request_shutdown()
        else:
            try:
                while browser.poll() is None and not server.shutdown_requested.is_set():
                    time.sleep(0.25)
            finally:
                returncode = browser.poll()
                browser_runtime = time.monotonic() - browser_started_at
                # Chromium uses the existing process for a matching profile. In
                # that case the launcher navigates the open kiosk window, exits
                # successfully almost at once, and prints "Opening in existing
                # browser session". Keep serving that reused window; otherwise
                # it is left on a black page as soon as port 8764 disappears.
                browser_session_reused = (
                    not server.shutdown_requested.is_set()
                    and returncode == 0
                    and browser_runtime < CHROMIUM_REUSE_EXIT_SECONDS
                    and launchpad_browser_running()
                )
                if browser_session_reused:
                    server.browser_session_reused = True
                    server.browser_process = None
                    append_json_log(
                        "browser",
                        "chromium_session_reused",
                        url=url,
                        launcherPid=browser.pid,
                        runtimeSeconds=round(browser_runtime, 3),
                    )
                elif not server.shutdown_requested.is_set():
                    # A live update must finish before the wrapper recycles us.
                    # Retry until the interlock is released, retaining the exit.
                    while not server.shutdown_requested.is_set():
                        if server.recover_browser_exit(pid=browser.pid, returncode=returncode, runtime_seconds=browser_runtime):
                            break
                        time.sleep(0.25)
                else:
                    server.request_shutdown()

    try:
        while not server.shutdown_requested.is_set():
            if server.browser_session_reused and not launchpad_browser_running():
                if server.recover_browser_exit(pid=None, returncode=None, runtime_seconds=time.monotonic() - browser_started_at):
                    break
            time.sleep(0.25)
    except KeyboardInterrupt:
        server.request_shutdown()

    server.shutdown()
    server.stop_firmware_heartbeat()
    server.stop_runtime_watchdog()
    server.server_close()
    return 1 if browser_launch_failed or server.native_recovery_requested.is_set() else 0


if __name__ == "__main__":
    raise SystemExit(main())
