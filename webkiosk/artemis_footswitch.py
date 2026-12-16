from __future__ import annotations

import importlib.util
import json
import os
import pwd
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Iterator, Sequence

from webkiosk.data_paths import led_brightness_state_file
from webkiosk.midi_navigation import MidiFootswitchRouter


REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ARTEMIS_UART_PORT = "/dev/ttyAMA0"
DEFAULT_ARTEMIS_UART_BAUDRATE = 460800
DEFAULT_ARTEMIS_UART_RETRIES = 2
DEFAULT_ARTEMIS_TIMEOUT_SECONDS = 0.25
DEFAULT_ARTEMIS_RESET_TIMEOUT_SECONDS = 20.0
DEFAULT_ARTEMIS_RESET_SETTLE_SECONDS = 0.75
FOOTSWITCH_EVENT_METHOD = "runtime.footswitchEvents.event"
_footswitch_lock = threading.RLock()
_firmware_rpc_lock = threading.RLock()
_footswitch_client: Any | None = None
_footswitch_client_config: tuple[str, str, int, float, int] | None = None
_footswitch_listener_registered = False
_midi_listener_registered = False
_midi_router: MidiFootswitchRouter | None = None
_footswitch_callbacks: dict[int, Callable[[dict[str, Any]], None]] = {}
_footswitch_next_callback_id = 0
_footswitch_event_sequence = 0


def _clean_text(value: Any) -> str:
    return str(value or "").strip()


def _default_artemis_home() -> Path:
    configured = _clean_text(os.environ.get("ARTEMIS_HOME"))
    if configured:
        return Path(configured).expanduser()

    home = Path.home()
    if home.name != "root":
        return home

    try:
        return Path(pwd.getpwnam("artemis").pw_dir).expanduser()
    except KeyError:
        return home


def _candidate_fw_roots() -> tuple[Path, ...]:
    artemis_home = _default_artemis_home()
    return (
        artemis_home / "artemis-fw",
        REPO_ROOT.parent / "artemis-fw",
    )


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, str(default)))
    except (TypeError, ValueError):
        return int(default)


def device_led_brightness(default: int = 179) -> int:
    """Read Houston's durable, device-wide LED brightness limit."""

    fallback = max(0, min(255, int(default)))
    try:
        payload = json.loads(led_brightness_state_file().read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            return fallback
        brightness = int(payload.get("brightness"))
    except (OSError, TypeError, ValueError, json.JSONDecodeError):
        return fallback
    return brightness if 0 <= brightness <= 255 else fallback


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, str(default)))
    except (TypeError, ValueError):
        return float(default)


def _env_bool(name: str, default: bool) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return _clean_text(value).lower() in {"1", "true", "yes", "on", "enabled"}


def artemis_fw_root(fw_root: str | Path | None = None) -> Path:
    explicit_root = _clean_text(fw_root)
    if explicit_root:
        return Path(explicit_root).expanduser().resolve()

    for env_name in ("LAUNCHPAD_ARTEMIS_FW_ROOT", "HOUSTON_ARTEMIS_FW_ROOT", "ARTEMIS_FW_ROOT"):
        configured_root = _clean_text(os.environ.get(env_name))
        if configured_root:
            return Path(configured_root).expanduser().resolve()

    candidates = _candidate_fw_roots()
    for candidate in candidates:
        if candidate.exists():
            return candidate.resolve()

    return candidates[0].resolve()


def artemis_acp_tool_path(fw_root: str | Path | None = None) -> Path:
    return artemis_fw_root(fw_root) / "stm32cube" / "artemis-fw" / "tools" / "artemis_acp.py"


@lru_cache(maxsize=4)
def _load_artemis_acp(tool_path_text: str) -> Any:
    tool_path = Path(tool_path_text)
    if not tool_path.exists():
        raise FileNotFoundError(f"Artemis ACP tool not found: {tool_path}")

    spec = importlib.util.spec_from_file_location("launchpad_artemis_acp", tool_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Unable to load Artemis ACP tool: {tool_path}")

    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def artemis_acp(fw_root: str | Path | None = None) -> Any:
    return _load_artemis_acp(str(artemis_acp_tool_path(fw_root)))


def firmware_serial_port(port: str | None = None) -> str:
    explicit_port = _clean_text(port)
    if explicit_port:
        return explicit_port

    for env_name in (
        "LAUNCHPAD_SERIAL_PORT",
        "LAUNCHPAD_ARTEMIS_UART",
        "HOUSTON_SERIAL_PORT",
        "HOUSTON_ARTEMIS_UART",
    ):
        configured_port = _clean_text(os.environ.get(env_name))
        if configured_port:
            return configured_port

    return DEFAULT_ARTEMIS_UART_PORT


def firmware_baudrate(baudrate: int | None = None) -> int:
    if baudrate is not None:
        return int(baudrate)

    for env_name in (
        "LAUNCHPAD_SERIAL_BAUDRATE",
        "LAUNCHPAD_ARTEMIS_BAUDRATE",
        "HOUSTON_SERIAL_BAUDRATE",
        "HOUSTON_ARTEMIS_BAUDRATE",
    ):
        configured_baudrate = _clean_text(os.environ.get(env_name))
        if configured_baudrate:
            return _env_int(env_name, DEFAULT_ARTEMIS_UART_BAUDRATE)

    return DEFAULT_ARTEMIS_UART_BAUDRATE


def firmware_timeout(timeout: float | None = None) -> float:
    if timeout is not None:
        return float(timeout)

    for env_name in ("LAUNCHPAD_ARTEMIS_UART_TIMEOUT_SECONDS", "HOUSTON_ARTEMIS_UART_TIMEOUT_SECONDS"):
        configured_timeout = _clean_text(os.environ.get(env_name))
        if configured_timeout:
            return _env_float(env_name, DEFAULT_ARTEMIS_TIMEOUT_SECONDS)

    return DEFAULT_ARTEMIS_TIMEOUT_SECONDS


def firmware_retries(retries: int | None = None) -> int:
    if retries is not None:
        return int(retries)

    for env_name in (
        "LAUNCHPAD_FIRMWARE_RETRIES",
        "LAUNCHPAD_ARTEMIS_UART_RETRIES",
        "HOUSTON_FIRMWARE_RETRIES",
        "HOUSTON_ARTEMIS_UART_RETRIES",
    ):
        configured_retries = _clean_text(os.environ.get(env_name))
        if configured_retries:
            return _env_int(env_name, DEFAULT_ARTEMIS_UART_RETRIES)

    return DEFAULT_ARTEMIS_UART_RETRIES


def _client_config(
    *,
    fw_root: str | Path | None = None,
    port: str | None = None,
    baudrate: int | None = None,
    timeout: float | None = None,
    retries: int | None = None,
) -> tuple[str, str, int, float, int]:
    return (
        str(artemis_fw_root(fw_root)),
        firmware_serial_port(port),
        firmware_baudrate(baudrate),
        firmware_timeout(timeout),
        firmware_retries(retries),
    )


def _open_client_for_config(config: tuple[str, str, int, float, int]) -> Any:
    fw_root_text, port, baudrate, timeout, retries = config
    acp = artemis_acp(fw_root_text)
    return acp.AcpClient(
        port,
        baud=baudrate,
        timeout=timeout,
        retries=retries,
    )


def _close_client(client: Any) -> None:
    close = getattr(client, "close", None)
    if callable(close):
        close()
        return

    exit_context = getattr(client, "__exit__", None)
    if callable(exit_context):
        exit_context(None, None, None)


def _client_is_broken(client: Any) -> bool:
    try:
        if bool(getattr(client, "closed", False)):
            return True
        serial = getattr(client, "ser", None)
        if serial is not None and getattr(serial, "is_open", True) is False:
            return True
        reader_error = getattr(client, "_reader_error", None)
        if reader_error is not None:
            reader_active = getattr(client, "_reader_active", None)
            if not callable(reader_active) or not bool(reader_active()):
                return True
    except Exception:
        return True
    return False


def _is_fatal_client_error(exc: BaseException, client: Any) -> bool:
    if _client_is_broken(client):
        return True

    current: BaseException | None = exc
    seen: set[int] = set()
    fatal_names = {"SerialException", "SerialTimeoutException", "PortNotOpenError"}
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, OSError) or type(current).__name__ in fatal_names:
            return True
        current = current.__cause__ or current.__context__
    return False


def _invalidate_event_client(client: Any) -> None:
    """Close one UART owner while retaining logical event subscriptions."""

    global _footswitch_client, _footswitch_client_config, _footswitch_listener_registered
    global _midi_listener_registered, _midi_router

    with _footswitch_lock:
        if _footswitch_client is not client:
            return
        _footswitch_client = None
        _footswitch_client_config = None
        _footswitch_listener_registered = False
        _midi_listener_registered = False
        _midi_router = None

    try:
        _close_client(client)
    except Exception:
        pass


def _ensure_event_client(config: tuple[str, str, int, float, int]) -> Any:
    global _footswitch_client, _footswitch_client_config, _footswitch_listener_registered

    if (
        _footswitch_client is not None
        and _footswitch_client_config is not None
        and _footswitch_client_config[:3] == config[:3]
        and not _client_is_broken(_footswitch_client)
    ):
        return _footswitch_client

    if _footswitch_client is not None:
        _invalidate_event_client(_footswitch_client)

    _footswitch_client = _open_client_for_config(config)
    _footswitch_client_config = config
    _footswitch_listener_registered = False

    try:
        if _footswitch_callbacks:
            _register_footswitch_listener(_footswitch_client)
    except Exception:
        _invalidate_event_client(_footswitch_client)
        raise

    return _footswitch_client


@contextmanager
def firmware_flash_exclusive() -> Iterator[None]:
    """Release the cached owner and prevent all UART users until flashing ends."""
    global _footswitch_client, _footswitch_client_config, _footswitch_listener_registered
    global _midi_listener_registered, _midi_router

    with _firmware_rpc_lock:
        with _footswitch_lock:
            client = _footswitch_client
        if client is not None:
            # Keep the reference if close fails so a retry can release it.
            _close_client(client)
            serial = getattr(client, "ser", None)
            if serial is not None and getattr(serial, "is_open", False):
                raise RuntimeError("Unable to release the firmware UART for flashing.")
            with _footswitch_lock:
                _footswitch_client = None
                _footswitch_client_config = None
                _footswitch_listener_registered = False
                _midi_listener_registered = False
                _midi_router = None
        yield


@contextmanager
def firmware_client(
    *,
    port: str | None = None,
    baudrate: int | None = None,
    timeout: float | None = None,
    retries: int | None = None,
    fw_root: str | Path | None = None,
) -> Iterator[Any]:
    """Borrow Launchpad's single UART owner for one firmware request."""

    config = _client_config(
        fw_root=fw_root,
        port=port,
        baudrate=baudrate,
        timeout=timeout,
        retries=retries,
    )
    client: Any = None
    previous: tuple[Any, Any, Any, Any] | None = None
    with _firmware_rpc_lock:
        try:
            with _footswitch_lock:
                client = _ensure_event_client(config)
            serial = getattr(client, "ser", None)
            previous = (
                getattr(client, "timeout", None),
                getattr(client, "retries", None),
                getattr(serial, "timeout", None),
                getattr(serial, "write_timeout", None),
            )
            client.timeout = float(config[3])
            client.retries = int(config[4])
            if serial is not None:
                if hasattr(serial, "timeout"):
                    serial.timeout = float(config[3])
                if hasattr(serial, "write_timeout"):
                    serial.write_timeout = float(config[3])
            yield client
        except BaseException as exc:
            if client is not None and _is_fatal_client_error(exc, client):
                _invalidate_event_client(client)
            raise
        finally:
            if client is not None and previous is not None and not _client_is_broken(client):
                previous_timeout, previous_retries, serial_timeout, write_timeout = previous
                try:
                    client.timeout = previous_timeout
                    client.retries = previous_retries
                    serial = getattr(client, "ser", None)
                    if serial is not None:
                        if hasattr(serial, "timeout"):
                            serial.timeout = serial_timeout
                        if hasattr(serial, "write_timeout"):
                            serial.write_timeout = write_timeout
                except Exception:
                    _invalidate_event_client(client)


def ping_firmware(
    *,
    port: str | None = None,
    baudrate: int | None = None,
    timeout: float | None = None,
    retries: int | None = None,
    fw_root: str | Path | None = None,
) -> dict[str, Any]:
    """Require an ACP PING response from the cached Launchpad UART owner."""

    with firmware_client(
        fw_root=fw_root,
        port=port,
        baudrate=baudrate,
        timeout=timeout,
        retries=retries,
    ) as client:
        client.ping()
    return {
        "port": firmware_serial_port(port),
        "baudrate": firmware_baudrate(baudrate),
    }


def _hex_to_rgb(value: str) -> tuple[int, int, int]:
    text = _clean_text(value).removeprefix("#")
    if len(text) == 3:
        text = "".join(character * 2 for character in text)
    if len(text) != 6:
        raise ValueError(f"LED colour must be #RGB or #RRGGBB: {value!r}")
    try:
        encoded = int(text, 16)
    except ValueError as exc:
        raise ValueError(f"LED colour must be hexadecimal: {value!r}") from exc
    return ((encoded >> 16) & 0xFF, (encoded >> 8) & 0xFF, encoded & 0xFF)


def set_launchpad_leds(
    *,
    enabled: bool = True,
    white_balance: dict[str, int] | None = None,
    color_calibration: dict | None = None,
    colors: Sequence[str] | None = None,
    brightness: int | None = None,
    port: str | None = None,
    baudrate: int | None = None,
    timeout: float | None = None,
    retries: int | None = None,
    fw_root: str | Path | None = None,
) -> dict[str, Any]:
    """Apply Launchpad's five semantic full-RGB footswitch colours."""

    from webkiosk.led_calibration import read_led_palette, read_balance, read_colors, validate, validate_colors, calibrated_rgb
    balance = read_balance() if white_balance is None else validate(white_balance)
    corrections = read_colors() if color_calibration is None else validate_colors(color_calibration)

    requested_colors = tuple(read_led_palette() if colors is None else colors)
    if len(requested_colors) != 5:
        raise ValueError("Launchpad requires exactly five LED colours.")
    rgb_colors = tuple(calibrated_rgb(_hex_to_rgb(color), corrections) if enabled else (0, 0, 0) for color in requested_colors)
    requested_brightness = brightness if brightness is not None else device_led_brightness()
    resolved_brightness = max(0, min(255, requested_brightness))

    applied: list[dict[str, Any]] = []
    with firmware_client(
        fw_root=fw_root,
        port=port,
        baudrate=baudrate,
        timeout=timeout,
        retries=retries,
    ) as client:
        client.led_white_balance(balance["red"], balance["green"], balance["blue"])
        brightness_op = int(client.led_brightness(resolved_brightness))
        for led, rgb in enumerate(rgb_colors, start=1):
            operation = int(client.led_set(led, rgb))
            applied.append({"led": led, "rgb": list(rgb), "operation": operation})

    return {
        "enabled": bool(enabled),
        "brightness": resolved_brightness,
        "brightnessOperation": brightness_op,
        "leds": applied,
        "port": firmware_serial_port(port),
        "baudrate": firmware_baudrate(baudrate),
    }


def _reset_firmware_hardware(fw_root: str | Path | None = None) -> dict[str, Any]:
    """Put BOOT0 low and pulse NRST using the firmware project's reset tool."""

    if not _env_bool("LAUNCHPAD_FIRMWARE_HARDWARE_RESET", True):
        return {"performed": False, "reason": "disabled"}

    root = artemis_fw_root(fw_root)
    reset_script = root / "tools" / "reset.sh"
    if not reset_script.is_file():
        raise FileNotFoundError(f"Artemis firmware reset tool not found: {reset_script}")

    command = [os.environ.get("LAUNCHPAD_FIRMWARE_RESET_SHELL", "bash"), "./tools/reset.sh"]
    timeout = max(
        1.0,
        _env_float("LAUNCHPAD_FIRMWARE_RESET_TIMEOUT_SECONDS", DEFAULT_ARTEMIS_RESET_TIMEOUT_SECONDS),
    )
    completed = subprocess.run(
        command,
        cwd=root,
        check=False,
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    output = "\n".join(part.strip() for part in (completed.stdout, completed.stderr) if part.strip())
    if completed.returncode != 0:
        suffix = f": {output}" if output else ""
        raise RuntimeError(f"Artemis firmware reset exited with code {completed.returncode}{suffix}")
    return {
        "performed": True,
        "command": command,
        "output": output,
    }


def restart_firmware_connection(
    *,
    port: str | None = None,
    baudrate: int | None = None,
    timeout: float | None = None,
    retries: int | None = None,
    fw_root: str | Path | None = None,
    verify_existing: bool = True,
) -> dict[str, Any]:
    """Recover firmware as Houston does: reset hardware, settle, reopen, PING."""

    with _firmware_rpc_lock:
        # A different request may have recovered the shared owner while this
        # caller waited for the UART lock. Avoid a second physical reset.
        if verify_existing:
            try:
                healthy = ping_firmware(
                    fw_root=fw_root,
                    port=port,
                    baudrate=baudrate,
                    timeout=timeout,
                    retries=retries,
                )
                return {**healthy, "hardwareReset": False, "alreadyHealthy": True}
            except Exception:
                pass

        with _footswitch_lock:
            old_client = _footswitch_client
        if old_client is not None:
            _invalidate_event_client(old_client)

        reset = _reset_firmware_hardware(fw_root)
        settle_seconds = max(
            0.0,
            _env_float("LAUNCHPAD_FIRMWARE_RESET_SETTLE_SECONDS", DEFAULT_ARTEMIS_RESET_SETTLE_SECONDS),
        )
        if bool(reset.get("performed")) and settle_seconds:
            time.sleep(settle_seconds)
        try:
            ping = ping_firmware(
                fw_root=fw_root,
                port=port,
                baudrate=baudrate,
                timeout=timeout,
                retries=retries,
            )
            return {
                **ping,
                "hardwareReset": bool(reset.get("performed")),
                "alreadyHealthy": False,
                "settleSeconds": settle_seconds if reset.get("performed") else 0.0,
                "resetOutput": _clean_text(reset.get("output")),
            }
        except Exception:
            with _footswitch_lock:
                failed_client = _footswitch_client
            if failed_client is not None:
                _invalidate_event_client(failed_client)
            raise


def _register_footswitch_listener(client: Any) -> None:
    global _footswitch_listener_registered
    if _footswitch_listener_registered:
        return

    start_footswitch_listener = getattr(client, "start_footswitch_listener", None)
    if callable(start_footswitch_listener):
        start_footswitch_listener(_publish_footswitch_event)
    else:
        start_event_listener = getattr(client, "start_event_listener", None)
        if not callable(start_event_listener):
            raise RuntimeError("ACP client does not support footswitch event listening.")
        start_event_listener(_publish_footswitch_event)

    _footswitch_listener_registered = True
    _register_midi_listener(client)


def _register_midi_listener(client: Any) -> None:
    """Route MIDI through the same UART owner, subscription and handoff as FS."""
    global _midi_listener_registered, _midi_router
    if _midi_listener_registered:
        return
    start_midi_listener = getattr(client, "start_midi_listener", None)
    start_event_listener = getattr(client, "start_event_listener", None)
    # Retain physical switch support on older ACP tools without MIDI events.
    if not callable(start_midi_listener) and not callable(start_event_listener):
        return
    _midi_router = MidiFootswitchRouter()
    if callable(start_midi_listener):
        start_midi_listener(_publish_midi_event)
    else:
        start_event_listener(midi_callback=_publish_midi_event)
    set_receive_mode = getattr(client, "set_midi_receive_mode", None)
    if callable(set_receive_mode):
        set_receive_mode(_midi_router.mode)
    _midi_listener_registered = True


def _publish_midi_event(event: Any) -> None:
    router = _midi_router
    if router is None:
        return
    footswitch_event = router.footswitch_event(event)
    if footswitch_event is not None:
        _publish_footswitch_event(footswitch_event)


def _footswitch_event_payload(event: Any) -> dict[str, Any]:
    global _footswitch_event_sequence
    with _footswitch_lock:
        _footswitch_event_sequence += 1
        sequence = _footswitch_event_sequence

    switch_id = int(getattr(event, "switch", 0))
    pressed = bool(getattr(event, "pressed", False))
    action = str(getattr(event, "action", "PRESS" if pressed else "RELEASE"))
    line = str(getattr(event, "line", f"FSW{switch_id} {action}"))
    timestamp = float(getattr(event, "timestamp", 0.0) or 0.0)
    key = "12345"[switch_id - 1] if 1 <= switch_id <= 5 else ""
    return {
        "method": FOOTSWITCH_EVENT_METHOD,
        "sequence": sequence,
        "switchId": switch_id,
        "switch": switch_id,
        "name": f"FSW{switch_id}" if switch_id else "",
        "action": action,
        "pressed": pressed,
        "edge": action,
        "line": line,
        "key": key,
        "timestamp": timestamp,
        "source": str(getattr(event, "source", "firmware")),
    }


def _publish_footswitch_event(event: Any) -> None:
    payload = _footswitch_event_payload(event)
    with _footswitch_lock:
        callbacks = tuple(_footswitch_callbacks.values())

    for callback in callbacks:
        try:
            callback(dict(payload))
        except Exception:
            pass


def subscribe_footswitch_events(
    callback: Callable[[dict[str, Any]], None],
    *,
    port: str | None = None,
    baudrate: int | None = None,
    timeout: float | None = None,
    retries: int | None = None,
    fw_root: str | Path | None = None,
    include_uart: bool = True,
) -> Callable[[], None]:
    global _footswitch_client, _footswitch_client_config, _footswitch_next_callback_id
    global _footswitch_listener_registered

    config = _client_config(
        fw_root=fw_root,
        port=port,
        baudrate=baudrate,
        timeout=timeout,
        retries=retries,
    )

    with _firmware_rpc_lock, _footswitch_lock:
        _footswitch_next_callback_id += 1
        callback_id = _footswitch_next_callback_id
        _footswitch_callbacks[callback_id] = callback
        client: Any = None

        try:
            if include_uart:
                client = _ensure_event_client(config)
                _register_footswitch_listener(client)
        except Exception:
            _footswitch_callbacks.pop(callback_id, None)
            if client is not None:
                _invalidate_event_client(client)
            raise

    def unsubscribe() -> None:
        with _footswitch_lock:
            _footswitch_callbacks.pop(callback_id, None)

    return unsubscribe


def stop_footswitch_listener() -> None:
    global _footswitch_client, _footswitch_client_config, _footswitch_listener_registered
    global _midi_listener_registered, _midi_router

    with _firmware_rpc_lock:
        with _footswitch_lock:
            client = _footswitch_client
        if client is not None:
            _close_client(client)
            serial = getattr(client, "ser", None)
            if serial is not None and getattr(serial, "is_open", False):
                raise RuntimeError("Unable to release the firmware UART.")
        with _footswitch_lock:
            _footswitch_client = None
            _footswitch_client_config = None
            _footswitch_listener_registered = False
            _midi_listener_registered = False
            _midi_router = None
            _footswitch_callbacks.clear()
