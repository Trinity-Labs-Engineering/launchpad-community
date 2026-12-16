from __future__ import annotations

import os
import re
import shutil
import stat
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

from webkiosk.data_paths import chromium_profile_dir, ensure_houston_user_dirs, firmware_identity_files, firmware_requirement_file, houston_data_dir, houston_root, user_files_root
from webkiosk.file_manager import FileManagerError, populate_added_dates
from webkiosk.archive_import import compatibility, merge_libraries, stable_setlists, write_json


ARCHIVE_PREFIX = "artemis-houston-"
ARCHIVE_ROOT = "houston"
MAX_ARCHIVE_MEMBERS = 100_000
MAX_ARCHIVE_LABEL_LENGTH = 120
ARCHIVE_DATA = PurePosixPath(ARCHIVE_ROOT, "data")
INVALID_ARCHIVE_LABEL_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
DOS_RESERVED_NAMES = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{index}" for index in range(1, 10)),
    *(f"LPT{index}" for index in range(1, 10)),
}


class UserArchiveError(FileManagerError):
    pass


def _iso_timestamp(value: float) -> str:
    return datetime.fromtimestamp(value, tz=timezone.utc).isoformat().replace("+00:00", "Z")


def _archive_label(value: object) -> str:
    label = str(value or "").strip()
    if not label:
        raise UserArchiveError("Enter a name for this backup.")
    if label in {".", ".."} or label.startswith("."):
        raise UserArchiveError("Backup names cannot be hidden or relative.")
    if label.endswith((" ", ".")) or INVALID_ARCHIVE_LABEL_CHARS.search(label):
        raise UserArchiveError("That backup name contains characters not supported by the transfer drive.")
    if label.split(".", 1)[0].upper() in DOS_RESERVED_NAMES:
        raise UserArchiveError("That backup name is reserved by desktop operating systems.")
    try:
        encoded_label = label.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise UserArchiveError("That backup name contains invalid Unicode characters.") from exc
    if len(label) > MAX_ARCHIVE_LABEL_LENGTH or len(encoded_label) > MAX_ARCHIVE_LABEL_LENGTH:
        raise UserArchiveError(f"That backup name is too long (maximum {MAX_ARCHIVE_LABEL_LENGTH} characters).")
    return label


def _archive_name(label: object) -> str:
    label = _archive_label(label)
    timestamp = datetime.now().astimezone().strftime("%y%m%d-%H%M")
    return f"{ARCHIVE_PREFIX}{label}-{timestamp}.zip"


def _archive_path(name: object) -> Path:
    candidate = str(name or "").strip()
    if not candidate or Path(candidate).name != candidate or not candidate.lower().endswith(".zip"):
        raise UserArchiveError("Choose an Artemis Houston backup from the transfer drive.")
    path = user_files_root().resolve() / candidate
    if path.is_symlink() or not path.is_file():
        raise UserArchiveError("The selected backup is no longer available on the transfer drive.")
    return path


def _excluded_archive_paths() -> set[PurePosixPath]:
    device_files = (*firmware_identity_files(), firmware_requirement_file())
    paths = {
        ARCHIVE_DATA / "groovebox/run",
        ARCHIVE_DATA / "launchpad/chromium-profile",
    }
    # Older backups can use the default layout even on a device with custom paths.
    paths.update(ARCHIVE_DATA / "launchpad" / path.name for path in device_files)
    data = houston_data_dir().absolute()
    if (data / "logs").is_mount():
        paths.add(ARCHIVE_DATA / "logs")
    for path in (chromium_profile_dir(), *device_files):
        path = path.absolute()
        if path.is_relative_to(data):
            paths.add(ARCHIVE_DATA / path.relative_to(data))
    return paths


def list_archives() -> list[dict[str, Any]]:
    root = user_files_root()
    if not root.is_dir():
        raise UserArchiveError("User files are not mounted locally. Disable USB data transfer first.")
    archives: dict[Path, dict[str, Any]] = {}
    for path in root.glob("*.zip"):
        if path.is_symlink() or not path.is_file():
            continue
        try:
            info = path.stat()
        except OSError:
            continue
        archives[path] = {"name": path.name, "size": info.st_size, "modifiedAt": _iso_timestamp(info.st_mtime)}
    populate_added_dates(archives)
    return sorted(archives.values(), key=lambda archive: (archive["modifiedAt"], archive["name"]), reverse=True)


def add_tree(archive, source, prefix, excluded):
    for parent, directories, files in os.walk(source):
        base = Path(parent)
        member = prefix / base.relative_to(source)
        archive.writestr(f"{member}/", b"")
        directories[:] = sorted(name for name in directories
                                if member / name not in excluded and not (base / name).is_symlink())
        for name in sorted(files):
            path = base / name
            if member / name not in excluded and not path.is_symlink() and path.is_file():
                archive.write(path, str(member / name))


def write_snapshot(archive, *, portable=False):
    source = houston_data_dir()
    if not source.is_dir():
        raise UserArchiveError("Artemis user data is unavailable.")
    excluded = _excluded_archive_paths()
    if portable:
        excluded.update(ARCHIVE_DATA / name for name in ("run", "logs", "houston-chromium-profile", "launchpad/browser-audio"))
    archive.writestr(f"{ARCHIVE_ROOT}/", b"")
    add_tree(archive, source, ARCHIVE_DATA, excluded)


def create_archive(label: object) -> dict[str, Any]:
    source = houston_data_dir()
    transfer_root = user_files_root()
    if not source.is_dir():
        raise UserArchiveError("Artemis user data is unavailable.")
    if not transfer_root.is_dir():
        raise UserArchiveError("User files are not mounted locally. Disable USB data transfer first.")

    destination = transfer_root / _archive_name(label)
    suffix = 1
    while destination.exists():
        destination = transfer_root / f"{destination.stem}-{suffix}.zip"
        suffix += 1
    temporary = transfer_root / f".{destination.name}.partial"
    try:
        with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
            write_snapshot(archive)
        os.replace(temporary, destination)
    except (OSError, zipfile.BadZipFile) as exc:
        temporary.unlink(missing_ok=True)
        raise UserArchiveError(f"Unable to create the archive: {exc}") from exc
    info = destination.stat()
    return {"name": destination.name, "size": info.st_size, "modifiedAt": _iso_timestamp(info.st_mtime)}


def rename_archive(name: object, label: object) -> dict[str, Any]:
    source = _archive_path(name)
    destination = user_files_root().resolve() / f"{ARCHIVE_PREFIX}{_archive_label(label)}.zip"
    if destination == source:
        info = source.stat()
        return {"name": source.name, "size": info.st_size, "modifiedAt": _iso_timestamp(info.st_mtime)}
    if destination.exists():
        raise UserArchiveError("An archive with that name already exists.")
    try:
        source.rename(destination)
    except OSError as exc:
        raise UserArchiveError(f"Unable to rename the archive: {exc}") from exc
    info = destination.stat()
    return {"name": destination.name, "size": info.st_size, "modifiedAt": _iso_timestamp(info.st_mtime)}


def delete_archives(names: object) -> int:
    if not isinstance(names, list) or not names:
        raise UserArchiveError("Choose at least one archive to delete.")
    if len(names) > 500:
        raise UserArchiveError("Too many archives were selected.")
    paths = [_archive_path(name) for name in names]
    try:
        for path in paths:
            path.unlink()
    except OSError as exc:
        raise UserArchiveError(f"Unable to delete the archive: {exc}") from exc
    return len(paths)


def _safe_members(archive: zipfile.ZipFile, staging: Path) -> list[zipfile.ZipInfo]:
    members = archive.infolist()
    if not members or len(members) > MAX_ARCHIVE_MEMBERS:
        raise UserArchiveError("This archive is empty or contains too many files.")
    safe_members: list[zipfile.ZipInfo] = []
    seen = set()
    total = 0
    excluded = _excluded_archive_paths()
    available = shutil.disk_usage(staging).free - 64 * 1024 * 1024
    for member in members:
        path = PurePosixPath(member.filename)
        if "\\" in member.filename or any(part in {"", ".", ".."} for part in member.filename.rstrip("/").split("/")):
            raise UserArchiveError("This archive contains an unsafe file path.")
        if str(path) in seen:
            raise UserArchiveError("This archive contains duplicate paths.")
        seen.add(str(path))
        if path.is_absolute() or not path.parts or any(part in {"", ".", ".."} for part in path.parts):
            raise UserArchiveError("This archive contains an unsafe file path.")
        if path.parts[0] != ARCHIVE_ROOT:
            raise UserArchiveError("This is not an Artemis Houston backup archive.")
        mode = member.external_attr >> 16
        if stat.S_ISLNK(mode):
            raise UserArchiveError("Backup archives cannot contain symbolic links.")
        # Older archives may contain firmware state from a different device or bundle.
        if not path.is_relative_to(ARCHIVE_DATA) or any(path.is_relative_to(p) for p in excluded):
            continue
        total += member.file_size
        if total > available:
            raise UserArchiveError("Not enough free data space to unpack this archive safely.")
        safe_members.append(member)
    return safe_members


def _clear_directory(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    for path in root.iterdir():
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        else:
            path.unlink()


def restore_archive(name: object, *, merge: bool = False, flatten: bool = False, inspect: bool = False) -> dict[str, Any]:
    archive_path = _archive_path(name)
    destination = houston_data_dir()
    destination_parent = destination.parent
    destination_parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".artemis-restore-", dir=destination_parent))
    try:
        with zipfile.ZipFile(archive_path) as archive:
            members = _safe_members(archive, staging)
            archive.extractall(staging, members=members)
        restored = staging / ARCHIVE_DATA
        if not restored.is_dir():
            raise UserArchiveError("This archive does not contain Artemis Houston data.")

        report = compatibility(restored)
        if inspect:
            return {"name": archive_path.name, **report}
        if report["requiresFlatten"] and not flatten:
            raise UserArchiveError("This archive uses old, incompatible routing. Check compatibility and confirm Flatten and import first.")
        if flatten:
            compatibility(restored, flatten=True)
        if merge:
            count = merge_libraries(restored, destination)
            return {"name": archive_path.name, "mergedFiles": count, **report}
        for path, value in stable_setlists(restored).items():
            write_json(path, value)

        _replace_contents(destination, restored)
        ensure_houston_user_dirs()
    except (OSError, zipfile.BadZipFile) as exc:
        raise UserArchiveError(f"Unable to restore the archive: {exc}") from exc
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    return {"name": archive_path.name}


def _move_contents(source: Path, destination: Path, preserved: set[Path],
                   moves: list[tuple[Path, Path]]) -> None:
    # Keep protected entries and their ancestors in place throughout the operation.
    destination.mkdir(parents=True, exist_ok=True)
    for entry in source.iterdir():
        relative = Path(entry.name)
        target = destination / entry.name
        if relative in preserved:
            continue
        children = {path.relative_to(relative) for path in preserved if path.is_relative_to(relative)}
        if children:
            if entry.is_symlink() or not entry.is_dir() or target.is_symlink():
                raise UserArchiveError("Invalid parent directory for protected device data.")
            _move_contents(entry, target, children, moves)
            continue
        entry.replace(target)
        moves.append((entry, target))


def _replace_contents(root: Path, incoming: Path | None = None) -> None:
    root = root.absolute()
    profile = chromium_profile_dir().absolute()
    if root == root.parent or root.is_symlink() or root.is_relative_to(profile):
        raise UserArchiveError("Artemis user data location is invalid.")
    root.mkdir(parents=True, exist_ok=True)
    protected = [profile, *(path.absolute() for path in (*firmware_identity_files(), firmware_requirement_file()))]
    logs = houston_data_dir().absolute() / "logs"
    if logs.is_mount():
        protected.append(logs)
    preserved = {path.relative_to(root) for path in protected if path.is_relative_to(root)}
    rollback = Path(tempfile.mkdtemp(prefix=".houston-rollback-", dir=root.parent))
    moves: list[tuple[Path, Path]] = []
    try:
        _move_contents(root, rollback, preserved, moves)
        if incoming is not None:
            _move_contents(incoming, root, preserved, moves)
    except BaseException:
        for original, moved in reversed(moves):
            moved.replace(original)
        shutil.rmtree(rollback)
        raise
    shutil.rmtree(rollback)


def reset_houston_data(*, full: bool) -> None:
    root = houston_root() if full else houston_data_dir()
    try:
        _replace_contents(root)
        ensure_houston_user_dirs()
    except OSError as exc:
        raise UserArchiveError(f"Unable to delete Houston data: {exc}") from exc


def finish_factory_reset(config_root: Path) -> None:
    session_dir = config_root / "houston"
    (session_dir / "tone3000-session.json").unlink(missing_ok=True)
    for draft in session_dir.glob(".tone3000-*"):
        draft.unlink(missing_ok=True)
    _clear_directory(user_files_root())
    marker = houston_root().parent / ".factory-reset-browser-pending"
    marker.write_text("pending\n", encoding="utf-8")
