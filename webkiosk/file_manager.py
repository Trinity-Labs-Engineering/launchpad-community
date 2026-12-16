from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import threading
from dataclasses import dataclass
from contextlib import ExitStack, contextmanager
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

from webkiosk.data_paths import houston_data_dir, user_downloads_dir, user_files_root, user_imports_dir, user_recordings_dir, user_updates_dir
from webkiosk.asset_provenance import asset_manifest_lock, provenance_path, write_json_atomic


INVALID_NAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
DOS_RESERVED_NAMES = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{index}" for index in range(1, 10)),
    *(f"LPT{index}" for index in range(1, 10)),
}
DATA_RUNTIME_FOLDERS_WITHOUT_SIZE = {"config", "downloads", "houston-chromium-profile", "ir", "launchpad", "logs", "nam", "objects", "run", "state"}


ASSET_EXTENSIONS = {
    "NAM": {".nam"},
    "IR": {".wav", ".wave", ".aif", ".aiff", ".flac"},
}


class FileManagerError(RuntimeError):
    status = 400


class FileManagerNotFound(FileManagerError):
    status = 404


class FileManagerConflict(FileManagerError):
    status = 409


class FileManagerLocked(FileManagerError):
    status = 423


@dataclass(frozen=True)
class CategoryPolicy:
    category_id: str
    root: Path
    allow_directories: bool
    recording_sessions: bool = False


def _categories() -> dict[str, CategoryPolicy]:
    return {
        "data": CategoryPolicy("data", houston_data_dir(), allow_directories=True),
        "downloads": CategoryPolicy("downloads", user_downloads_dir(), allow_directories=True),
        "imports": CategoryPolicy("imports", user_imports_dir(), allow_directories=True),
        "recordings": CategoryPolicy("recordings", user_recordings_dir(), allow_directories=False, recording_sessions=True),
        "updates": CategoryPolicy("updates", user_updates_dir(), allow_directories=True),
    }


def _iso_timestamp(value: float) -> str:
    return datetime.fromtimestamp(value, tz=timezone.utc).isoformat().replace("+00:00", "Z")


def populate_added_dates(entries_by_path: dict[Path, dict[str, Any]]) -> None:
    """Read birth times in batches. Filesystems without them retain modifiedAt."""
    paths = list(entries_by_path)
    for offset in range(0, len(paths), 128):
        batch = paths[offset:offset + 128]
        try:
            result = subprocess.run(
                ["stat", r"--printf=%n\0%w\0", "--", *batch],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=2,
            )
        except (OSError, subprocess.TimeoutExpired):
            return
        fields = result.stdout.split(b"\0")
        for filename, birth_time in zip(fields[::2], fields[1::2]):
            try:
                added_at = datetime.fromisoformat(birth_time.decode("ascii"))
            except ValueError:
                continue
            entry = entries_by_path.get(Path(os.fsdecode(filename)))
            if entry is not None:
                entry["addedAt"] = added_at.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _validate_name(value: object) -> str:
    name = str(value or "").strip()
    if not name:
        raise FileManagerError("A name is required.")
    if name in {".", ".."} or name.startswith("."):
        raise FileManagerError("Hidden and relative names are not allowed.")
    if name.endswith((" ", ".")) or INVALID_NAME_CHARS.search(name):
        raise FileManagerError("That name contains characters which are not supported by the transfer drive.")
    if name.split(".", 1)[0].upper() in DOS_RESERVED_NAMES:
        raise FileManagerError("That name is reserved by desktop operating systems.")
    try:
        encoded_name = name.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise FileManagerError("That name contains invalid Unicode characters.") from exc
    if len(name) > 255 or len(encoded_name) > 255:
        raise FileManagerError("That name is too long.")
    return name


class RestrictedFileManager:
    def __init__(self) -> None:
        self._lock = threading.RLock()

    def policy(self, category: object) -> CategoryPolicy:
        category_id = str(category or "").strip().lower()
        policy = _categories().get(category_id)
        if policy is None:
            raise FileManagerNotFound("Unknown file category.")
        if category_id == "data":
            return policy
        user_root = user_files_root().resolve()
        try:
            relative = policy.root.resolve().relative_to(user_root)
        except (OSError, ValueError) as exc:
            raise FileManagerError("File category configuration is outside the user-files volume.") from exc
        expected_name = {"downloads": "Downloads", "imports": "Imports", "recordings": "Recordings", "updates": "Updates"}[category_id]
        if relative.parts != (expected_name,):
            raise FileManagerError("File category configuration does not match the protected user-files layout.")
        return policy

    def requires_user_files_volume(self, category: object) -> bool:
        return self.policy(category).category_id != "data"

    def _relative_parts(self, raw_path: object, *, allow_empty: bool) -> tuple[str, ...]:
        value = str(raw_path or "").strip()
        if not value:
            if allow_empty:
                return ()
            raise FileManagerError("A file path is required.")
        if "\\" in value:
            raise FileManagerError("File paths must use forward slashes.")
        path = PurePosixPath(value)
        if path.is_absolute() or any(part in {"", ".", ".."} or part.startswith(".") for part in path.parts):
            raise FileManagerError("Invalid file path.")
        return tuple(path.parts)

    def _resolve(self, policy: CategoryPolicy, raw_path: object, *, allow_empty: bool = False, must_exist: bool = True) -> Path:
        parts = self._relative_parts(raw_path, allow_empty=allow_empty)
        root = policy.root.resolve()
        candidate = root.joinpath(*parts)
        current = root
        for part in parts:
            current = current / part
            if current.is_symlink():
                raise FileManagerError("Symbolic links are not available in the file manager.")
        try:
            resolved = candidate.resolve(strict=False)
            resolved.relative_to(root)
        except (OSError, ValueError) as exc:
            raise FileManagerError("File path is outside its allowed category.") from exc
        if must_exist and not resolved.exists():
            raise FileManagerNotFound("The selected file no longer exists.")
        return resolved

    def _require_root(self, policy: CategoryPolicy) -> Path:
        root = policy.root
        if not root.is_dir():
            message = "Artemis data is unavailable." if policy.category_id == "data" else "User files are not mounted locally. Disable USB data transfer first."
            raise FileManagerLocked(message)
        return root.resolve()

    @staticmethod
    def _recording_metadata_path(path: Path) -> Path:
        # Houston v2 uses recording.json; retain legacy sessions.
        current = path / "recording.json"
        return current if current.exists() else path / "session.json"

    def _recording_entry(self, path: Path) -> dict[str, Any] | None:
        metadata_path = self._recording_metadata_path(path)
        if metadata_path.is_symlink():
            return None
        try:
            payload = json.loads(metadata_path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            return None
        if not isinstance(payload, dict):
            return None
        name = str(payload.get("name") or "").strip()
        recording_id = str(payload.get("id") or payload.get("recording_id") or "").strip()
        relative_path = str(payload.get("relative_path") or "").strip()
        if not name or not recording_id:
            return None
        matches_storage = recording_id == path.name
        if relative_path:
            relative = PurePosixPath(relative_path)
            matches_storage = matches_storage and not relative.is_absolute() and relative.parts == (path.name,)
        if not matches_storage:
            return None
        info = path.stat()
        return {
            "name": name,
            "storageName": path.name,
            "path": path.name,
            "kind": "recording",
            "size": self._tree_size(path),
            "modifiedAt": _iso_timestamp(info.st_mtime),
            "updateBundle": False,
        }

    @staticmethod
    def _tree_size(root: Path) -> int:
        total = 0
        try:
            for parent, directories, files in os.walk(root, followlinks=False):
                directories[:] = [name for name in directories if not name.startswith(".")]
                for name in files:
                    if name.startswith("."):
                        continue
                    path = Path(parent) / name
                    try:
                        if not path.is_symlink():
                            total += path.stat().st_size
                    except OSError:
                        continue
        except OSError:
            return 0
        return total

    @staticmethod
    def _json_strings(value: Any) -> list[str]:
        """Return nested string values from a JSON-compatible payload."""
        if isinstance(value, str):
            return [value]
        if isinstance(value, list):
            output: list[str] = []
            for item in value:
                output.extend(RestrictedFileManager._json_strings(item))
            return output
        if isinstance(value, dict):
            output = []
            for item in value.values():
                output.extend(RestrictedFileManager._json_strings(item))
            return output
        return []

    def _preset_asset_usages(self, asset_kind: str = "NAM") -> dict[Path, list[dict[str, str]]]:
        """Index user assets referenced by Houston preset bundles.

        Houston stores current presets as a ``preset.json`` plus dependency
        documents in the same bundle. Legacy presets may still be a single
        JSON file, so both layouts are inspected.
        """
        data_root = self.policy("data").root.resolve()
        presets_root = data_root / "presets"
        if not presets_root.is_dir():
            return {}

        preset_documents = [
            path
            for path in presets_root.rglob("*.json")
            if path.is_file() and (path.name.casefold() == "preset.json" or path.parent == presets_root)
        ]
        usages: dict[Path, list[dict[str, str]]] = {}
        for preset_document in preset_documents:
            try:
                preset_payload = json.loads(preset_document.read_text(encoding="utf-8"))
            except (OSError, ValueError, TypeError):
                continue
            if not isinstance(preset_payload, dict):
                continue
            preset_name = str(preset_payload.get("name") or preset_document.parent.name or preset_document.stem).strip()
            preset_path = str(preset_document.resolve())
            bundle_documents = (
                sorted(preset_document.parent.rglob("*.json"))
                if preset_document.name.casefold() == "preset.json"
                else [preset_document]
            )
            referenced_paths: set[Path] = set()
            for document in bundle_documents:
                try:
                    payload = json.loads(document.read_text(encoding="utf-8"))
                except (OSError, ValueError, TypeError):
                    continue
                for raw_reference in self._json_strings(payload):
                    reference = raw_reference.strip()
                    if Path(reference).suffix.casefold() not in ASSET_EXTENSIONS[asset_kind]:
                        continue
                    candidate = Path(reference).expanduser()
                    if candidate.is_absolute():
                        referenced_paths.add(candidate.resolve())
                        continue
                    data_candidate = (data_root / candidate).resolve()
                    document_candidate = (document.parent / candidate).resolve()
                    asset_relative_candidate = (data_root / asset_kind / candidate).resolve()
                    asset_candidate = (data_root / asset_kind / candidate.name).resolve()
                    referenced_paths.add(
                        next(
                            (path for path in (data_candidate, document_candidate, asset_relative_candidate, asset_candidate) if path.is_file()),
                            data_candidate,
                        )
                    )

            usage = {"name": preset_name, "path": preset_path}
            for referenced_path in referenced_paths:
                entries = usages.setdefault(referenced_path, [])
                if usage not in entries:
                    entries.append(usage)
        for entries in usages.values():
            entries.sort(key=lambda entry: (entry["name"].casefold(), entry["path"]))
        return usages

    def _asset_usages_for_targets(self, policy: CategoryPolicy, targets: list[Path]) -> dict[Path, list[dict[str, str]]]:
        """Return preset references for NAM and IR targets in either asset root."""
        if policy.category_id not in {"data", "imports"}:
            return {}
        asset_kinds = {
            asset_kind
            for asset_kind, extensions in ASSET_EXTENSIONS.items()
            if any(target.is_dir() or target.suffix.casefold() in extensions for target in targets)
        }
        if not asset_kinds:
            return {}
        indexes = {asset_kind: self._preset_asset_usages(asset_kind) for asset_kind in asset_kinds}
        output: dict[Path, list[dict[str, str]]] = {}
        for target in targets:
            resolved = target.resolve()
            usages: list[dict[str, str]] = []
            if target.is_file():
                matching_indexes = (
                    index
                    for asset_kind, index in indexes.items()
                    if target.suffix.casefold() in ASSET_EXTENSIONS[asset_kind]
                )
                referenced_entries = (index.get(resolved, []) for index in matching_indexes)
            else:
                referenced_entries = (
                    entries
                    for index in indexes.values()
                    for referenced_path, entries in index.items()
                    if referenced_path.is_relative_to(resolved)
                )
            for entries in referenced_entries:
                for entry in entries:
                    if entry not in usages:
                        usages.append(entry)
            output[target] = sorted(usages, key=lambda entry: (entry["name"].casefold(), entry["path"]))
        return output

    def _trash_roots(self) -> list[Path]:
        root = user_files_root().resolve()
        if not root.is_dir():
            return []
        output: list[Path] = []
        for path in root.iterdir():
            if path.is_symlink() or not path.is_dir():
                continue
            if path.name in {".Trash", ".Trashes"} or path.name.startswith(".Trash-"):
                output.append(path)
        return output

    @staticmethod
    def _tree_size_including_hidden(root: Path) -> int:
        total = 0
        for parent, _directories, files in os.walk(root, followlinks=False):
            for name in files:
                path = Path(parent) / name
                try:
                    if not path.is_symlink():
                        total += path.stat().st_size
                except OSError:
                    continue
        return total

    def trash_size(self) -> int:
        with self._lock:
            return sum(self._tree_size_including_hidden(root) for root in self._trash_roots())

    def empty_trash(self) -> int:
        with self._lock:
            self._require_root(self.policy("imports"))
            reclaimed = self.trash_size()
            for root in self._trash_roots():
                for child in root.iterdir():
                    if child.is_symlink() or not child.is_dir():
                        child.unlink(missing_ok=True)
                    else:
                        shutil.rmtree(child)
            return reclaimed

    def asset_library(self, kind: object) -> dict[str, Any]:
        asset_kind = str(kind or "").upper()
        if asset_kind not in ASSET_EXTENSIONS:
            raise FileManagerError("Choose a NAM or IR library.")
        with self._lock:
            usages = self._preset_asset_usages(asset_kind)
            entries_by_path: dict[Path, dict[str, Any]] = {}
            for category in ("data", "imports"):
                policy = self.policy(category)
                root = self._resolve(policy, asset_kind, must_exist=False)
                if not root.is_dir():
                    continue
                for parent, directories, files in os.walk(root, followlinks=False):
                    folder = Path(parent)
                    directories[:] = [name for name in directories
                                      if not name.startswith(".") and not (folder / name).is_symlink()]
                    for name in files:
                        path = folder / name
                        if name.startswith(".") or path.is_symlink() or path.suffix.casefold() not in ASSET_EXTENSIONS[asset_kind]:
                            continue
                        if not path.is_file():
                            continue
                        info = path.stat()
                        group = folder.relative_to(root).as_posix()
                        entries_by_path[path] = {
                            "name": name, "path": path.relative_to(policy.root.resolve()).as_posix(),
                            "kind": "file", "category": category, "size": info.st_size,
                            "modifiedAt": _iso_timestamp(info.st_mtime),
                            "group": "" if group == "." else group,
                            "presetUsages": usages.get(path.resolve(), []),
                        }
            populate_added_dates(entries_by_path)
            entries = list(entries_by_path.values())
            entries.sort(key=lambda entry: (entry["name"].casefold(), entry["category"], entry["path"]))
            return {"ok": True, "entries": entries}

    def audio_library(self) -> dict[str, Any]:
        """Loops stay atomic; expose only playable samples from the user volume."""
        with self._lock:
            entries_by_path: dict[Path, dict[str, Any]] = {}
            for category in ("recordings", "imports"):
                policy = self.policy(category)
                root = self._require_root(policy)
                for parent, directories, files in os.walk(root, followlinks=False):
                    folder = Path(parent)
                    directories[:] = [name for name in directories if not name.startswith(".")
                                      and not (folder / name).is_symlink()
                                      and not (category == "imports" and folder == root
                                               and name.casefold() in {"nam", "ir"})]
                    if category == "recordings" and folder != root:
                        # Never expose individual tracks or invalid session internals.
                        if any((folder / name).exists() for name in ("recording.json", "session.json")):
                            entry = self._recording_entry(folder) if folder.parent == root else None
                            if entry is not None:
                                entries_by_path[folder] = {**entry, "category": category, "manageable": True}
                            directories[:] = []
                            continue
                    for name in files:
                        path = folder / name
                        if name.startswith(".") or path.is_symlink() or path.suffix.lower() not in {".wav", ".mp3", ".flac"}:
                            continue
                        if not path.is_file():
                            continue
                        info = path.stat()
                        entries_by_path[path] = {
                            "name": name, "path": path.relative_to(root).as_posix(),
                            "kind": "file", "category": category, "size": info.st_size,
                            "modifiedAt": _iso_timestamp(info.st_mtime),
                            "manageable": category == "imports" or folder == root,
                        }
            populate_added_dates(entries_by_path)
            entries = list(entries_by_path.values())
            entries.sort(key=lambda item: (item["modifiedAt"], item["name"].casefold()), reverse=True)
            return {"ok": True, "entries": entries}

    def list(self, category: object, raw_path: object = "") -> dict[str, Any]:
        policy = self.policy(category)
        with self._lock:
            self._require_root(policy)
            if policy.recording_sessions and str(raw_path or "").strip():
                raise FileManagerError("Recording sessions are protected as complete units.")
            directory = self._resolve(policy, raw_path, allow_empty=True)
            if not directory.is_dir():
                raise FileManagerError("The selected path is not a folder.")
            relative = directory.relative_to(policy.root.resolve()).as_posix()
            if relative == ".":
                relative = ""
            entries: list[dict[str, Any]] = []
            relative_parts = PurePosixPath(relative).parts if relative else ()
            nam_usages = (
                self._preset_asset_usages()
                if policy.category_id == "data" and (not relative_parts or relative_parts[0].casefold() == "nam")
                else {}
            )
            for path in directory.iterdir():
                if path.name.startswith(".") or path.is_symlink():
                    continue
                try:
                    mode = path.stat().st_mode
                except OSError:
                    continue
                if policy.recording_sessions:
                    if stat.S_ISDIR(mode):
                        entry = self._recording_entry(path)
                        if entry is not None:
                            entries.append(entry)
                    elif stat.S_ISREG(mode):
                        entries.append(
                            {
                                "name": path.name,
                                "path": path.name,
                                "kind": "file",
                                "size": path.stat().st_size,
                                "modifiedAt": _iso_timestamp(path.stat().st_mtime),
                                "updateBundle": False,
                            }
                        )
                    continue
                if not (stat.S_ISDIR(mode) or stat.S_ISREG(mode)):
                    continue
                child_relative = path.relative_to(policy.root.resolve()).as_posix()
                is_directory = stat.S_ISDIR(mode)
                skip_directory_size = (
                    is_directory
                    and policy.category_id == "data"
                    and relative == ""
                    and path.name.casefold() in DATA_RUNTIME_FOLDERS_WITHOUT_SIZE
                )
                preset_usages: list[dict[str, str]] = []
                if not is_directory and path.suffix.casefold() == ".nam":
                    preset_usages = nam_usages.get(path.resolve(), [])
                elif is_directory and (
                    path.name.casefold() == "nam"
                    or (relative_parts and relative_parts[0].casefold() == "nam")
                ):
                    for referenced_path, usages in nam_usages.items():
                        try:
                            referenced_path.relative_to(path.resolve())
                        except ValueError:
                            continue
                        for usage in usages:
                            if usage not in preset_usages:
                                preset_usages.append(usage)
                    preset_usages.sort(key=lambda entry: (entry["name"].casefold(), entry["path"]))
                entries.append(
                    {
                        "name": path.name,
                        "path": child_relative,
                        "kind": "directory" if is_directory else "file",
                        # Avoid recursively walking hidden runtime trees merely
                        # by opening Files; normal folder-size API behaviour is
                        # retained for compatibility.
                        "size": 0 if skip_directory_size else self._tree_size(path) if is_directory else path.stat().st_size,
                        "modifiedAt": _iso_timestamp(path.stat().st_mtime),
                        "updateBundle": policy.category_id == "updates" and not is_directory and path.suffix.lower() == ".raucb",
                        "presetUsages": preset_usages,
                    }
                )
            entries.sort(key=lambda item: (item["kind"] not in {"directory", "recording"}, str(item["name"]).casefold()))
            parent = PurePosixPath(relative).parent.as_posix() if relative else None
            if parent == ".":
                parent = ""
            return {"ok": True, "category": policy.category_id, "path": relative, "parent": parent, "entries": entries}

    def mkdir(self, category: object, raw_directory: object, raw_name: object) -> Path:
        policy = self.policy(category)
        if not policy.allow_directories:
            raise FileManagerError("Recording sessions cannot contain file-manager folders.")
        name = _validate_name(raw_name)
        with self._lock:
            self._require_root(policy)
            directory = self._resolve(policy, raw_directory, allow_empty=True)
            if not directory.is_dir():
                raise FileManagerError("The selected parent is not a folder.")
            target = self._resolve(policy, (PurePosixPath(str(raw_directory or "")) / name).as_posix(), must_exist=False)
            if target.exists():
                raise FileManagerConflict("A file or folder with that name already exists.")
            target.mkdir()
            return target

    @staticmethod
    def _asset_manifest_updates(policy: CategoryPolicy, source: Path, target: Path | None) -> list[tuple[Path, dict, dict]]:
        """Keep Houston's collection assignments attached to managed assets."""
        if policy.category_id not in {"data", "imports"}:
            return []
        updates = []
        for kind in ASSET_EXTENSIONS:
            root = policy.root.resolve() / kind
            if source == root or not source.is_relative_to(root):
                continue
            manifest = root / "manifest.json"
            if manifest.is_symlink():
                continue
            try:
                original = json.loads(manifest.read_text(encoding="utf-8"))
            except (OSError, ValueError, TypeError):
                continue
            if not isinstance(original, dict) or original.get("version") != 1 or not isinstance(original.get("collections"), list):
                continue
            updated = json.loads(json.dumps(original))
            changed = False
            for collection in updated["collections"]:
                if not isinstance(collection, dict) or not isinstance(collection.get("files"), list):
                    continue
                files = []
                for entry in collection["files"]:
                    relative = PurePosixPath(entry) if isinstance(entry, str) else None
                    if relative is None or relative.is_absolute() or ".." in relative.parts:
                        files.append(entry)
                        continue
                    asset = root.joinpath(*relative.parts)
                    if asset != source and not (source.is_dir() and asset.is_relative_to(source)):
                        files.append(entry)
                        continue
                    changed = True
                    if target is not None and target.is_relative_to(root):
                        replacement = target / asset.relative_to(source) if asset != source else target
                        files.append(replacement.relative_to(root).as_posix())
                collection["files"] = files
            if changed:
                updates.append((manifest, original, updated))
        return updates

    @contextmanager
    def _asset_metadata_transaction(self, policy: CategoryPolicy, source: Path, target: Path | None):
        with ExitStack() as locks:
            if policy.category_id in {"data", "imports"}:
                roots = [policy.root.resolve() / kind for kind in ASSET_EXTENSIONS]
                for root in sorted(roots):
                    if root.is_dir() and (source.is_relative_to(root) or (target is not None and target.is_relative_to(root))):
                        locks.enter_context(asset_manifest_lock(root))
            with self._asset_metadata_change(policy, source, target):
                yield

    @contextmanager
    def _asset_metadata_change(self, policy: CategoryPolicy, source: Path, target: Path | None):
        # Metadata is ready before a renamed pending asset becomes visible to
        # Houston. Roll it back if the filesystem operation itself fails.
        updates = self._asset_manifest_updates(policy, source, target)
        is_asset = source.is_file() and any(source.suffix.lower() in extensions for extensions in ASSET_EXTENSIONS.values())
        sidecar = provenance_path(source) if is_asset else None
        if sidecar is not None and (not sidecar.is_file() or sidecar.is_symlink()):
            sidecar = None
        destination_sidecar = provenance_path(target) if is_asset and target is not None else None
        if destination_sidecar is not None and destination_sidecar.exists():
            raise FileManagerConflict("Provenance metadata already exists for that name.")
        written = []
        sidecar_moved = False
        try:
            for path, original, updated in updates:
                write_json_atomic(path, updated)
                written.append((path, original))
            if sidecar is not None and destination_sidecar is not None:
                sidecar.rename(destination_sidecar)
                sidecar_moved = True
            yield
        except Exception:
            if sidecar_moved:
                destination_sidecar.rename(sidecar)
            for path, original in reversed(written):
                write_json_atomic(path, original)
            raise
        else:
            if sidecar is not None and target is None:
                sidecar.unlink(missing_ok=True)

    def rename(self, category: object, raw_path: object, raw_name: object) -> Path:
        policy = self.policy(category)
        name = _validate_name(raw_name)
        with self._lock:
            self._require_root(policy)
            source = self._resolve(policy, raw_path)
            if policy.recording_sessions:
                if source.parent != policy.root.resolve():
                    raise FileManagerError("Only top-level recordings can be renamed.")
                if source.is_file():
                    target = source.with_name(name)
                    if target.exists():
                        raise FileManagerConflict("A recording with that name already exists.")
                    source.rename(target)
                    return target
                if not source.is_dir():
                    raise FileManagerError("Only recording files or complete sessions can be renamed.")
                if self._recording_entry(source) is None:
                    raise FileManagerError("This recording metadata does not match its stable session ID.")
                metadata_path = self._recording_metadata_path(source)
                try:
                    payload = json.loads(metadata_path.read_text(encoding="utf-8"))
                except (OSError, ValueError, TypeError) as exc:
                    raise FileManagerError("This recording has no valid session metadata.") from exc
                if not isinstance(payload, dict):
                    raise FileManagerError("This recording has no valid session metadata.")
                payload["name"] = name
                descriptor, temporary_name = tempfile.mkstemp(prefix=".session-", suffix=".json", dir=source)
                try:
                    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                        json.dump(payload, handle, indent=2, ensure_ascii=False)
                        handle.write("\n")
                        handle.flush()
                        os.fsync(handle.fileno())
                    os.replace(temporary_name, metadata_path)
                finally:
                    try:
                        os.unlink(temporary_name)
                    except FileNotFoundError:
                        pass
                return source

            target = source.with_name(name)
            self._resolve(policy, target.relative_to(policy.root.resolve()).as_posix(), must_exist=False)
            if target.exists():
                raise FileManagerConflict("A file or folder with that name already exists.")
            with self._asset_metadata_transaction(policy, source, target):
                source.rename(target)
            return target

    def move(self, category: object, raw_path: object, raw_target_directory: object) -> Path:
        policy = self.policy(category)
        if not policy.allow_directories:
            raise FileManagerError("Recording session IDs and locations are fixed.")
        with self._lock:
            self._require_root(policy)
            source = self._resolve(policy, raw_path)
            target_directory = self._resolve(policy, raw_target_directory, allow_empty=True)
            if not target_directory.is_dir():
                raise FileManagerError("The destination is not a folder.")
            if source.is_dir():
                try:
                    target_directory.relative_to(source)
                except ValueError:
                    pass
                else:
                    raise FileManagerError("A folder cannot be moved inside itself.")
            target = target_directory / source.name
            if target.exists():
                raise FileManagerConflict("The destination already contains that name.")
            with self._asset_metadata_transaction(policy, source, target):
                source.rename(target)
            return target

    def delete_many(
        self,
        category: object,
        raw_paths: object,
        *,
        confirm_referenced: bool = False,
    ) -> list[Path]:
        policy = self.policy(category)
        with self._lock:
            self._require_root(policy)
            if isinstance(raw_paths, (str, bytes)) or not isinstance(raw_paths, list):
                values = [raw_paths]
            else:
                values = raw_paths
            if not values:
                raise FileManagerError("Select at least one file to delete.")
            if len(values) > 500:
                raise FileManagerError("No more than 500 files can be deleted at once.")

            targets: list[Path] = []
            seen: set[Path] = set()
            for raw_path in values:
                target = self._resolve(policy, raw_path)
                if target in seen:
                    continue
                seen.add(target)
                targets.append(target)
            if policy.recording_sessions and any(target.parent != policy.root.resolve() for target in targets):
                raise FileManagerError("Only top-level recording files or complete sessions can be deleted.")
            if len(targets) > 1 and any(not target.is_file() for target in targets):
                valid_recording_selection = policy.recording_sessions and all(
                    target.is_file() or (target.is_dir() and self._recording_entry(target) is not None)
                    for target in targets
                )
                if not valid_recording_selection:
                    raise FileManagerError("Mass delete is available only for loose files or complete recording sessions.")

            usages = self._asset_usages_for_targets(policy, targets)
            referenced = {
                target: entries
                for target, entries in usages.items()
                if entries
            }
            if referenced and not confirm_referenced:
                preset_names = sorted({entry["name"] for entries in referenced.values() for entry in entries}, key=str.casefold)
                raise FileManagerConflict(
                    "Deletion needs confirmation because the selection contains asset files used by: "
                    f"{', '.join(preset_names)}."
                )

            for target in targets:
                with self._asset_metadata_transaction(policy, target, None):
                    if target.is_dir():
                        shutil.rmtree(target)
                    else:
                        target.unlink()
            remaining = [target for target in targets if target.exists()]
            if remaining:
                raise FileManagerConflict(f"Unable to delete {len(remaining)} selected item(s).")
            return targets

    def delete(self, category: object, raw_path: object) -> Path:
        return self.delete_many(category, [raw_path])[0]

    def saved_update_bundles(self, previous_path: str = "") -> list[dict[str, str | int]]:
        policy = self.policy("updates")
        with self._lock:
            root = self._require_root(policy)
            bundles: list[tuple[str, int, int]] = []
            pending = [root]
            while pending:
                for path in pending.pop().iterdir():
                    if path.name.startswith("."):
                        continue
                    info = path.lstat()
                    if stat.S_ISDIR(info.st_mode):
                        pending.append(path)
                    elif stat.S_ISREG(info.st_mode) and path.suffix.lower() == ".raucb":
                        bundles.append((path.relative_to(root).as_posix(), info.st_mtime_ns, info.st_size))

            # Prefer a bundle copied during this transfer, even when the host
            # preserves an older modification date on the newly copied file.
            bundles.sort(key=lambda item: (item[0] == previous_path, -item[1], item[0]))
            return [{"path": path, "name": PurePosixPath(path).name, "size": size} for path, _, size in bundles]

    def update_bundle(self, raw_path: object) -> Path:
        policy = self.policy("updates")
        with self._lock:
            self._require_root(policy)
            bundle = self._resolve(policy, raw_path)
            if bundle.is_symlink() or not bundle.is_file() or bundle.suffix.lower() != ".raucb":
                raise FileManagerError("Only .raucb files in Updates can be installed.")
            return bundle


FILE_MANAGER = RestrictedFileManager()
