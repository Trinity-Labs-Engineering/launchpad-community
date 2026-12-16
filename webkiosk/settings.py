from __future__ import annotations

import json
import os
import pwd
import threading
from pathlib import Path
from typing import Any

try:
    from webkiosk.data_paths import launchpad_settings_file
except ModuleNotFoundError:
    from data_paths import launchpad_settings_file


def _clean_text(value: Any) -> str:
    return str(value or "").strip()


_settings_lock = threading.RLock()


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


def _setting_disabled(value: str | None) -> bool:
    return _clean_text(value).lower() in {"0", "false", "no", "off"}


def _settings_path() -> Path:
    configured = _clean_text(os.environ.get("LAUNCHPAD_SETTINGS_FILE"))
    if configured:
        return Path(configured).expanduser()

    config_home = _clean_text(os.environ.get("XDG_CONFIG_HOME"))
    if config_home:
        base_dir = Path(config_home).expanduser()
        return base_dir / "launchpad" / "settings.json"

    return launchpad_settings_file()


def _read_settings() -> dict[str, Any]:
    path = _settings_path()
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


def _write_settings(settings: dict[str, Any]) -> None:
    path = _settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(f"{path.name}.tmp")
    tmp_path.write_text(
        json.dumps(settings, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    tmp_path.replace(path)


def default_footswitch_uart_enabled() -> bool:
    return not _setting_disabled(os.environ.get("LAUNCHPAD_FOOTSWITCH_UART_ENABLED", "1"))


def load_footswitch_uart_enabled() -> bool:
    with _settings_lock:
        value = _read_settings().get("footswitch_uart_enabled")
    if isinstance(value, bool):
        return value
    return default_footswitch_uart_enabled()


def save_footswitch_uart_enabled(enabled: bool) -> None:
    with _settings_lock:
        settings = _read_settings()
        settings["footswitch_uart_enabled"] = bool(enabled)
        _write_settings(settings)


def _current_boot_id() -> str:
    try:
        return Path("/proc/sys/kernel/random/boot_id").read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def load_houston_launch_at_boot() -> bool:
    with _settings_lock:
        return _read_settings().get("houston_launch_at_boot", True) is True


def save_houston_launch_at_boot(enabled: bool) -> None:
    with _settings_lock:
        settings = _read_settings()
        settings["houston_launch_at_boot"] = enabled
        # Enabling the option takes effect on the next device boot, even if
        # Launchpad itself is restarted before then.
        boot_id = _current_boot_id()
        if boot_id:
            settings["houston_boot_launch_claimed_boot_id"] = boot_id
        _write_settings(settings)


def claim_houston_boot_launch() -> bool:
    """Claim one Houston autostart attempt per device boot."""
    boot_id = _current_boot_id()
    if not boot_id:
        return False
    with _settings_lock:
        settings = _read_settings()
        if settings.get("houston_launch_at_boot", True) is not True:
            return False
        if settings.get("houston_boot_launch_claimed_boot_id") == boot_id:
            return False
        settings["houston_boot_launch_claimed_boot_id"] = boot_id
        _write_settings(settings)
        return True


def default_webkiosk_audio_mode() -> str:
    configured = _clean_text(os.environ.get("LAUNCHPAD_WEBKIOSK_AUDIO_MODE", "mono")).lower()
    return configured if configured in {"mono", "stereo"} else "mono"


def load_webkiosk_audio_mode() -> str:
    with _settings_lock:
        value = _clean_text(_read_settings().get("webkiosk_audio_mode")).lower()
    return value if value in {"mono", "stereo"} else default_webkiosk_audio_mode()


def save_webkiosk_audio_mode(mode: str) -> None:
    normalized = _clean_text(mode).lower()
    if normalized not in {"mono", "stereo"}:
        raise ValueError("Webkiosk audio mode must be 'mono' or 'stereo'.")
    with _settings_lock:
        settings = _read_settings()
        settings["webkiosk_audio_mode"] = normalized
        _write_settings(settings)


def load_nam_mode() -> str:
    with _settings_lock:
        value = _read_settings().get("nam_mode")
    return value if value in ("legacy", "single", "lite") else "legacy"


def save_nam_mode(mode: str) -> None:
    if mode not in ("legacy", "single", "lite"):
        raise ValueError("Choose Legacy, Single or Lite.")
    with _settings_lock:
        settings = _read_settings()
        settings["nam_mode"] = mode
        _write_settings(settings)
