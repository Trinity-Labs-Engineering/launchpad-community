"""Device-wide LED calibration shared with Houston; previews never persist."""
from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path
from threading import RLock

from webkiosk.data_paths import houston_data_dir

LEGACY_PURPLE = "#826AED"
MAGENTA = "#FF00FF"
PALETTE = ["#E63946", "#F15025", "#00C46E", "#0EA5E9", MAGENTA]
NEUTRAL = {"red": 32, "green": 32, "blue": 32}
_LOCK = RLock()


def default_calibration() -> dict:
    bundled = Path(__file__).with_name("led-calibration-defaults.json")
    for path in (Path("/usr/share/artemis/led-calibration-defaults.json"), bundled):
        try:
            source = json.loads(path.read_text())
            return {"whiteBalance": validate(source["whiteBalance"]), "colors": validate_colors(source["colors"])}
        except (OSError, ValueError, KeyError, TypeError):
            if path == bundled:
                raise


def state_path() -> Path:
    configured = os.environ.get("HOUSTON_LED_CALIBRATION_STATE_FILE")
    return Path(configured).expanduser() if configured else houston_data_dir() / "state/device/led-calibration.json"


def validate(value: object) -> dict[str, int]:
    if not isinstance(value, dict) or any(
        type(value.get(channel)) is not int or not 0 <= value[channel] <= 255
        for channel in NEUTRAL
    ):
        raise ValueError("White balance requires red, green and blue integers from 0 to 255.")
    return {channel: value[channel] for channel in NEUTRAL}


def _read_state() -> dict:
    try:
        value = json.loads(state_path().read_text())
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def validate_palette(value: object) -> list[str]:
    if not isinstance(value, list) or len(value) != 5 or not all(
        isinstance(color, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", color) for color in value
    ):
        raise ValueError("Choose a six-digit hex colour for each of the five LEDs.")
    return [color.upper() for color in value]


def read_palette() -> list[str]:
    try:
        return validate_palette(_read_state().get("palette"))
    except ValueError:
        return list(PALETTE)


def read_led_palette() -> list[str]:
    return ["#FFFFFF"] * 5 if _read_state().get("paletteMode") == "greyscale" else read_palette()


def read_balance() -> dict[str, int]:
    try:
        return validate(_read_state().get("whiteBalance"))
    except ValueError:
        return default_calibration()["whiteBalance"]


def default_colors() -> dict[str, dict[str, int]]:
    return default_calibration()["colors"]


def validate_colors(value: object) -> dict[str, dict[str, int]]:
    # Read old saved calibrations and old open wizard requests without losing
    # the user's tuned LED mix when the screen's default swatch changes.
    if isinstance(value, dict) and LEGACY_PURPLE in value and MAGENTA not in value:
        value = {MAGENTA if key == LEGACY_PURPLE else key: rgb for key, rgb in value.items()}
    if not isinstance(value, dict) or set(value) != set(PALETTE):
        raise ValueError("Colour calibration requires all five palette colours.")
    return {color: validate(value[color]) for color in PALETTE}


def read_colors() -> dict[str, dict[str, int]]:
    try:
        return validate_colors(_read_state().get("colors"))
    except ValueError:
        return default_colors()


def calibrated_rgb(rgb: tuple[int, int, int], colors: dict) -> tuple[int, int, int]:
    # Match the requested colour, not the switch number: Houston can reorder
    # presets while retaining their tuned LED mix.
    color = "#" + "".join(f"{channel:02X}" for channel in rgb)
    correction = colors.get(MAGENTA if color == LEGACY_PURPLE else color)
    return tuple(correction[channel] for channel in NEUTRAL) if correction else rgb


def _profiles(state: dict) -> dict:
    profiles = {}
    saved = state.get("profiles")
    if isinstance(saved, dict):
        for name, profile in saved.items():
            try:
                profiles[name] = {
                    "paletteMode": profile.get("paletteMode", "direct"),
                    "palette": validate_palette(profile["palette"]),
                    "whiteBalance": validate(profile["whiteBalance"]),
                    "colors": validate_colors(profile["colors"]),
                }
            except (TypeError, KeyError, ValueError):
                continue
    return profiles


def snapshot() -> dict:
    with _LOCK:
        state = _read_state()
        profiles = _profiles(state)
        active = state.get("activeProfile")
        return {"ok": True, "paletteMode": state.get("paletteMode", "direct"), "palette": read_palette(), "colors": read_colors(), "whiteBalance": read_balance(),
                "profiles": profiles, "activeProfile": active if isinstance(active, str) and active in profiles else "",
                "defaults": {**default_calibration(), "palette": PALETTE}}


def apply(action: str, value: object = None, pattern: str = "palette", color_values: object = None,
          palette: object = None, profile_name: object = None, palette_mode: object = None) -> dict:
    from webkiosk.artemis_footswitch import set_launchpad_leds
    if not isinstance(action, str) or action not in {"preview", "save", "cancel", "save-palette"}:
        raise ValueError("Unknown LED calibration action.")
    if not isinstance(pattern, str) or pattern not in {"white", "palette"}:
        raise ValueError("Unknown calibration pattern.")
    with _LOCK:
        balance = read_balance() if action in ("cancel", "save-palette") else validate(value)
        corrections = read_colors() if action in ("cancel", "save-palette") or color_values is None else validate_colors(color_values)
        slots = read_palette() if action == "cancel" or palette is None else validate_palette(palette)
        if profile_name is not None and (not isinstance(profile_name, str) or len(profile_name.strip()) > 48):
            raise ValueError("Configuration names can contain up to 48 characters.")
        if palette_mode is None:
            palette_mode = _read_state().get("paletteMode", "direct")
        if palette_mode not in ("direct", "accessible", "greyscale"):
            raise ValueError("Unknown palette mode.")
        colors = ["#FFFFFF"] * 5 if palette_mode == "greyscale" else slots
        if action == "cancel":
            colors = None  # Restore the active configuration.
        elif action == "preview" and pattern == "white":
            colors = ["#FFFFFF"] * 5
        if action != "save-palette":
            set_launchpad_leds(colors=colors, white_balance=balance, color_calibration=corrections)
        if action in ("save", "save-palette"):
            path = state_path()
            temporary = None
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as handle:
                    temporary = Path(handle.name)
                    profiles = _profiles(_read_state())
                    name = (profile_name or "").strip()
                    current = {"paletteMode": palette_mode, "palette": slots, "whiteBalance": balance, "colors": corrections}
                    if name:
                        profiles[name] = current
                    json.dump({"schemaVersion": 4, **current, "activeProfile": name, "profiles": profiles}, handle)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(temporary, path)
            except OSError:
                if action != "save-palette":
                    set_launchpad_leds()
                raise
            finally:
                if temporary is not None:
                    temporary.unlink(missing_ok=True)
        return {"ok": True, "whiteBalance": balance, "palette": slots,
                "colors": corrections, "defaults": {**default_calibration(), "palette": PALETTE}}
