"""Restore the device display setting saved by Houston."""
import json
from pathlib import Path

from webkiosk.data_paths import houston_data_dir


def restore_display_brightness(backlight_root=Path("/sys/class/backlight")):
    try:
        payload = json.loads((houston_data_dir() / "state/device/screen-brightness.json").read_text())
        value = payload["brightness"]
        if isinstance(value, bool) or not isinstance(value, int) or not 10 <= value <= 100:
            return False
        nodes = sorted(backlight_root.glob("*/brightness"))
        if not nodes:
            return False
        maximum = int((nodes[0].parent / "max_brightness").read_text().strip())
        if maximum <= 0:
            return False
        nodes[0].write_text(f"{round(value * maximum / 100)}\n")
        return True
    except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError):
        return False
