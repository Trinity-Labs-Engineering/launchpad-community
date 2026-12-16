"""Manifest checks and streamed downloads; installation remains owned by RAUC."""
from __future__ import annotations

import configparser
import hashlib
import json
import os
import re
import shutil
import tempfile
import threading
import uuid
from pathlib import Path
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.parse import unquote, urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from webkiosk.release_notes import _release_notes_file

BASE_URL = "https://d36dq8nl4w1wca.cloudfront.net/"
SD_MANIFEST_URL = BASE_URL + "manifest/manifest-sd.json"
PROFILE = Path("/etc/artemis/build-profile")
MANIFEST_URL = BASE_URL + "manifest/manifest.json"
ORIGIN_HOST = "artemis-os-standard-edition.s3.eu-north-1.amazonaws.com"
RESERVE_BYTES = 16 * 1024 * 1024


class OnlineUpdateError(RuntimeError):
    pass


class Cancelled(Exception):
    pass


def bundle_url(value: object) -> str:
    if not isinstance(value, str) or not value.strip() or any(ord(c) < 32 for c in value):
        raise OnlineUpdateError("The manifest has an invalid bundle URL.")
    url = urlsplit(urljoin(BASE_URL, value.strip()))
    if url.scheme != "https" or url.hostname not in {urlsplit(BASE_URL).hostname, ORIGIN_HOST} or url.username or url.password or url.port not in (None, 443) or url.query or url.fragment:
        raise OnlineUpdateError("The bundle must come from the Artemis update server.")
    path = unquote(url.path)
    if "\\" in path or any(part in {".", ".."} for part in path.split("/")) or not path.lower().endswith(".raucb"):
        raise OnlineUpdateError("The manifest must name an Artemis .raucb bundle.")
    return BASE_URL.rstrip("/") + url.path


class SameServerRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urlsplit(newurl)
        if target.scheme != "https" or target.netloc != urlsplit(BASE_URL).netloc:
            raise OnlineUpdateError("The update server redirected to an unexpected address.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def open_download(url: str):
    return build_opener(SameServerRedirects()).open(Request(url, headers={"User-Agent": "Artemis-Launchpad", "Accept-Encoding": "identity", "Cache-Control": "no-cache"}), timeout=20)


def installed_release_field(field: str) -> str:
    try:
        payload = json.loads(_release_notes_file().read_text(encoding="utf-8"))
        value = payload.get(field) if isinstance(payload, dict) else None
        return value.strip() if isinstance(value, str) else ""
    except (OSError, ValueError):
        return ""


def installed_version() -> str:
    return installed_release_field("version")


def installed_build_id() -> str:
    value = installed_release_field("build_id")
    return value if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:+-]{0,159}", value) else ""


def compatible() -> str:
    config = configparser.ConfigParser()
    config.read("/etc/rauc/system.conf")
    return config.get("system", "compatible", fallback="artemis-cm5")


def installed_profile() -> str:
    try:
        value = PROFILE.read_text()
        if value in ("standard\n", "sd-production\n") and not PROFILE.is_symlink() and PROFILE.stat().st_uid == 0:
            return value.strip()
    except OSError:
        pass
    raise OnlineUpdateError("Cannot determine the installed Artemis profile.")


def label_matches(version, profile):
    prefix = "sd" if profile == "sd-production" else "standard"
    return not version.lower().startswith("artemis_os_") or version.lower().startswith(f"artemis_os_{prefix}_")


def parse_manifest(payload: object) -> dict[str, Any]:
    if not isinstance(payload, dict) or payload.get("schema") != 1 or not isinstance(payload.get("bundle"), dict):
        raise OnlineUpdateError("The update manifest format is not supported.")
    version = payload.get("version")
    bundle = payload["bundle"]
    if not isinstance(version, str) or not version.strip() or len(version) > 160:
        raise OnlineUpdateError("The manifest has no valid release version.")
    build_id = payload.get("build_id")
    if not isinstance(build_id, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:+-]{0,159}", build_id):
        raise OnlineUpdateError("The manifest has no valid build_id. Please try again once the release metadata is updated.")
    if payload.get("compatible") != compatible():
        raise OnlineUpdateError("This release is not compatible with this Artemis.")
    profile = installed_profile()
    if payload.get("profile") != profile or not label_matches(version, profile):
        raise OnlineUpdateError("This release is for a different Artemis profile.")
    if version_number(version) is None:
        raise OnlineUpdateError("The manifest has an invalid release version.")
    size, digest = bundle.get("size"), bundle.get("sha256")
    if type(size) is not int or size <= 0 or not isinstance(digest, str) or not re.fullmatch(r"[a-fA-F0-9]{64}", digest):
        raise OnlineUpdateError("The manifest has no valid bundle size or SHA-256 checksum.")
    return {"version": version.strip(), "buildId": build_id, "url": bundle_url(bundle.get("url")), "size": size, "sha256": digest.lower(), "releasedAt": str(payload.get("released_at") or ""), "channel": str(payload.get("channel") or "")}


def version_number(label: str) -> tuple[int, ...] | None:
    match = re.fullmatch(r"(?:artemis_os_(?:standard|sd)_)?v?(\d+(?:\.\d+)*)(?:\.raucb)?", label, re.I)
    if not match:
        return None
    parts = [int(part) for part in match[1].split(".")]
    while len(parts) > 1 and parts[-1] == 0:
        parts.pop()
    return tuple(parts)


class OnlineUpdateManager:
    def __init__(self, *, on_finished: Callable[[], None], opener=open_download):
        self._lock = threading.RLock()
        self._cancel = threading.Event()
        self._opener = opener
        self._on_finished = on_finished
        self._state: dict[str, Any] = {"indicator": "unknown", "state": "idle", "active": False, "release": None, "currentVersion": installed_version(), "currentBuildId": installed_build_id(), "received": 0, "total": 0, "progress": None, "path": "", "cancelRequested": False, "message": "Check for an Artemis release."}

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {**self._state, "release": dict(self._state["release"]) if self._state["release"] else None}

    def _set(self, **values):
        with self._lock:
            self._state.update(values)

    def reconcile_saved_bundle(self, root: Path) -> None:
        with self._lock:
            if self._state["state"] == "ready" and not (root / self._state["path"]).is_file():
                self._set(
                    state="available", path="", received=0, progress=None,
                    message="Download the published update again to install it.",
                )

    def installed_bundle(self, filename: str) -> None:
        with self._lock:
            if self._state["state"] == "ready" and self._state["path"] == filename:
                self._set(state="up_to_date", indicator="current", path="", message="Update installed.")

    def check(self, *, only_if_idle: bool = False) -> dict[str, Any]:
        with self._lock:
            if only_if_idle and self._state["state"] != "idle":
                return self.snapshot()
            if self._state["active"]:
                raise OnlineUpdateError("An update check or download is already running.")
            self._cancel.clear()
            self._set(indicator="checking", state="checking", active=True, cancelRequested=False, release=None, path="", received=0, total=0, progress=None, message="Checking for updates…", currentVersion=installed_version(), currentBuildId=installed_build_id())
            threading.Thread(target=self._check, daemon=True, name="artemis-update-check").start()
            return self.snapshot()

    def _check(self):
        try:
            with self._opener(SD_MANIFEST_URL if installed_profile() == "sd-production" else MANIFEST_URL) as response:
                raw = response.read(1024 * 1024 + 1)
                if len(raw) > 1024 * 1024:
                    raise OnlineUpdateError("The update manifest is too large.")
            release = parse_manifest(json.loads(raw))
            if self._cancel.is_set():
                raise Cancelled()
            current_build_id = self._state["currentBuildId"]
            same = release["buildId"] == current_build_id
            local = version_number(self._state["currentVersion"])
            published = version_number(release["version"])
            if same:
                indicator = "current"
            elif local is None or not label_matches(self._state["currentVersion"], installed_profile()):
                raise OnlineUpdateError("Cannot compare the installed version. Check the release using USB.")
            else:
                indicator = "ahead" if local > published else "current" if local == published else "available"
            message = {"ahead": "Your installed version is newer than the published release.",
                       "current": "Artemis is up to date.", "available": "An Artemis release is available."}[indicator]
            state = {"ahead": "ahead", "current": "up_to_date"}.get(indicator, "available")
            self._set(indicator=indicator, state=state, release=release, total=release["size"], message=message)
        except Exception as exc:
            self._set(indicator="unknown")
            self._failure(exc)
        finally:
            self._set(active=False)

    def start(self, root: Path) -> dict[str, Any]:
        with self._lock:
            if self._state["active"]:
                raise OnlineUpdateError("An update check or download is already running.")
            release = self._state["release"]
            if not release or self._state["state"] in {"ahead", "up_to_date"}:
                raise OnlineUpdateError("Check for an available release first.")
            if not root.is_dir() or root.is_symlink():
                raise OnlineUpdateError("The Updates folder is not available locally.")
            # Recover only our unpublished fragments left by a process/power loss.
            # No .raucb file is ever removed or overwritten by the downloader.
            for fragment in root.glob(".wifi-update-*.part"):
                if fragment.is_file() and not fragment.is_symlink():
                    fragment.unlink()
            free = shutil.disk_usage(root).free
            if free < release["size"] + RESERVE_BYTES:
                raise OnlineUpdateError(f"Not enough space. The bundle needs {release['size'] / 1024**3:.2f} GB; {free / 1024**3:.2f} GB is free. Delete old bundles or use a larger transfer volume.")
            self._cancel.clear()
            self._set(state="downloading", active=True, cancelRequested=False, path="", received=0, total=release["size"], progress=0, message="Downloading update…")
            threading.Thread(target=self._download, args=(root, dict(release)), daemon=True, name="artemis-update-download").start()
            return self.snapshot()

    def cancel(self) -> dict[str, Any]:
        self._cancel.set()
        with self._lock:
            if self._state["active"]:
                self._set(cancelRequested=True, message="Cancelling…")
        return self.snapshot()

    def _failure(self, exc: Exception):
        if isinstance(exc, Cancelled) or self._cancel.is_set():
            self._set(state="cancelled", message="Download cancelled. You can try again.", path="")
        else:
            if isinstance(exc, HTTPError):
                message = f"The update server returned HTTP {exc.code}. Please try again later."
            elif isinstance(exc, (URLError, TimeoutError)):
                message = "Unable to reach the update server. Check Wi-Fi and try again."
            else:
                message = str(exc) or "Unable to download the update. Please try again."
            self._set(state="failed", message=message, path="")

    def _download(self, root: Path, release: dict[str, Any]):
        temporary: Path | None = None
        try:
            descriptor, name = tempfile.mkstemp(prefix=".wifi-update-", suffix=".part", dir=root)
            temporary = Path(name)
            digest, received = hashlib.sha256(), 0
            with os.fdopen(descriptor, "wb") as target, self._opener(release["url"]) as source:
                length = source.headers.get("Content-Length")
                if length is not None and int(length) != release["size"]:
                    raise OnlineUpdateError("The bundle size does not match the manifest. Check for updates again.")
                while True:
                    if self._cancel.is_set():
                        raise Cancelled()
                    block = source.read(256 * 1024)
                    if not block:
                        break
                    received += len(block)
                    if received > release["size"]:
                        raise OnlineUpdateError("The download is larger than the manifest describes.")
                    target.write(block)
                    digest.update(block)
                    self._set(received=received, progress=min(99, received * 100 / release["size"]))
                if received != release["size"] or digest.hexdigest() != release["sha256"]:
                    raise OnlineUpdateError("The download did not pass its size and checksum checks. Please download it again.")
                target.flush()
                os.fsync(target.fileno())
            if self._cancel.is_set():
                raise Cancelled()
            filename = f"artemis-{release['sha256'][:12]}-{uuid.uuid4().hex[:8]}.raucb"
            temporary.rename(root / filename)
            temporary = None
            self._set(state="ready", path=filename, progress=100, message="Download checked and ready to install.")
        except Exception as exc:
            self._failure(exc)
        finally:
            try:
                if temporary is not None:
                    temporary.unlink(missing_ok=True)
            finally:
                self._on_finished()
                self._set(active=False)
