from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import threading
import time
import zipfile
import zlib
from contextlib import ExitStack, contextmanager, nullcontext
from pathlib import Path, PurePosixPath

from webkiosk.asset_provenance import asset_manifest_lock, provenance_path, write_json_atomic
from webkiosk.data_paths import browser_download_root, ensure_houston_user_dirs, houston_downloads_dir, user_downloads_dir, user_imports_dir
from webkiosk.launchpad_logging import append_json_log


PARTIAL_SUFFIXES = {".crdownload", ".download", ".part", ".tmp"}
ASSET_DIRECTORIES = {
    ".nam": "NAM",
    ".wav": "IR",
    ".wave": "IR",
    ".aif": "IR",
    ".aiff": "IR",
    ".flac": "IR",
}
MAX_ZIP_MEMBERS = 4096
MAX_ZIP_UNCOMPRESSED_BYTES = 2 * 1024 * 1024 * 1024
TONE3000_WEB_INBOX = "tone3000-web"
# Keep processing downloads staged by older versions or copied from USB.
TONE3000_WEB_INBOXES = (TONE3000_WEB_INBOX, ".tone3000-web")
TONE3000_WEB_PROVENANCE = {"version": 1, "source": "t3k", "origin": "webkiosk"}
ASSET_MANIFEST_NAME = "manifest.json"
ASSET_MANIFEST_VERSION = 1

_normalizer_lock = threading.Lock()
_normalizer_thread: threading.Thread | None = None
_operation_lock: threading.RLock | None = None
_normalizer_busy = threading.Event()


def download_normalizer_busy() -> bool:
    return _normalizer_busy.is_set()


def _env_bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return str(value).strip().lower() in {"1", "true", "yes", "on", "enabled"}


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default


def _unique_destination(path: Path) -> Path:
    if not path.exists() and not provenance_path(path).exists():
        return path
    for index in range(1, 1000):
        candidate = path.with_name(f"{path.stem} ({index}){path.suffix}")
        if not candidate.exists() and not provenance_path(candidate).exists():
            return candidate
    return path.with_name(f"{path.stem} ({int(time.time())}){path.suffix}")


def _collection_id(label: str, source_archive: str | None) -> str:
    token = re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-") or "downloaded-files"
    return f"archive:{token}" if source_archive else f"downloads:{token}"


def _read_asset_manifest(asset_dir: Path) -> dict[str, object]:
    path = asset_dir / ASSET_MANIFEST_NAME
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return {"version": ASSET_MANIFEST_VERSION, "collections": []}
    collections = document.get("collections") if isinstance(document, dict) else None
    return {
        "version": ASSET_MANIFEST_VERSION,
        "collections": list(collections) if isinstance(collections, list) else [],
    }


def _write_asset_manifest(asset_dir: Path, document: dict[str, object]) -> None:
    asset_dir.mkdir(parents=True, exist_ok=True)
    path = asset_dir / ASSET_MANIFEST_NAME
    descriptor, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=asset_dir)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as output:
            json.dump(document, output, indent=2, sort_keys=True)
            output.write("\n")
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary_name, path)
    finally:
        Path(temporary_name).unlink(missing_ok=True)


def _record_asset_collection(
    folder_name: str,
    paths: list[Path],
    *,
    source_archive: str | None,
) -> None:
    """Record published assets while the caller holds the staging lock."""
    if not paths:
        return
    asset_dir = (user_imports_dir() / folder_name).resolve()
    label = Path(source_archive).stem if source_archive else "Individual Downloads"
    collection_id = _collection_id(label, source_archive)
    document = _read_asset_manifest(asset_dir)
    collections = document["collections"]
    assert isinstance(collections, list)
    collection = next((
        item for item in collections
        if isinstance(item, dict) and item.get("id") == collection_id
    ), None)
    if collection is None:
        collection = {
            "id": collection_id,
            "name": label,
            "sourceArchive": source_archive or None,
            "files": [],
        }
        collections.append(collection)
    files = collection.get("files")
    if not isinstance(files, list):
        files = []
        collection["files"] = files
    known = {str(value) for value in files if isinstance(value, str)}
    for path in paths:
        try:
            relative_path = path.resolve().relative_to(asset_dir).as_posix()
        except ValueError:
            continue
        if relative_path not in known:
            files.append(relative_path)
            known.add(relative_path)
    collections.sort(key=lambda item: str(item.get("name", "")).lower() if isinstance(item, dict) else "")
    _write_asset_manifest(asset_dir, document)


@contextmanager
def _staging_manifest_locks(folder_names):
    # Houston imports and prunes staged manifests under these same locks.
    # Publish the files and their collection assignments as one transaction.
    roots = {(user_imports_dir() / folder_name).resolve() for folder_name in folder_names}
    with ExitStack() as locks:
        for root in sorted(roots, key=str):
            root.mkdir(parents=True, exist_ok=True)
            locks.enter_context(asset_manifest_lock(root))
        yield


def _commit_asset(source: Path, destination: Path, *, provenance: dict | None = None) -> Path:
    """Copy an asset atomically, then remove its inbox copy."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination = _unique_destination(destination)
    descriptor, temporary_name = tempfile.mkstemp(prefix=f".{destination.name}.", suffix=".importing", dir=destination.parent)
    temporary = Path(temporary_name)
    metadata = provenance_path(destination)
    metadata_written = False
    published = False
    try:
        with os.fdopen(descriptor, "wb") as output, source.open("rb") as input_file:
            shutil.copyfileobj(input_file, output, length=1024 * 1024)
            output.flush()
            os.fsync(output.fileno())
        if provenance is not None:
            try:
                # Houston may import the asset as soon as it is visible.
                write_json_atomic(metadata, provenance)
                metadata_written = True
            except OSError as exc:
                # Optional branding must never prevent a working download.
                append_json_log("download-route", "provenance_write_error", source=str(source), error=str(exc))
        os.replace(temporary, destination)
        try:
            source.unlink()
        except OSError:
            destination.unlink(missing_ok=True)
            raise
        published = True
        return destination
    finally:
        if metadata_written and not published:
            metadata.unlink(missing_ok=True)
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass


def _is_metadata_path(path: Path) -> bool:
    return path.name == ".DS_Store" or path.name.startswith("._") or "__MACOSX" in path.parts


def _route_asset(path: Path, *, nam_destination_dir: Path | None = None, provenance: dict | None = None) -> Path | None:
    if _is_metadata_path(path):
        path.unlink(missing_ok=True)
        return None
    directory = ASSET_DIRECTORIES.get(path.suffix.lower())
    if directory is None:
        return None
    destination_dir = (
        nam_destination_dir
        if directory == "NAM" and nam_destination_dir is not None
        else user_imports_dir() / directory
    )
    return _commit_asset(path, destination_dir / path.name, provenance=provenance)


def _safe_zip_member_path(member: zipfile.ZipInfo) -> PurePosixPath | None:
    # Never unpack a symlink or an absolute/traversal path from an untrusted
    # archive.  ZIP stores POSIX names regardless of the host platform.
    mode = member.external_attr >> 16
    if mode and (mode & 0o170000) == 0o120000:
        return None
    path = PurePosixPath(member.filename)
    if member.is_dir() or path.is_absolute() or not path.parts or any(part in {"", ".", ".."} for part in path.parts):
        return None
    return path


def _extract_zip(archive_path: Path, workspace_dir: Path) -> tuple[Path, list[Path]]:
    """Extract a completed pack into a temporary workspace."""
    with zipfile.ZipFile(archive_path) as archive:
        members = [(member, _safe_zip_member_path(member)) for member in archive.infolist()]
        safe_members = [(member, path) for member, path in members if path is not None]
        total_size = sum(member.file_size for member, _path in safe_members)
        if len(safe_members) > MAX_ZIP_MEMBERS or total_size > MAX_ZIP_UNCOMPRESSED_BYTES:
            raise ValueError("archive exceeds the Artemis extraction safety limit")

        # ZIP import temporarily holds the archive, extracted files, and their
        # atomically copied destinations. Refuse before writing when that peak
        # cannot fit, rather than filling /data and destabilising Launchpad.
        free_bytes = shutil.disk_usage(workspace_dir).free
        reserve_bytes = max(64 * 1024 * 1024, int(_env_float("LAUNCHPAD_IMPORT_FREE_SPACE_RESERVE_BYTES", 256 * 1024 * 1024)))
        peak_bytes = total_size * 2
        if peak_bytes + reserve_bytes > free_bytes:
            raise ValueError(
                f"archive needs about {peak_bytes} bytes of working space; only {max(0, free_bytes - reserve_bytes)} bytes are available"
            )

        temporary_root = Path(tempfile.mkdtemp(prefix=f".{archive_path.stem}.", suffix=".extracting", dir=workspace_dir))
        extracted: list[Path] = []
        try:
            for member, relative_path in safe_members:
                assert relative_path is not None
                target = temporary_root.joinpath(*relative_path.parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(member) as source, target.open("wb") as destination:
                    shutil.copyfileobj(source, destination, length=1024 * 1024)
                extracted.append(target)
        except Exception:
            shutil.rmtree(temporary_root, ignore_errors=True)
            raise

    return temporary_root, extracted


def _process_zip(archive_path: Path, workspace_dir: Path, *, provenance: dict | None = None) -> int:
    _normalizer_busy.set()
    try:
        with _staging_manifest_locks({"NAM", "IR"}):
            return _process_zip_locked(archive_path, workspace_dir, provenance=provenance)
    finally:
        _normalizer_busy.clear()


def _process_zip_locked(archive_path: Path, workspace_dir: Path, *, provenance: dict | None = None) -> int:
    try:
        extracted_root, extracted_files = _extract_zip(archive_path, workspace_dir)
    except (OSError, ValueError, zipfile.BadZipFile, EOFError, NotImplementedError, RuntimeError, zlib.error) as exc:
        append_json_log("download-route", "archive_extract_error", source=str(archive_path), error=str(exc))
        return 0

    moved = 0
    failed = False
    complete = False
    nam_staging_dir: Path | None = None
    published_nam_pack_dir: Path | None = None
    staged_nam_removed_from_count = False
    routed_assets: list[tuple[str, Path, bool]] = []
    try:
        has_nam_assets = any(
            not _is_metadata_path(path) and path.suffix.lower() == ".nam"
            for path in extracted_files
        )
        if has_nam_assets:
            nam_imports_dir = user_imports_dir() / "NAM"
            nam_imports_dir.mkdir(parents=True, exist_ok=True)
            nam_staging_dir = Path(tempfile.mkdtemp(
                prefix=f".{archive_path.stem or 'NAM Pack'}.",
                suffix=".importing",
                dir=nam_imports_dir,
            ))
        for path in extracted_files:
            try:
                destination = _route_asset(path, nam_destination_dir=nam_staging_dir, provenance=provenance)
            except OSError as exc:
                if path.suffix.lower() in ASSET_DIRECTORIES:
                    failed = True
                append_json_log("download-route", "asset_route_error", source=str(path), error=str(exc))
                continue
            if destination is not None:
                moved += 1
                routed_assets.append((str(path), destination, path.suffix.lower() == ".nam"))
        if nam_staging_dir is not None and not failed:
            pack_name = archive_path.stem.strip().strip(".") or "NAM Pack"
            final_pack_dir = _unique_destination((user_imports_dir() / "NAM" / pack_name).resolve())
            os.replace(nam_staging_dir, final_pack_dir)
            published_nam_pack_dir = final_pack_dir
            nam_staging_dir = None
        if nam_staging_dir is not None:
            moved -= sum(1 for _source, _destination, is_nam in routed_assets if is_nam)
            staged_nam_removed_from_count = True
        for source, destination, is_nam in routed_assets:
            if is_nam and published_nam_pack_dir is None:
                continue
            final_destination = (
                published_nam_pack_dir / destination.name
                if is_nam and published_nam_pack_dir is not None
                else destination
            )
            append_json_log(
                "download-route",
                "asset_routed",
                source=source,
                destination=str(final_destination),
                archive=str(archive_path),
            )
        if moved > 0 and not failed:
            final_nam_paths = [
                published_nam_pack_dir / destination.name
                for _source, destination, is_nam in routed_assets
                if is_nam and published_nam_pack_dir is not None
            ]
            final_ir_paths = [
                destination
                for _source, destination, is_nam in routed_assets
                if not is_nam
            ]
            try:
                _record_asset_collection("NAM", final_nam_paths, source_archive=archive_path.name)
                _record_asset_collection("IR", final_ir_paths, source_archive=archive_path.name)
            except OSError as exc:
                append_json_log("download-route", "asset_manifest_error", source=str(archive_path), error=str(exc))
            archive_path.unlink()
            complete = True
    except OSError as exc:
        failed = True
        if nam_staging_dir is not None and not staged_nam_removed_from_count:
            moved -= sum(1 for _source, _destination, is_nam in routed_assets if is_nam)
        append_json_log("download-route", "archive_remove_error", source=str(archive_path), error=str(exc))
    finally:
        if nam_staging_dir is not None:
            shutil.rmtree(nam_staging_dir, ignore_errors=True)
        shutil.rmtree(extracted_root, ignore_errors=True)
    append_json_log("download-route", "archive_extracted", source=str(archive_path), routedAssets=moved, complete=complete)
    return moved


def normalize_downloads_once(*, min_age_seconds: float = 2.0) -> int:
    """Sort completed browser downloads and expand packs into Imports."""
    ensure_houston_user_dirs()
    downloads_dir = houston_downloads_dir()
    try:
        download_roots = {downloads_dir.resolve(), user_downloads_dir().resolve(),
                          (browser_download_root() / "Downloads").resolve()}
        entries = [path for root in download_roots if root.is_dir() for path in root.rglob("*")]
        imports_dir = user_imports_dir()
        if imports_dir.is_dir():
            entries.extend(path for path in imports_dir.rglob("*.zip") if path.is_file())
    except OSError as exc:
        append_json_log("download-route", "download_scan_error", root=str(downloads_dir), error=str(exc))
        return 0

    moved = 0
    now = time.time()
    for path in entries:
        try:
            if path.is_file() and _is_metadata_path(path):
                path.unlink(missing_ok=True)
                continue
            if path.is_symlink() or not path.is_file() or path.name.startswith("."):
                continue
            if path.suffix.lower() in PARTIAL_SUFFIXES or now - path.stat().st_mtime < min_age_seconds:
                continue
            provenance = (
                TONE3000_WEB_PROVENANCE
                if any(path.is_relative_to(root / inbox)
                       for root in download_roots for inbox in TONE3000_WEB_INBOXES)
                else None
            )
            if path.suffix.lower() == ".zip":
                workspace_dir = user_imports_dir()
                workspace_dir.mkdir(parents=True, exist_ok=True)
                moved += _process_zip(path, workspace_dir, provenance=provenance)
                continue
            folder_name = ASSET_DIRECTORIES.get(path.suffix.lower())
            if folder_name is None:
                continue
            with _staging_manifest_locks({folder_name}):
                destination = _route_asset(path, provenance=provenance)
                if destination is not None:
                    try:
                        _record_asset_collection(folder_name, [destination], source_archive=None)
                    except OSError as exc:
                        append_json_log("download-route", "asset_manifest_error", source=str(path), error=str(exc))
        except OSError as exc:
            append_json_log("download-route", "asset_route_error", source=str(path), error=str(exc))
            continue
        if destination is not None:
            moved += 1
            append_json_log("download-route", "asset_routed", source=str(path), destination=str(destination))
    return moved


# Compatibility for callers from the former user-files Imports implementation.
def normalize_root_downloads_once(*, min_age_seconds: float = 2.0) -> int:
    return normalize_downloads_once(min_age_seconds=min_age_seconds)


def _normalizer_worker(interval_seconds: float, min_age_seconds: float) -> None:
    while True:
        with (_operation_lock if _operation_lock is not None else nullcontext()):
            normalize_downloads_once(min_age_seconds=min_age_seconds)
        time.sleep(interval_seconds)


def start_download_normalizer(operation_lock: threading.RLock | None = None) -> None:
    if not _env_bool("LAUNCHPAD_DOWNLOAD_NORMALIZER", True):
        append_json_log("download-route", "normalizer_skipped")
        return

    global _normalizer_thread, _operation_lock
    with _normalizer_lock:
        _operation_lock = operation_lock
        if _normalizer_thread is not None and _normalizer_thread.is_alive():
            return
        interval_seconds = max(1.0, _env_float("LAUNCHPAD_DOWNLOAD_NORMALIZER_INTERVAL_SECONDS", 2.0))
        min_age_seconds = max(0.5, _env_float("LAUNCHPAD_DOWNLOAD_NORMALIZER_MIN_AGE_SECONDS", 2.0))
        _normalizer_thread = threading.Thread(target=_normalizer_worker, args=(interval_seconds, min_age_seconds), daemon=True)
        _normalizer_thread.start()
    append_json_log(
        "download-route",
        "normalizer_started",
        root=str(houston_downloads_dir()),
        intervalSeconds=interval_seconds,
        minAgeSeconds=min_age_seconds,
    )
