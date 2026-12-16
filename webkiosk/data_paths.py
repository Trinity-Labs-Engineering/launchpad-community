from __future__ import annotations

import os
from pathlib import Path


DEFAULT_HOUSTON_ROOT = Path("/data/artemis/houston")
DEFAULT_USER_FILES_ROOT = Path("/data/artemis/user-files")


def _clean_text(value: object) -> str:
    return str(value or "").strip()


def _configured_path(*names: str) -> Path | None:
    for name in names:
        value = _clean_text(os.environ.get(name))
        if value:
            return Path(value).expanduser()
    return None


def houston_root() -> Path:
    configured = _configured_path(
        "LAUNCHPAD_HOUSTON_ROOT",
        "ARTEMIS_HOUSTON_ROOT",
        "HOUSTON_ROOT",
    )
    return configured or DEFAULT_HOUSTON_ROOT


def houston_data_dir() -> Path:
    configured = _configured_path("LAUNCHPAD_HOUSTON_DATA_DIR", "HOUSTON_DATA_DIR")
    return configured or houston_root() / "data"


def houston_recordings_dir() -> Path:
    configured = _configured_path("LAUNCHPAD_HOUSTON_RECORDINGS_DIR", "HOUSTON_RECORDINGS_DIR")
    return configured or user_files_root() / "Recordings"


def user_files_root() -> Path:
    configured = _configured_path("LAUNCHPAD_USER_FILES_ROOT", "ARTEMIS_USER_FILES_ROOT")
    return configured or DEFAULT_USER_FILES_ROOT


def user_downloads_dir() -> Path:
    configured = _configured_path("LAUNCHPAD_USER_DOWNLOADS_DIR")
    return configured or user_files_root() / "Downloads"


def houston_downloads_dir() -> Path:
    """The inbox used by Chromium and the download sorter.

    Downloads are application data, not USB-transfer data.  Keeping the inbox
    on the Houston data partition also means a completed download remains
    available while the optional user-files volume is exported over USB.
    """
    configured = _configured_path("LAUNCHPAD_HOUSTON_DOWNLOADS_DIR", "HOUSTON_DOWNLOADS_DIR")
    return configured or houston_data_dir() / "Downloads"


def user_recordings_dir() -> Path:
    configured = _configured_path("LAUNCHPAD_USER_RECORDINGS_DIR", "LAUNCHPAD_HOUSTON_RECORDINGS_DIR", "HOUSTON_RECORDINGS_DIR")
    return configured or user_files_root() / "Recordings"


def user_updates_dir() -> Path:
    configured = _configured_path("LAUNCHPAD_USER_UPDATES_DIR")
    return configured or user_files_root() / "Updates"


def user_imports_dir() -> Path:
    configured = _configured_path("LAUNCHPAD_USER_IMPORTS_DIR")
    return configured or user_files_root() / "Imports"


def launchpad_state_dir() -> Path:
    configured = _configured_path("LAUNCHPAD_STATE_DIR")
    return configured or houston_data_dir() / "launchpad"


def firmware_identity_files() -> tuple[Path, Path]:
    primary = launchpad_state_dir() / "firmware-flashed-sha256.json"
    return primary, primary.with_suffix(".json.backup")


def firmware_requirement_file() -> Path:
    return launchpad_state_dir() / "firmware-update-required.json"


def launchpad_log_dir() -> Path:
    configured = _configured_path("LAUNCHPAD_APP_LOG_DIR")
    return configured or houston_data_dir() / "logs" / "launchpad"


def chromium_profile_dir() -> Path:
    configured = _configured_path("LAUNCHPAD_CHROMIUM_PROFILE_DIR")
    return configured or launchpad_state_dir() / "chromium-profile"


def browser_download_root() -> Path:
    configured = _configured_path("LAUNCHPAD_BROWSER_DOWNLOAD_ROOT")
    return configured or user_files_root()


def launchpad_settings_file() -> Path:
    configured = _configured_path("LAUNCHPAD_SETTINGS_FILE")
    return configured or launchpad_state_dir() / "settings.json"


def favorite_websites_file() -> Path:
    configured = _configured_path("LAUNCHPAD_FAVORITE_WEBSITES_FILE")
    return configured or launchpad_state_dir() / "favorite-websites.json"


def pending_crash_report_file() -> Path:
    configured = _configured_path("LAUNCHPAD_CRASH_REPORT_FILE")
    return configured or launchpad_state_dir() / "pending-crash-report.json"


def artemis_state_dir() -> Path:
    configured = _configured_path("ARTEMIS_STATE_DIR")
    return configured or houston_data_dir() / "state"


def led_brightness_state_file() -> Path:
    configured = _configured_path(
        "LAUNCHPAD_LED_BRIGHTNESS_STATE_FILE",
        "HOUSTON_LED_BRIGHTNESS_STATE_FILE",
    )
    # This is Houston-owned device configuration, not generic Artemis runtime
    # state.  ARTEMIS_STATE_DIR is /data/artemis/state on production images,
    # while Houston persists beneath HOUSTON_DATA_DIR; using it here caused
    # Launchpad to silently read a different file and restore brightness 255.
    return configured or houston_data_dir() / "state" / "device" / "led-brightness.json"


def labwc_config_file() -> Path:
    configured = _configured_path("ARTEMIS_LABWC_CONFIG_FILE")
    return configured or houston_data_dir() / "config" / "labwc" / "rc.xml"


def ensure_houston_user_dirs() -> None:
    protected_paths = (
        houston_data_dir(),
        houston_data_dir() / "NAM",
        houston_data_dir() / "IR",
        houston_downloads_dir(),
        launchpad_state_dir(),
        launchpad_log_dir(),
        artemis_state_dir(),
        labwc_config_file().parent,
    )
    for path in protected_paths:
        try:
            path.mkdir(parents=True, exist_ok=True)
        except OSError:
            continue

    root = user_files_root()
    configured_root = _configured_path("LAUNCHPAD_USER_FILES_ROOT", "ARTEMIS_USER_FILES_ROOT")
    if configured_root is None and root == DEFAULT_USER_FILES_ROOT and not os.path.ismount(root):
        return
    for path in (
        root,
        user_downloads_dir(),
        user_recordings_dir(),
        user_updates_dir(),
        user_imports_dir() / "NAM",
        user_imports_dir() / "IR",
        user_imports_dir() / "Samples",
    ):
        try:
            path.mkdir(parents=True, exist_ok=True)
        except OSError:
            continue
