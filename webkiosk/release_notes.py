from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any

from webkiosk.data_paths import launchpad_state_dir
from webkiosk.release_document import IMAGE_FILE


DEFAULT_RELEASE_NOTES_FILE = Path("/usr/share/artemis/release-notes.json")
ANNOUNCEMENT_STATE_FILE = "release-announcement.json"


def _release_notes_file() -> Path:
    configured = str(os.getenv("LAUNCHPAD_RELEASE_NOTES_FILE", "")).strip()
    return Path(configured).expanduser() if configured else DEFAULT_RELEASE_NOTES_FILE


def _announcement_state_file() -> Path:
    return launchpad_state_dir() / ANNOUNCEMENT_STATE_FILE


def _valid_text(value: Any, *, limit: int | None = None) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    return cleaned if cleaned and (limit is None or len(cleaned) <= limit) else None


def load_release_notes() -> dict[str, Any] | None:
    """Return the image-embedded announcement only when it is well formed."""
    try:
        payload = json.loads(_release_notes_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(payload, dict) or payload.get("schema") != 1:
        return None

    version = _valid_text(payload.get("version"), limit=160)
    title = _valid_text(payload.get("title"), limit=160)
    changes = payload.get("changes")
    if not version or not title or not isinstance(changes, list) or not changes:
        return None
    rendered_changes = [_valid_text(change) for change in changes]
    if any(change is None for change in rendered_changes):
        return None
    notes = {"version": version, "title": title, "changes": rendered_changes}
    if pages := _valid_pages(payload.get("pages"), rendered_changes):
        notes["pages"] = pages
    for key in ("build_id", "houstonVersion", "launchpadVersion"):
        if value := _valid_text(payload.get(key), limit=160):
            notes[key] = value
    return notes


def _valid_pages(value: Any, expected_changes: list[str]) -> list[dict[str, Any]] | None:
    if not isinstance(value, list) or not value:
        return None
    pages = []
    for raw in value:
        if not isinstance(raw, dict) or not isinstance(raw.get("changes"), list) or not raw["changes"]:
            return None
        changes = [_valid_text(change) for change in raw["changes"]]
        if any(change is None for change in changes):
            return None
        page: dict[str, Any] = {"changes": changes}
        if title := _valid_text(raw.get("title"), limit=160):
            page["title"] = title
        image = raw.get("image")
        if isinstance(image, dict):
            file, alt = image.get("file"), _valid_text(image.get("alt"))
            if isinstance(file, str) and IMAGE_FILE.fullmatch(file) and alt:
                page["image"] = {"file": file, "alt": alt}
                highlight = image.get("highlight")
                if (isinstance(highlight, list) and len(highlight) == 4
                        and all(type(number) in (int, float) and 0 <= number <= 100 for number in highlight)
                        and all(highlight[2:])):
                    page["image"]["highlight"] = highlight
        pages.append(page)
    return pages if [change for page in pages for change in page["changes"]] == expected_changes else None


def release_acknowledged(notes: dict[str, Any], boot_id: str) -> bool:
    try:
        payload = json.loads(_announcement_state_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    # Images made before build IDs were introduced used the RAUC version alone.
    key = "build_id" if notes.get("build_id") else "version"
    return isinstance(payload, dict) and payload.get("bootId") == boot_id and payload.get(key) == notes[key]


def acknowledge_release(notes: dict[str, Any], boot_id: str) -> None:
    """Persist a dismissal across A/B rootfs slots without exposing system paths."""
    identity = {key: notes[key] for key in ("version", "build_id") if notes.get(key)}
    identity["bootId"] = boot_id
    destination = _announcement_state_file()
    destination.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(prefix=".release-announcement.", dir=destination.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as temporary:
            json.dump(identity, temporary)
            temporary.write("\n")
            temporary.flush()
            os.fsync(temporary.fileno())
        os.chmod(temporary_name, 0o600)
        os.replace(temporary_name, destination)
    finally:
        try:
            os.unlink(temporary_name)
        except FileNotFoundError:
            pass
