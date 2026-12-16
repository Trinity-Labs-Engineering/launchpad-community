from __future__ import annotations

import json
import os
import signal
import socket
import subprocess
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import ExitStack
from pathlib import Path
from urllib.request import urlopen

from webkiosk import audio_buffer
from webkiosk.app_catalog import (
    ApplicationSpec,
    ROOT_DIR,
    application_launch_block_reason,
    resolve_first_available_command,
)
from webkiosk.audio_bringup import apply_launchpad_firmware_audio_route, browser_audio_env
from webkiosk.audio_routing import start_browser_audio_monitor
from webkiosk.data_paths import ensure_houston_user_dirs, houston_data_dir, houston_recordings_dir, launchpad_log_dir
from webkiosk.launchpad_logging import append_json_log
from webkiosk.website_catalog import WebsiteSpec, build_kiosk_command, build_launchpad_kiosk_command, resolve_chromium

StatusCallback = Callable[[str, bool], None]

DEFAULT_HOUSTON_LOADING_STATUS = {
    "title": "Houston",
    "message": "Starting Houston",
    "detail": "Preparing the audio engine.",
    "completed": 0,
    "total": 7,
    "progress": 0.0,
    "dismissed": False,
}


def houston_loading_status_path(environment: dict[str, str] | None = None) -> Path:
    env = environment if environment is not None else os.environ
    configured = str(env.get("HOUSTON_LOADING_SCREEN_STATUS_FILE") or "").strip()
    if configured:
        return Path(configured).expanduser()
    return houston_data_dir() / "state" / "houston" / "loading_screen_status.json"


def initialise_houston_loading_status(path: Path) -> None:
    """Replace stale status before the delayed Houston process starts."""

    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        temporary.write_text(json.dumps(DEFAULT_HOUSTON_LOADING_STATUS), encoding="utf-8")
        os.replace(temporary, path)
    finally:
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass


def read_houston_loading_status() -> dict[str, object]:
    """Return the bounded progress payload written by Houston's audio stack."""

    path = houston_loading_status_path()
    try:
        stat = path.stat()
        raw_payload = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw_payload, dict):
            raise ValueError("Houston loading status is not an object")
    except (OSError, ValueError, json.JSONDecodeError):
        return {"ok": True, "available": False, **DEFAULT_HOUSTON_LOADING_STATUS}

    def text_value(name: str) -> str:
        value = raw_payload.get(name)
        if value is None:
            value = DEFAULT_HOUSTON_LOADING_STATUS[name]
        return str(value)[:1000]

    try:
        total = max(1, int(raw_payload.get("total", DEFAULT_HOUSTON_LOADING_STATUS["total"])))
    except (TypeError, ValueError):
        total = int(DEFAULT_HOUSTON_LOADING_STATUS["total"])
    try:
        completed = max(0, min(total, int(raw_payload.get("completed", 0))))
    except (TypeError, ValueError):
        completed = 0
    try:
        progress = max(0.0, min(1.0, float(raw_payload.get("progress", completed / total))))
    except (TypeError, ValueError):
        progress = completed / total

    return {
        "ok": True,
        "available": True,
        "title": text_value("title"),
        "message": text_value("message"),
        "detail": text_value("detail"),
        "completed": completed,
        "total": total,
        "progress": progress,
        "dismissed": raw_payload.get("dismissed") is True,
        "updatedAt": stat.st_mtime,
    }


def _local_connect_host(value: str) -> str:
    host = value.strip() or "127.0.0.1"
    return "127.0.0.1" if host in {"0.0.0.0", "::"} else host


def houston_runtime_ready(*, probe_timeout_seconds: float = 0.2) -> bool:
    """Return true once Houston's HTTP, WebSocket, and UI listeners are ready."""
    api_host = _local_connect_host(os.getenv("HOUSTON_API_HOST", "127.0.0.1"))
    api_port = int(os.getenv("HOUSTON_API_PORT", "8765"))
    ws_host = _local_connect_host(os.getenv("HOUSTON_WS_HOST", "127.0.0.1"))
    ws_port = int(os.getenv("HOUSTON_WS_PORT", "8766"))
    ui_host = _local_connect_host(os.getenv("HOUSTON_UI_HOST", "127.0.0.1"))
    ui_port = int(os.getenv("HOUSTON_UI_PORT", "5173"))
    timeout = max(0.05, float(probe_timeout_seconds))

    try:
        with urlopen(f"http://{api_host}:{api_port}/health", timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
        if response.status != 200 or not isinstance(payload, dict) or payload.get("ok") is not True:
            return False

        for host, port in ((ws_host, ws_port), (ui_host, ui_port)):
            with socket.create_connection((host, port), timeout=timeout):
                pass
    except (OSError, TimeoutError, ValueError, json.JSONDecodeError):
        return False
    return True


def groovebox_runtime_ready(*, probe_timeout_seconds: float = 0.2) -> bool:
    """Return true once Groovebox's API and static UI listeners are ready."""
    api_host = _local_connect_host(os.getenv("GROOVEBOX_API_HOST", "127.0.0.1"))
    api_port = int(os.getenv("GROOVEBOX_API_PORT", "8765"))
    ui_host = _local_connect_host(os.getenv("GROOVEBOX_UI_HOST", "127.0.0.1"))
    ui_port = int(os.getenv("GROOVEBOX_UI_PORT", "5173"))
    timeout = max(0.05, float(probe_timeout_seconds))

    try:
        with urlopen(f"http://{api_host}:{api_port}/api/health", timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
        if response.status != 200 or not isinstance(payload, dict):
            return False
        if payload.get("ok") is not True or payload.get("service") != "groovebox":
            return False
        with socket.create_connection((ui_host, ui_port), timeout=timeout):
            pass
    except (OSError, TimeoutError, ValueError, json.JSONDecodeError):
        return False
    return True


def _houston_loading_pid_file() -> Path:
    return Path(os.getenv("HOUSTON_LOADING_SCREEN_PID_FILE",
                          str(houston_data_dir() / "run" / "houston" / "loading_screen.pid"))).expanduser()








def _terminate_process_group(process: subprocess.Popen[bytes], *, grace_seconds: float = 1.0) -> None:
    """Stop a launch and every child it created in its dedicated session."""
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    except OSError:
        try:
            process.terminate()
        except OSError:
            return

    deadline = time.monotonic() + max(0.0, grace_seconds)
    while time.monotonic() < deadline:
        try:
            os.killpg(process.pid, 0)
        except ProcessLookupError:
            return
        except OSError:
            break
        time.sleep(0.05)

    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    except OSError:
        try:
            process.kill()
        except OSError:
            pass


def launch_application(
    app: ApplicationSpec,
    *,
    delay_seconds: float = 0.0,
    on_exit: Callable[[int | None], None] | None = None,
    ready_probe: Callable[[], bool] | None = None,
    startup_timeout_seconds: float = 0.0,
    min_uptime_seconds: float = 0.0,
    boot_release: bool = False,
) -> tuple[bool, str]:
    blocked = application_launch_block_reason(app)
    if blocked:
        return False, blocked
    command = resolve_first_available_command(app)
    if command is None:
        missing = " or ".join(candidate[0] for candidate in app.command_candidates)
        return False, f"Cannot launch {app.title}: missing executable ({missing})."

    env = os.environ.copy()
    if app.app_id in {"houston", "groovebox"} and env.get("ARTEMIS_JACK_SERVICE_MANAGED") == "1":
        frames = audio_buffer.jack_runtime_value("jack_bufsize")
        if frames is not None:
            env["JACK_FRAMES_PER_PERIOD"] = str(frames)
    stdout_target = subprocess.DEVNULL
    stderr_target = subprocess.DEVNULL

    if app.app_id == "houston":
        ensure_houston_user_dirs()
        data_dir = houston_data_dir()
        recordings_dir = houston_recordings_dir()
        log_root = data_dir / "logs" / "houston"
        env["HOUSTON_BOOT_RELEASE"] = "1" if boot_release else "0"
        env["HOUSTON_POWER_VIA_LAUNCHPAD"] = "1"
        env.setdefault("HOUSTON_DATA_DIR", str(data_dir))
        env.setdefault("HOUSTON_RECORDINGS_DIR", str(recordings_dir))
        env.setdefault("HOUSTON_BACKEND_LOG", str(log_root / "backend.log"))
        env.setdefault("HOUSTON_AUDIO_LOG_DIR", str(log_root / "audio"))
        env.setdefault("HOUSTON_UART_LOG_DIR", str(log_root))
        env.setdefault("HOUSTON_PLUGIN_LOG_DIR", str(log_root / "plugins"))
        env.setdefault("HOUSTON_UI_SERVER_LOG", str(log_root / "ui-http.log"))
        env.setdefault("HOUSTON_LOADING_SCREEN_STATUS_FILE", str(data_dir / "state" / "houston" / "loading_screen_status.json"))
        env["HOUSTON_LOADING_SCREEN_PID_FILE"] = str(_houston_loading_pid_file())
        env.setdefault("HOUSTON_CHROMIUM_PROFILE_DIR", str(data_dir / "houston-chromium-profile"))
        # Houston renders startup progress in its own Wayland browser.
        env["HOUSTON_LOADING_SCREEN"] = "0"
        try:
            Path(env["HOUSTON_LOADING_SCREEN_PID_FILE"]).expanduser().unlink()
        except FileNotFoundError:
            pass
        except OSError as exc:
            append_json_log("webkiosk", "houston_loading_pid_cleanup_failed", error=str(exc))
        try:
            initialise_houston_loading_status(houston_loading_status_path(env))
        except OSError as exc:
            append_json_log("webkiosk", "houston_loading_status_init_failed", error=str(exc))
        log_dir = launchpad_log_dir().expanduser()
        log_dir.mkdir(parents=True, exist_ok=True)
        log_path = log_dir / "houston-launch.log"
    elif app.app_id == "groovebox":
        ensure_houston_user_dirs()
        data_dir = Path(os.getenv("GROOVEBOX_DATA_DIR", str(houston_data_dir() / "groovebox"))).expanduser()
        log_root = data_dir / "logs"
        run_root = data_dir / "run"
        state_root = data_dir / "state"
        env.setdefault("GROOVEBOX_DATA_DIR", str(data_dir))
        env.setdefault("GROOVEBOX_RUNTIME_DIR", str(run_root))
        env.setdefault("GROOVEBOX_BACKEND_LOG", str(log_root / "backend.log"))
        env.setdefault("GROOVEBOX_BACKEND_PID_FILE", str(run_root / "backend.json"))
        env.setdefault("GROOVEBOX_AUDIO_LOG_DIR", str(log_root / "audio"))
        env.setdefault("GROOVEBOX_AUDIO_STATUS_FILE", str(state_root / "audio-stack.json"))
        env.setdefault("GROOVEBOX_AUDIO_PID_FILE", str(run_root / "audio-stack.json"))
        env.setdefault("GROOVEBOX_UI_SERVER_LOG", str(log_root / "ui-http.log"))
        env.setdefault("GROOVEBOX_UI_PID_FILE", str(run_root / "ui.json"))
        env.setdefault("GROOVEBOX_CHROMIUM_PROFILE", str(data_dir / "chromium-profile"))
        env.setdefault("GROOVEBOX_CAPTURE_PORTS", "system:capture_2,system:capture_1")
        env.setdefault("GROOVEBOX_OUTPUT_PORTS", "system:playback_2,system:playback_1")
        env.setdefault("GROOVEBOX_ROUTE_TIMEOUT", "30")
        env.setdefault("GROOVEBOX_UI_KIOSK", "1")
        env.setdefault("GROOVEBOX_NO_LOADING_SCREEN", "1")
        log_dir = launchpad_log_dir().expanduser()
        log_dir.mkdir(parents=True, exist_ok=True)
        log_path = log_dir / "groovebox-launch.log"

    if delay_seconds > 0:
        command = [
            "/bin/sh",
            "-c",
            'sleep "$1"; shift; exec "$@"',
            "launchpad-delayed-app",
            f"{delay_seconds:.3f}",
            *command,
        ]

    if app.native_keyboard and env.get("WAYLAND_DISPLAY"):
        command = ["/bin/bash", str(ROOT_DIR / "recovery" / "with_keyboard.sh"), *command]
    cwd = app.cwd if app.cwd.exists() else ROOT_DIR
    try:
        process: subprocess.Popen[bytes]
        with ExitStack() as stack:
            if app.app_id in {"houston", "groovebox"}:
                log = stack.enter_context(open(log_path, "ab", buffering=0))
                log.write(f"\nLaunching {app.title} after {delay_seconds:.3f}s: {' '.join(command)}\n".encode("utf-8", errors="replace"))
                stdout_target = log
                stderr_target = log
            process = subprocess.Popen(
                command,
                cwd=str(cwd),
                env=env,
                start_new_session=True,
                stdout=stdout_target,
                stderr=stderr_target,
            )
    except Exception as exc:
        return False, f"Failed to launch {app.title}: {exc}"


    if on_exit is not None:
        def wait_for_exit() -> None:
            returncode: int | None = None
            try:
                returncode = process.wait()
            finally:
                try:
                    on_exit(returncode)
                except Exception:
                    pass

        threading.Thread(target=wait_for_exit, daemon=True, name=f"launchpad-{app.app_id}-exit").start()

    if min_uptime_seconds > 0:
        deadline = time.monotonic() + min_uptime_seconds
        while time.monotonic() < deadline:
            if process.poll() is not None:
                return False, f"{app.title} exited before startup completed."
            time.sleep(0.1)
        if process.poll() is not None:
            return False, f"{app.title} exited before startup completed."
        return True, f"{app.title} started successfully."

    if ready_probe is not None:
        timeout = max(0.0, float(startup_timeout_seconds))
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if process.poll() is not None:
                return False, f"{app.title} exited before startup completed."
            try:
                if ready_probe():
                    return True, f"{app.title} started successfully."
            except Exception:
                pass
            time.sleep(0.1)

        _terminate_process_group(process)
        return False, f"{app.title} did not start within {timeout:g} seconds. The launch attempt was stopped; try again."

    return True, f"Launching {app.title}..."


def open_kiosk_url(url: str) -> tuple[bool, str]:
    """Open a native application's link using Launchpad's profile and controls."""
    chromium_bin = resolve_chromium()
    if chromium_bin is None:
        return False, "Webkiosk is unavailable: Chromium is not installed."
    try:
        command = build_launchpad_kiosk_command(chromium_bin, url)
        env = {**os.environ, **browser_audio_env()}
        log_path = launchpad_log_dir().expanduser() / "chromium-links.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with log_path.open("ab", buffering=0) as log:
            process = subprocess.Popen(
                command, cwd=str(ROOT_DIR), env=env, start_new_session=True,
                stdout=log, stderr=log,
            )
    except Exception as exc:
        return False, f"Cannot open Webkiosk: {exc}"

    try:
        returncode = process.wait(timeout=0.25)
    except subprocess.TimeoutExpired:
        returncode = None
    if returncode not in (None, 0):
        return False, f"Webkiosk failed to start (exit {returncode})."
    # Chromium normally hands the request to the resident Launchpad browser
    # and exits. Reap that launcher without terminating the shared browser.
    if returncode is None:
        threading.Thread(target=process.wait, daemon=True).start()
    return True, "Opening Webkiosk."


def launch_website(website: WebsiteSpec) -> tuple[bool, str]:
    chromium_bin = resolve_chromium()
    if chromium_bin is None:
        return False, "Cannot launch website: missing executable (chromium, chromium-browser, or google-chrome)."

    firmware_result = apply_launchpad_firmware_audio_route()
    audio_result = start_browser_audio_monitor()
    env = os.environ.copy()
    audio_env = browser_audio_env()
    env.update(audio_env)
    command = build_kiosk_command(chromium_bin, website.url)
    log_dir = launchpad_log_dir().expanduser()
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / f"chromium-{website.website_id}.log"
    append_json_log("browser", "launch_website_chromium", website=website.website_id, command=command, audioEnv=audio_env, logPath=str(log_path))
    try:
        with open(log_path, "ab", buffering=0) as log:
            log.write(f"\nLaunching {website.title}: {' '.join(command)}\n".encode("utf-8", errors="replace"))
            process = subprocess.Popen(
                command,
                cwd=str(ROOT_DIR),
                env=env,
                start_new_session=True,
                stdout=log,
                stderr=log,
            )
    except Exception as exc:
        return False, f"Failed to launch {website.title}: {exc}"

    def watch_browser_exit() -> None:
        returncode = process.wait()
        append_json_log("browser", "website_chromium_exited", website=website.website_id, pid=process.pid, returncode=returncode, logPath=str(log_path))

    threading.Thread(target=watch_browser_exit, daemon=True).start()

    audio_message = " ".join(
        part for part in (firmware_result.message, audio_result.message) if part
    )
    suffix = f" {audio_message}" if audio_message else ""
    return True, f"Launching {website.title}...{suffix}"


def run_script_action(app: ApplicationSpec, action: str) -> tuple[bool, str]:
    if not app.script_path.exists():
        return False, f"Missing support script: {app.script_path}"

    try:
        completed = subprocess.run(
            [str(app.script_path), action],
            cwd=str(ROOT_DIR),
            check=False,
            capture_output=True,
            text=True,
            timeout=900,
        )
    except Exception as exc:
        return False, f"{app.title} {action} failed: {exc}"

    output = "\n".join(
        part.strip()
        for part in (completed.stdout, completed.stderr)
        if part and part.strip()
    ).strip()
    fallback = f"{app.title} {action} completed." if completed.returncode == 0 else f"{app.title} {action} failed."
    return completed.returncode == 0, output or fallback


def run_script_action_threaded(app: ApplicationSpec, action: str, callback: StatusCallback) -> None:
    def worker() -> None:
        ok, message = run_script_action(app, action)
        callback(message, not ok)

    threading.Thread(target=worker, daemon=True).start()
