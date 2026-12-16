"""Open a venue sign-in window over the current Artemis application."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading

from webkiosk.website_catalog import KIOSK_DISMISS_EXTENSION_DIR, resolve_chromium, wayland_chromium_flags


# A plain HTTP navigation lets the access point redirect the browser to its
# own login page, including portals hosted at a private address.
PORTAL_START_URL = "http://neverssl.com/"


def open_wifi_portal() -> tuple[bool, str]:
    chromium = resolve_chromium()
    if not chromium:
        return False, "WebKiosk needs Chromium to open Wi-Fi sign-in."

    # Keep the browser's own close control available on redirects, certificate
    # warnings and network error pages. Closing it reveals the originating app.
    # Only load the WebKiosk keyboard: ordinary website controls also manage
    # audio routing and switch the device back to Launchpad on dismissal.
    try:
        profile = tempfile.TemporaryDirectory(prefix="artemis-wifi-sign-in-")
    except OSError as exc:
        return False, f"Unable to create the Wi-Fi sign-in profile: {exc}"
    try:
        extension = Path(profile.name) / "keyboard"
        extension.mkdir()
        for asset in ("onscreen-keyboard.js", "onscreen-keyboard.css"):
            shutil.copyfile(KIOSK_DISMISS_EXTENSION_DIR / asset, extension / asset)
        manifest = {
            "manifest_version": 3,
            "name": "Artemis Wi-Fi sign-in keyboard",
            "version": "1.0",
            "content_scripts": [{
                "matches": ["http://*/*", "https://*/*"],
                "js": ["onscreen-keyboard.js"],
                "css": ["onscreen-keyboard.css"],
                "all_frames": True,
                "match_about_blank": True,
                "run_at": "document_start",
            }],
        }
        (extension / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        process = subprocess.Popen([
            chromium, *wayland_chromium_flags(), "--no-first-run", "--no-default-browser-check",
            "--disable-background-mode", "--start-maximized", "--disable-features=HttpsUpgrades",
            f"--user-data-dir={profile.name}", f"--load-extension={extension}",
            f"--app={PORTAL_START_URL}",
        ], start_new_session=True)
    except OSError as exc:
        profile.cleanup()
        return False, f"Unable to open Wi-Fi sign-in: {exc}"

    def wait_for_close() -> None:
        try:
            process.wait()
        finally:
            profile.cleanup()

    try:
        code = process.wait(timeout=0.25)
    except subprocess.TimeoutExpired:
        threading.Thread(target=wait_for_close, daemon=True).start()
        return True, "Close the sign-in window to return to Wi-Fi settings."
    profile.cleanup()
    return False, f"Wi-Fi sign-in closed during startup (exit {code})."
