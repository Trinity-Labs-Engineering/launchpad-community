"""Copy player WAVs from locally owned USB storage into the shared pad library."""
from __future__ import annotations

import io
import os
from pathlib import Path
import shutil
import stat
import sys
import wave
from datetime import datetime, timezone

from webkiosk.data_paths import houston_data_dir, user_imports_dir

sys.path.append(str(Path(__file__).resolve().parents[2]))
from groovebox.backend.library import Library
from groovebox.data_paths import prepare_data_root

MAX_BYTES = 32 * 1024 * 1024
RESERVE = 512 * 1024 * 1024


def _read_wave(path: Path) -> bytes:
    if path.suffix.lower() != ".wav" or not stat.S_ISREG(path.lstat().st_mode):
        raise ValueError("Choose an uncompressed WAV file.")
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        before = os.fstat(stream.fileno())
        if not stat.S_ISREG(before.st_mode) or not 0 < before.st_size <= MAX_BYTES:
            raise ValueError("Use WAV files up to 32 MiB.")
        data = stream.read(before.st_size)
        if len(data) != before.st_size or os.fstat(stream.fileno()).st_mtime_ns != before.st_mtime_ns:
            raise ValueError("Copy the complete file again.")
    if int.from_bytes(data[4:8], "little") + 8 > len(data):
        raise ValueError("Incomplete WAV file.")
    with wave.open(io.BytesIO(data), "rb") as audio:
        frames = audio.getnframes()
        width = audio.getnchannels() * audio.getsampwidth()
        if (audio.getnchannels() not in (1, 2) or not 8000 <= audio.getframerate() <= 192000
                or not 0 < frames <= audio.getframerate() * 60 or audio.getcomptype() != "NONE"):
            raise ValueError("Use mono or stereo PCM WAV files up to 60 seconds.")
        # Read through the data chunk. A valid header alone can hide a short transfer.
        while frames:
            count = min(frames, 65536)
            if len(audio.readframes(count)) != count * width:
                raise ValueError("Incomplete WAV file.")
            frames -= count
    return data


def sample_library(*, copy: bool) -> dict:
    root = Path(os.environ.get("GROOVEBOX_DATA_DIR") or houston_data_dir() / "groovebox").expanduser()
    if root.is_symlink() or (root / "samples").is_symlink():
        raise ValueError("The Samples folder cannot be a link.")
    library = Library(prepare_data_root(root))
    results = []
    errors = []
    if copy:
        inbox = user_imports_dir() / "Samples"
        if inbox.parent.is_symlink() or inbox.is_symlink():
            raise ValueError("The sample inbox cannot be a link.")
        inbox.mkdir(parents=True, exist_ok=True)
        for path in sorted(inbox.iterdir()):
            if path.name.startswith("."):
                continue
            try:
                content = _read_wave(path)
                if shutil.disk_usage(root).free < RESERVE + len(content):
                    raise ValueError("Free some internal storage and retry.")
                target = library.store_sample(path.name, content, reuse_identical=True)
                results.append(target.name)
            except (OSError, EOFError, ValueError, wave.Error) as exc:
                errors.append(f"{path.name} — {exc or 'Invalid WAV file.'}")
    entries = [{"name": row["id"], "modifiedAt": datetime.fromtimestamp(row["modified"], timezone.utc).isoformat()}
               for row in library.list("sample")]
    message = f"{len(results)} ready in Samples." if results else "Copy WAV files to Imports/Samples first."
    if errors:
        message = f"{len(results)} ready, {len(errors)} skipped. {errors[0]}"
    return {"ok": True, "entries": entries, "message": message if copy else "", "errors": errors}
