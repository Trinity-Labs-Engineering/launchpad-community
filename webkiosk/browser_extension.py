"""Stage the kiosk extension with a new worker URL when its assets change."""

from __future__ import annotations

import hashlib
import json
import logging
import os
from pathlib import Path
import stat
import tempfile


def _preserve_conflict(path: Path, *, directory: bool) -> None:
    """Move unexpected entries aside without following links or clearing the profile."""
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        return
    expected = stat.S_ISDIR if directory else stat.S_ISREG
    if expected(mode):
        return
    backup = Path(tempfile.mkdtemp(prefix=".launchpad-extension-backup-", dir=path.parent)) / path.name
    path.rename(backup)
    logging.getLogger(__name__).warning("Preserved conflicting kiosk extension entry at %s", backup)


def _write_if_changed(path: Path, content: bytes) -> None:
    _preserve_conflict(path, directory=False)
    if path.is_file() and path.read_bytes() == content:
        return
    descriptor, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as output:
            output.write(content)
        os.replace(temporary_name, path)
    finally:
        Path(temporary_name).unlink(missing_ok=True)


def prepare_kiosk_extension(source_dir: Path, profile_dir: Path) -> Path:
    """Keep the extension ID stable while invalidating Chromium's worker cache.

    Updating an unpacked extension's manifest version alone can leave Chromium
    running its previously cached background.js, including after a restart.
    A content-addressed worker filename and manifest version give each revision
    a distinct registration and script URL. The directory stays fixed so storage
    is preserved; the browser profile, cookies and sign-ins are never cleared.
    """
    assets = {
        path.relative_to(source_dir).as_posix(): path.read_bytes()
        for path in sorted(source_dir.rglob("*"))
        if path.is_file() and not any(part.startswith(".") for part in path.relative_to(source_dir).parts)
    }
    digest = hashlib.sha256()
    for name, content in assets.items():
        digest.update(name.encode() + b"\0" + len(content).to_bytes(8, "big") + content)
    manifest = json.loads(assets["manifest.json"])
    revision = digest.hexdigest()
    # Chromium also keys its worker registration on the manifest version. A new
    # filename with the same version can leave the worker unable to start.
    # Four 16-bit components are a valid Chrome version; keep the release label
    # in version_name and do not depend on developers remembering a version bump.
    manifest["version_name"] = manifest.get("version_name", manifest["version"])
    manifest["version"] = ".".join(str(int(revision[index:index + 4], 16)) for index in range(0, 16, 4))
    worker = Path(manifest["background"]["service_worker"])
    worker_name = worker.with_name(f"{worker.stem}-{revision[:20]}{worker.suffix}").as_posix()
    assets[worker_name] = assets[worker.as_posix()]
    manifest["background"]["service_worker"] = worker_name
    runtime_dir = profile_dir / "LaunchpadExtension"
    # Check parents first so a stale link cannot redirect writes outside the extension.
    directories = {Path(".")}
    for name in assets:
        directories.update(Path(name).parents)
    for relative in sorted(directories):
        directory = runtime_dir / relative
        _preserve_conflict(directory, directory=True)
        directory.mkdir(parents=True, exist_ok=True)
    for name, content in assets.items():
        if name != "manifest.json":
            _write_if_changed(runtime_dir / name, content)
    # Publish the manifest last so it never references a missing worker.
    _write_if_changed(runtime_dir / "manifest.json", (json.dumps(manifest, indent=2) + "\n").encode())
    return runtime_dir
