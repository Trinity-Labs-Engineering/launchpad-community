"""The optional provenance envelope shared with Houston's asset importer."""
from __future__ import annotations

import json
import os
import tempfile
import fcntl
from contextlib import contextmanager
from pathlib import Path


PROVENANCE_SUFFIX = ".provenance.json"


def provenance_path(asset: Path) -> Path:
    return asset.with_name(asset.name + PROVENANCE_SUFFIX)


@contextmanager
def asset_manifest_lock(asset_dir: Path):
    """Share Houston's lock across the manifest and its filesystem changes."""
    descriptor = os.open(asset_dir / ".manifest.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(descriptor, fcntl.LOCK_UN)
        os.close(descriptor)


def write_json_atomic(path: Path, payload: dict) -> None:
    descriptor, temporary_name = tempfile.mkstemp(prefix=".provenance-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary_name, path)
    finally:
        try:
            os.unlink(temporary_name)
        except FileNotFoundError:
            pass
