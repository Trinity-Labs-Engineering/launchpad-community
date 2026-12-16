"""Apply and persist the shared buffer size on the running managed JACK server."""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import tempfile


def _preference_path() -> Path:
    return Path(os.getenv("ARTEMIS_JACK_BUFFER_FILE", "/data/artemis/config/jack-buffer-size"))


def saved_frames() -> int | None:
    try:
        saved = _preference_path().read_text().strip()
        if saved in {"32", "64"}:
            return int(saved)
    except (OSError, UnicodeError):
        pass
    return None


def _jack(*args: str) -> str:
    try:
        result = subprocess.run(args, check=True, capture_output=True, text=True, timeout=3,
                                env={**os.environ, "JACK_NO_START_SERVER": "1"})
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError(f"JACK could not complete {args[0]}.") from exc
    return result.stdout.strip()


def jack_runtime_value(tool: str) -> int | None:
    try:
        return int(_jack(tool))
    except (RuntimeError, ValueError):
        return None


def _status(active: int | None, selected: int) -> dict[str, object]:
    return {"ok": True, "available": active is not None, "activeFrames": active,
            "selectedFrames": selected, "restartRequired": False}


def snapshot() -> dict[str, object]:
    managed = os.getenv("ARTEMIS_JACK_SERVICE_MANAGED") == "1"
    active = jack_runtime_value("jack_bufsize") if managed else None
    return _status(active, saved_frames() or 32)


def _persist(frames: int) -> None:
    path = _preference_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary: str | None = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, prefix=f".{path.name}.", delete=False) as output:
            temporary = output.name
            output.write(f"{frames}\n")
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            Path(temporary).unlink(missing_ok=True)


def _resize(frames: int) -> None:
    _jack("jack_bufsize", str(frames))
    if jack_runtime_value("jack_bufsize") != frames:
        raise RuntimeError(f"JACK did not confirm a {frames}-frame buffer.")


def save(frames: object) -> dict[str, object]:
    if type(frames) is not int or frames not in (32, 64):
        raise ValueError("JACK buffer size must be 32 or 64 frames.")
    previous = snapshot()["activeFrames"]
    if not isinstance(previous, int):
        raise RuntimeError("The managed JACK server is unavailable. Check the audio service and try again.")
    try:
        if previous != frames:
            _resize(frames)
        if saved_frames() != frames:
            _persist(frames)
    except (RuntimeError, OSError) as exc:
        if previous != frames and jack_runtime_value("jack_bufsize") != previous:
            try:
                _resize(previous)
            except RuntimeError as recovery:
                raise RuntimeError(f"{exc} Unable to restore the {previous}-frame buffer.") from recovery
        raise
    return _status(frames, frames)


