from __future__ import annotations

import hashlib
import json
import os
import re
import signal
import shutil
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

try:
    from webkiosk.browser_extension import prepare_kiosk_extension
    from webkiosk.data_paths import (
        browser_download_root,
        chromium_profile_dir,
        ensure_houston_user_dirs,
        favorite_websites_file,
    )
except ModuleNotFoundError:
    from browser_extension import prepare_kiosk_extension
    from data_paths import (
        browser_download_root,
        chromium_profile_dir,
        ensure_houston_user_dirs,
        favorite_websites_file,
    )


MOBILE_USER_AGENT = (
    "Mozilla/5.0 (Linux; Android 13; Pixel 7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36"
)

CHROMIUM_CANDIDATES = ("chromium", "chromium-browser", "google-chrome", "google-chrome-stable")
KIOSK_DISMISS_EXTENSION_DIR = Path(os.getenv("LAUNCHPAD_EXTENSION_DIR") or Path(__file__).resolve().parent / "dismiss_extension")
DEFAULT_LAUNCHPAD_URL = "http://127.0.0.1:8764/"
CHROMIUM_KIOSK_FLAGS = (
    "--kiosk",
    "--no-first-run",
    "--disable-infobars",
    "--noerrdialogs",
    "--disable-translate",
    "--disable-features=TranslateUI,AudioServiceSandbox,ChromeWhatsNewUI,WebRtcPipeWireCamera",
    "--disable-notifications",
    # The kiosk exposes one deterministic tab-zoom control. Chromium's native
    # pinch page scale is a second, unobservable zoom layer: getZoom() still
    # reports 200% after a pinch and some Wayland builds crash in that path.
    "--disable-pinch",
    "--force-device-scale-factor=1",
    "--high-dpi-support=1",
    "--password-store=basic",
)
MIC_PERMISSION_PATTERNS = (
    "https://www.tone3000.com,*",
    "https://www.tone3000.com:443,*",
    "https://tone3000.com,*",
    "https://tone3000.com:443,*",
    "https://[*.]tone3000.com,*",
    "https://[*.]tone3000.com:443,*",
)


def wayland_chromium_flags() -> tuple[str, ...]:
    if not os.getenv("WAYLAND_DISPLAY"):
        return ()
    return (
        "--ozone-platform=wayland",
        "--enable-features=UseOzonePlatform",
    )


def audio_chromium_flags() -> tuple[str, ...]:
    flags: list[str] = []
    output = os.getenv("LAUNCHPAD_CHROMIUM_ALSA_OUTPUT_DEVICE", "launchpad_browser").strip()
    if output and output.lower() not in {"0", "false", "no", "off"}:
        flags.append(f"--alsa-output-device={output}")
    capture = os.getenv("LAUNCHPAD_CHROMIUM_ALSA_INPUT_DEVICE", "launchpad_browser").strip()
    if capture and capture.lower() not in {"0", "false", "no", "off"}:
        flags.append(f"--alsa-input-device={capture}")
    if os.getenv("LAUNCHPAD_CHROMIUM_AUTO_ACCEPT_MEDIA", "0").strip().lower() not in {"0", "false", "no", "off"}:
        flags.append("--auto-accept-camera-and-microphone-capture")
    if os.getenv("LAUNCHPAD_CHROMIUM_FAKE_MEDIA_UI", "1").strip().lower() not in {"0", "false", "no", "off"}:
        flags.append("--use-fake-ui-for-media-stream")
    return tuple(flags)


def chromium_audio_wrapper() -> tuple[str, ...]:
    enabled = os.getenv("LAUNCHPAD_CHROMIUM_APULSE", "1").strip().lower() not in {"0", "false", "no", "off"}
    if not enabled:
        return ()
    apulse_bin = os.getenv("LAUNCHPAD_APULSE_BIN", "apulse").strip() or "apulse"
    resolved = shutil.which(apulse_bin)
    return (resolved,) if resolved else ()


# website_id must not contain spaces

@dataclass(frozen=True)
class WebsiteSpec:
    website_id: str
    title: str
    description: str
    url: str
    icon_letter: str
    icon_primary: str
    icon_accent: str


WEBSITE_CATALOG: tuple[WebsiteSpec, ...] = (
    WebsiteSpec(
        website_id="tone-3000",
        title="Tone 3000",
        description="NAM finder.",
        url="https://www.tone3000.com/",
        icon_letter="T",
        icon_primary="#000000",
        icon_accent="#FFFFFF",
    ),
    WebsiteSpec(
        website_id="ultimate-guitar",
        title="Ultimate Guitar",
        description="Tabs, chords, and song references.",
        url="https://www.ultimate-guitar.com",
        icon_letter="U",
        icon_primary="#231f20",
        icon_accent="#ffb000",
    ),
    WebsiteSpec(
	website_id="trinity-labs",
	title="Trinity Labs",
	description="Creators of the Artemis",
	url="https://www.trinity-labs.co.uk/",
	icon_letter="T",
	icon_primary="#1f1f1f",
	icon_accent="1e1e1e",
    ),
    WebsiteSpec(
        website_id="google",
        title="Google",
        description="Search the web and browse to any site.",
        url="https://www.google.com/",
        icon_letter="G",
        icon_primary="#202124",
        icon_accent="#8ab4f8",
    ),
)

ALLOWED_DOMAINS = [website.url for website in WEBSITE_CATALOG]
_FAVORITES_LOCK = threading.RLock()
_FAVORITE_ICON_COLORS = (
    ("#172554", "#93c5fd"),
    ("#3b0a45", "#f0abfc"),
    ("#052e2b", "#5eead4"),
    ("#431407", "#fdba74"),
    ("#27272a", "#e4e4e7"),
)


def normalize_website_url(value: object) -> str:
    raw = str(value or "").strip()
    if len(raw) > 4096:
        raise ValueError("Website URL is too long.")
    parsed = urlsplit(raw)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
        raise ValueError("Only HTTP and HTTPS website URLs can be saved.")
    if parsed.username or parsed.password:
        raise ValueError("Website URLs containing credentials cannot be saved.")
    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError("Website URL contains an invalid port.") from exc
    hostname = parsed.hostname.lower().rstrip(".")
    if hostname in {"localhost", "127.0.0.1", "::1"}:
        raise ValueError("Launchpad pages cannot be saved as website favorites.")
    default_port = (
        (parsed.scheme.lower() == "http" and port == 80)
        or (parsed.scheme.lower() == "https" and port == 443)
    )
    netloc = f"[{hostname}]" if ":" in hostname else hostname
    if port is not None and not default_port:
        netloc = f"{netloc}:{port}"
    path = parsed.path or "/"
    return urlunsplit((parsed.scheme.lower(), netloc, path, parsed.query, ""))


def _website_site_key(value: object) -> tuple[str, int | None]:
    """Return the stable identity used for one tile in the Websites catalog."""
    normalized = normalize_website_url(value)
    parsed = urlsplit(normalized)
    return parsed.hostname or "", parsed.port


def _clean_favorite_title(value: object, url: str) -> str:
    title = " ".join(str(value or "").split())[:120]
    if title:
        return title
    return urlsplit(url).hostname or "Saved Website"


def _favorite_from_payload(payload: object) -> WebsiteSpec | None:
    if not isinstance(payload, dict):
        return None
    try:
        url = normalize_website_url(payload.get("url"))
    except ValueError:
        return None
    title = _clean_favorite_title(payload.get("title"), url)
    digest = hashlib.sha256(url.encode("utf-8")).hexdigest()
    primary, accent = _FAVORITE_ICON_COLORS[
        int(digest[:2], 16) % len(_FAVORITE_ICON_COLORS)
    ]
    return WebsiteSpec(
        website_id=f"favorite-{digest[:12]}",
        title=title,
        description="Saved from Webkiosk.",
        url=url,
        icon_letter=title[0].upper(),
        icon_primary=primary,
        icon_accent=accent,
    )


def load_favorite_websites() -> tuple[WebsiteSpec, ...]:
    with _FAVORITES_LOCK:
        try:
            payload = json.loads(favorite_websites_file().read_text(encoding="utf-8"))
        except Exception:
            return ()
    items = payload.get("websites") if isinstance(payload, dict) else payload
    if not isinstance(items, list):
        return ()
    favorites: list[WebsiteSpec] = []
    seen_sites = {_website_site_key(website.url) for website in WEBSITE_CATALOG}
    for item in items[:100]:
        favorite = _favorite_from_payload(item)
        if favorite is None or _website_site_key(favorite.url) in seen_sites:
            continue
        seen_sites.add(_website_site_key(favorite.url))
        favorites.append(favorite)
    return tuple(favorites)


def website_catalog() -> tuple[WebsiteSpec, ...]:
    return (*WEBSITE_CATALOG, *load_favorite_websites())


def find_website(website_id: str) -> WebsiteSpec | None:
    return next((website for website in website_catalog() if website.website_id == website_id), None)


def favorite_status(url: object) -> tuple[bool, WebsiteSpec | None]:
    site_key = _website_site_key(url)
    website = next(
        (item for item in website_catalog() if _website_site_key(item.url) == site_key),
        None,
    )
    return website is not None, website


def save_favorite_website(url: object, title: object) -> tuple[WebsiteSpec, bool]:
    normalized = normalize_website_url(url)
    site_key = _website_site_key(normalized)
    existing = next(
        (item for item in website_catalog() if _website_site_key(item.url) == site_key),
        None,
    )
    if existing is not None:
        return existing, False

    favorite = _favorite_from_payload({"url": normalized, "title": title})
    if favorite is None:
        raise ValueError("Unable to save this website.")
    with _FAVORITES_LOCK:
        favorites = list(load_favorite_websites())
        existing = next((item for item in favorites if _website_site_key(item.url) == site_key), None)
        if existing is not None:
            return existing, False
        if len(favorites) >= 100:
            raise ValueError("The Websites list has reached its 100-page favorite limit.")
        favorites.append(favorite)
        path = favorite_websites_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = path.with_name(f"{path.name}.tmp")
        tmp_path.write_text(
            json.dumps(
                {"websites": [{"url": item.url, "title": item.title} for item in favorites]},
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        tmp_path.replace(path)
    return favorite, True


def remove_favorite_website(url: object) -> tuple[WebsiteSpec | None, bool]:
    site_key = _website_site_key(url)
    curated = next(
        (item for item in WEBSITE_CATALOG if _website_site_key(item.url) == site_key),
        None,
    )
    if curated is not None:
        return curated, False

    with _FAVORITES_LOCK:
        favorites = list(load_favorite_websites())
        removed = next(
            (item for item in favorites if _website_site_key(item.url) == site_key),
            None,
        )
        if removed is None:
            return None, False
        remaining = [
            item for item in favorites if _website_site_key(item.url) != site_key
        ]
        path = favorite_websites_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = path.with_name(f"{path.name}.tmp")
        tmp_path.write_text(
            json.dumps(
                {"websites": [{"url": item.url, "title": item.title} for item in remaining]},
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        tmp_path.replace(path)
    return removed, True


def resolve_chromium() -> str | None:
    for candidate in CHROMIUM_CANDIDATES:
        resolved = shutil.which(candidate)
        if resolved is not None:
            return resolved
    return None


def build_kiosk_command(chromium_bin: str, url: str) -> list[str]:
    extension_path = str(prepare_kiosk_extension(KIOSK_DISMISS_EXTENSION_DIR, chromium_profile_dir().expanduser()))
    return [
        *chromium_audio_wrapper(),
        chromium_bin,
        *CHROMIUM_KIOSK_FLAGS,
        *wayland_chromium_flags(),
        *audio_chromium_flags(),
        f"--disable-extensions-except={extension_path}",
        f"--load-extension={extension_path}",
        f"--user-agent={MOBILE_USER_AGENT}",
        url,
    ]


def _chromium_process_matches(raw: bytes, profile_dir: Path, *, browser_only: bool = False) -> bool:
    # Chromium can rewrite argv as a single process-title string on Linux.
    args = raw.decode("utf-8", errors="replace").rstrip("\0").split("\0")
    if not args or not args[0]:
        return False
    flattened = len(args) == 1
    executable = args[0].split(" ", 1)[0] if flattened else args[0]
    if Path(executable).name not in {*CHROMIUM_CANDIDATES, "chrome"}:
        return False
    profile_arg = f"--user-data-dir={profile_dir}"
    if flattened:
        matches = re.search(r"(?:^|\s)" + re.escape(profile_arg) + r"(?=\s|$)", args[0]) is not None
        child = re.search(r"(?:^|\s)--type=", args[0]) is not None
    else:
        matches = profile_arg in args
        child = any(arg.startswith("--type=") for arg in args)
    return matches and not (browser_only and child)


def _process_uses_chromium_profile(profile_dir: Path, *, browser_only: bool = False) -> bool:
    proc_dir = Path("/proc")
    if not proc_dir.exists():
        return False
    for pid_dir in proc_dir.iterdir():
        if not pid_dir.name.isdigit():
            continue
        try:
            raw = (pid_dir / "cmdline").read_bytes()
        except OSError:
            continue
        if _chromium_process_matches(raw, profile_dir, browser_only=browser_only):
            return True
    return False


def launchpad_browser_running() -> bool:
    """Check the actual browser when Chromium reused an existing profile."""
    return _process_uses_chromium_profile(chromium_profile_dir().expanduser(), browser_only=True)


def _launchpad_browser_pids(profile_dir: Path | None = None) -> list[int]:
    """Return only top-level Chromium processes that own Launchpad's profile."""

    profile_dir = (profile_dir or chromium_profile_dir()).expanduser()
    pids: list[int] = []
    proc_dir = Path("/proc")
    if not proc_dir.exists():
        return pids
    for pid_dir in proc_dir.iterdir():
        if not pid_dir.name.isdigit():
            continue
        try:
            raw = (pid_dir / "cmdline").read_bytes()
        except OSError:
            continue
        if _chromium_process_matches(raw, profile_dir, browser_only=True):
            pids.append(int(pid_dir.name))
    return pids


def terminate_launchpad_browser(*, grace_seconds: float = 1.5) -> list[int]:
    """Terminate the exact browser profile, including a reused kiosk process."""

    pids = _launchpad_browser_pids()
    for pid in pids:
        try:
            os.kill(pid, signal.SIGTERM)
        except (OSError, ProcessLookupError):
            continue

    deadline = time.monotonic() + max(0.0, grace_seconds)
    remaining = list(pids)
    while remaining and time.monotonic() < deadline:
        alive: list[int] = []
        for pid in remaining:
            try:
                os.kill(pid, 0)
            except (OSError, ProcessLookupError):
                continue
            alive.append(pid)
        remaining = alive
        if remaining:
            time.sleep(0.05)

    for pid in remaining:
        try:
            os.kill(pid, signal.SIGKILL)
        except (OSError, ProcessLookupError):
            continue
    return pids


def _remove_stale_chromium_singletons(profile_dir: Path) -> None:
    if _process_uses_chromium_profile(profile_dir):
        return
    for name in ("SingletonCookie", "SingletonLock", "SingletonSocket"):
        try:
            (profile_dir / name).unlink()
        except FileNotFoundError:
            pass
        except OSError:
            pass


def _configure_launchpad_preferences(profile_dir: Path) -> None:
    preferences_path = profile_dir / "Default" / "Preferences"
    preferences_path.parent.mkdir(parents=True, exist_ok=True)

    try:
        preferences = json.loads(preferences_path.read_text(encoding="utf-8"))
    except Exception:
        preferences = {}
    if not isinstance(preferences, dict):
        preferences = {}

    changed = False

    browser = preferences.get("browser")
    if isinstance(browser, dict):
        if browser.pop("default_zoom_level", None) is not None:
            changed = True

    partition = preferences.get("partition")
    if isinstance(partition, dict):
        per_host_zoom_levels = partition.get("per_host_zoom_levels")
        if isinstance(per_host_zoom_levels, dict) and per_host_zoom_levels:
            partition["per_host_zoom_levels"] = {}
            changed = True

    profile = preferences.get("profile")
    if isinstance(profile, dict):
        content_settings = profile.get("content_settings")
        if isinstance(content_settings, dict):
            exceptions = content_settings.get("exceptions")
            if isinstance(exceptions, dict):
                zoom_levels = exceptions.get("zoom_levels")
                if isinstance(zoom_levels, dict) and zoom_levels:
                    exceptions["zoom_levels"] = {}
                    changed = True

    download = preferences.get("download")
    if not isinstance(download, dict):
        download = {}
        preferences["download"] = download
        changed = True
    download_root = str(browser_download_root().resolve())
    desired_download_values = {
        "default_directory": download_root,
        "directory_upgrade": True,
        "prompt_for_download": False,
    }
    for key, value in desired_download_values.items():
        if download.get(key) != value:
            download[key] = value
            changed = True

    profile = preferences.get("profile")
    if not isinstance(profile, dict):
        profile = {}
        preferences["profile"] = profile
        changed = True
    content_settings = profile.setdefault("content_settings", {})
    if isinstance(content_settings, dict):
        exceptions = content_settings.setdefault("exceptions", {})
        if isinstance(exceptions, dict):
            auto_downloads = exceptions.setdefault("automatic_downloads", {})
            if isinstance(auto_downloads, dict):
                for origin in ("https://www.tone3000.com,*", "https://tone3000.com,*"):
                    desired = {"setting": 1}
                    if auto_downloads.get(origin) != desired:
                        auto_downloads[origin] = desired
                        changed = True

            media_stream_mic = exceptions.setdefault("media_stream_mic", {})
            if isinstance(media_stream_mic, dict):
                for origin in tuple(media_stream_mic.keys()):
                    if media_stream_mic.get(origin) != {"setting": 1}:
                        media_stream_mic[origin] = {"setting": 1}
                        changed = True
                for origin in MIC_PERMISSION_PATTERNS:
                    desired = {"setting": 1}
                    if media_stream_mic.get(origin) != desired:
                        media_stream_mic[origin] = desired
                        changed = True

            notifications = exceptions.get("notifications")
            if isinstance(notifications, dict) and notifications:
                exceptions["notifications"] = {}
                changed = True

    default_content_settings = profile.setdefault("default_content_setting_values", {})
    if isinstance(default_content_settings, dict):
        if default_content_settings.get("media_stream_mic") != 1:
            default_content_settings["media_stream_mic"] = 1
            changed = True
        if default_content_settings.get("notifications") != 2:
            default_content_settings["notifications"] = 2
            changed = True

    if not changed:
        return

    try:
        preferences_path.write_text(
            json.dumps(preferences, separators=(",", ":")),
            encoding="utf-8",
        )
    except Exception:
        return


def build_launchpad_kiosk_command(chromium_bin: str, url: str = DEFAULT_LAUNCHPAD_URL) -> list[str]:
    ensure_houston_user_dirs()
    profile_dir = chromium_profile_dir().expanduser()
    profile_dir.mkdir(parents=True, exist_ok=True)
    _remove_stale_chromium_singletons(profile_dir)
    _configure_launchpad_preferences(profile_dir)
    extension_path = str(prepare_kiosk_extension(KIOSK_DISMISS_EXTENSION_DIR, profile_dir))
    # Always supply the full kiosk configuration. Surviving renderer/zygote
    # processes can still reference this profile after the browser has exited,
    # and even a live browser can exit between detection and Popen.
    return [
        *chromium_audio_wrapper(),
        chromium_bin,
        *CHROMIUM_KIOSK_FLAGS,
        *wayland_chromium_flags(),
        *audio_chromium_flags(),
        f"--user-data-dir={profile_dir}",
        f"--disable-extensions-except={extension_path}",
        f"--load-extension={extension_path}",
        f"--user-agent={MOBILE_USER_AGENT}",
        "--autoplay-policy=no-user-gesture-required",
        # Ensure the requested URL owns the kiosk window.
        "--new-window",
        url,
    ]
