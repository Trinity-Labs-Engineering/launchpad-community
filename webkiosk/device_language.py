"""Persist the UI locale alongside device calibration."""
import re
import tempfile
from pathlib import Path
from os import fsync

from webkiosk.data_paths import houston_data_dir


def language_file():
    return houston_data_dir() / "state/device/language"


def read_language():
    try:
        return language_file().read_text().strip()
    except OSError:
        return "en"


def save_language(language):
    if not isinstance(language, str) or not re.fullmatch(r"[a-z]{2,3}(?:-[A-Za-z0-9]{2,8})?", language):
        raise ValueError("Invalid language code.")
    path = language_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(language + "\n")
            handle.flush()
            fsync(handle.fileno())
        temporary.chmod(0o644)
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


KEYBOARD_LAYOUTS = {"automatic", "qwerty", "azerty", "dvorak", "alphabetical"}

def keyboard_layout_file():
    return houston_data_dir() / "state/device/keyboard-layout"

def read_keyboard_layout():
    try:
        layout = keyboard_layout_file().read_text().strip()
        return layout if layout in KEYBOARD_LAYOUTS else "automatic"
    except OSError:
        return "automatic"

def save_keyboard_layout(layout):
    if not isinstance(layout, str) or layout not in KEYBOARD_LAYOUTS:
        raise ValueError("Invalid keyboard layout.")
    path = keyboard_layout_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(layout + "\n")
            handle.flush()
            fsync(handle.fileno())
        temporary.chmod(0o644)
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
