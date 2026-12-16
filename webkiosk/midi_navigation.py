"""Launchpad's persisted subset of Houston's MIDI footswitch receive map."""

from __future__ import annotations

from dataclasses import dataclass
import json
import logging
from pathlib import Path
import re
import threading
from types import SimpleNamespace
from typing import Any

from webkiosk.data_paths import houston_data_dir, launchpad_state_dir


_map_lock = threading.Lock()
_label_pattern = re.compile(r"FS([1-5]) (Press|Release)")
_logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class MidiFootswitchMapping:
    program: int
    switch: int
    pressed: bool

    @property
    def label(self) -> str:
        return f"FS{self.switch} {'Press' if self.pressed else 'Release'}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "type": "PC",
            "program": self.program,
            "label": self.label,
            "action": "footswitch_press" if self.pressed else "footswitch_release",
            "targetIndex": self.switch - 1,
        }


DEFAULT_MAPPINGS = tuple(
    MidiFootswitchMapping(program=offset + switch - 1, switch=switch, pressed=pressed)
    for offset, pressed in ((6, True), (11, False))
    for switch in range(1, 6)
)


def midi_map_path() -> Path:
    return launchpad_state_dir() / "midi" / "map.md"


def parse_midi_map(text: str) -> tuple[MidiFootswitchMapping, ...]:
    """Accept only the Program Change footswitch actions Houston supports."""
    entries: dict[int, MidiFootswitchMapping] = {}
    for line in text.splitlines():
        address, separator, label = line.strip().partition(":")
        if not separator:
            continue
        match = _label_pattern.fullmatch(label.strip())
        if match is None:
            continue
        try:
            program = int(address.strip())
        except ValueError:
            continue
        if 0 <= program <= 127 and program not in entries:
            entries[program] = MidiFootswitchMapping(program, int(match[1]), match[2] == "Press")
    return tuple(entries.values())


def load_midi_map() -> tuple[MidiFootswitchMapping, ...]:
    """Seed a separate map once, preserving any custom Houston FS addresses.

    Existing Launchpad maps are never regenerated; deleting a row disables its
    action. Neither app writes the other app's mapping file.
    """
    path = midi_map_path()
    with _map_lock:
        try:
            return parse_midi_map(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            pass
        except (OSError, UnicodeError) as exc:
            _logger.warning("Unable to read Launchpad MIDI map %s: %s", path, exc)
            return DEFAULT_MAPPINGS

        try:
            entries = parse_midi_map((houston_data_dir() / "midi" / "map.md").read_text(encoding="utf-8"))
        except (OSError, UnicodeError):
            entries = DEFAULT_MAPPINGS
        text = "".join(f"{entry.program}: {entry.label}\n" for entry in entries)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("x", encoding="utf-8") as stream:
                stream.write(text)
        except FileExistsError:
            return parse_midi_map(path.read_text(encoding="utf-8"))
        except OSError as exc:
            # A read-only data partition must not disable physical navigation.
            _logger.warning("Unable to persist Launchpad MIDI map %s: %s", path, exc)
        return entries


def load_midi_input_settings() -> tuple[int, str]:
    """Share the device input channel/mode chosen in Houston's MIDI settings."""
    try:
        document = json.loads((houston_data_dir() / "objects" / "midi-in-state.json").read_text(encoding="utf-8"))
        payload = document.get("payload", document) if isinstance(document, dict) else {}
        if not isinstance(payload, dict):
            payload = {}
    except (OSError, ValueError):
        payload = {}
    channel = payload.get("channel", 1)
    if type(channel) is not int or not 1 <= channel <= 16:
        channel = 1
    mode = payload.get("mode", "thru")
    if mode not in ("off", "receive", "thru"):
        mode = "thru"
    return channel, mode


class MidiFootswitchRouter:
    def __init__(self) -> None:
        self.entries = load_midi_map()
        self.channel, self.mode = load_midi_input_settings()
        self.by_program = {entry.program: entry for entry in self.entries}

    def footswitch_event(self, event: Any) -> SimpleNamespace | None:
        if self.mode == "off":
            return None
        fields = getattr(event, "fields", {})
        fields = fields if isinstance(fields, dict) else {}
        data = getattr(event, "data", ())
        channel = getattr(event, "channel", None)
        if channel is None:
            channel = fields.get("ch")
        program = fields.get("program")
        if isinstance(data, (tuple, list, bytes, bytearray)) and len(data) == 2:
            status, program = data
            if type(status) is not int or not 0xC0 <= status <= 0xCF:
                return None
            channel = (status & 0x0F) + 1
        elif getattr(event, "kind", "") != "ProgramChange":
            return None
        if type(channel) is not int or channel != self.channel or type(program) is not int:
            return None
        entry = self.by_program.get(program)
        if entry is None:
            return None
        action = "PRESS" if entry.pressed else "RELEASE"
        return SimpleNamespace(
            switch=entry.switch,
            pressed=entry.pressed,
            action=action,
            line=f"MIDI PC {program} CH {channel}: FSW{entry.switch} {action}",
            timestamp=getattr(event, "timestamp", 0.0),
            source="midi",
        )


def midi_map_payload() -> dict[str, Any]:
    router = MidiFootswitchRouter()
    return {
        "path": str(midi_map_path()),
        "channel": router.channel,
        "mode": router.mode,
        "entries": [entry.to_dict() for entry in router.entries],
    }
