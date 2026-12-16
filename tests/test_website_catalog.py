from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from webkiosk.website_catalog import (
    _process_uses_chromium_profile,
    _launchpad_browser_pids,
    _remove_stale_chromium_singletons,
    _configure_launchpad_preferences,
    CHROMIUM_KIOSK_FLAGS,
    audio_chromium_flags,
    WEBSITE_CATALOG,
    favorite_status,
    find_website,
    normalize_website_url,
    remove_favorite_website,
    save_favorite_website,
    website_catalog,
)


class ChromiumKioskSettingsTests(unittest.TestCase):
    def test_existing_profile_grants_audio_and_blocks_notifications(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            profile = Path(temporary)
            preferences = profile / "Default" / "Preferences"
            preferences.parent.mkdir()
            preferences.write_text(json.dumps({"profile": {
                "content_settings": {"exceptions": {
                    "media_stream_mic": {"https://example.com,*": {"setting": 2}},
                    "notifications": {"https://example.com,*": {"setting": 1}},
                }},
                "default_content_setting_values": {"media_stream_mic": 2, "notifications": 1},
            }}))
            _configure_launchpad_preferences(profile)
            result = json.loads(preferences.read_text())["profile"]
            self.assertEqual(result["content_settings"]["exceptions"]["media_stream_mic"]["https://example.com,*"]["setting"], 1)
            self.assertEqual(result["content_settings"]["exceptions"]["notifications"], {})
            self.assertEqual(result["default_content_setting_values"]["media_stream_mic"], 1)
            self.assertEqual(result["default_content_setting_values"]["notifications"], 2)

    def test_kiosk_suppresses_browser_prompts_and_accepts_media_by_default(self) -> None:
        self.assertIn("--disable-notifications", CHROMIUM_KIOSK_FLAGS)
        self.assertIn("--disable-pinch", CHROMIUM_KIOSK_FLAGS)
        self.assertTrue(any("ChromeWhatsNewUI" in flag for flag in CHROMIUM_KIOSK_FLAGS))
        with patch.dict(os.environ, {"LAUNCHPAD_CHROMIUM_FAKE_MEDIA_UI": "1"}):
            self.assertIn("--use-fake-ui-for-media-stream", audio_chromium_flags())


class ChromiumLivenessTests(unittest.TestCase):
    def test_browser_check_rejects_orphan_renderer_and_another_profile(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            proc = Path(temporary)
            process = proc / "123"
            process.mkdir()
            cmdline = process / "cmdline"
            profile = Path("/data/launchpad-profile")
            real_path = Path

            def path(value: str) -> Path:
                return proc if value == "/proc" else real_path(value)

            with patch("webkiosk.website_catalog.Path", side_effect=path):
                cmdline.write_bytes(b"/usr/lib/chromium/chromium\0--user-data-dir=/data/launchpad-profile-other\0")
                self.assertFalse(_process_uses_chromium_profile(profile, browser_only=True))
                cmdline.write_bytes(b"/usr/lib/chromium/chromium\0--user-data-dir=/data/launchpad-profile\0--type=renderer\0")
                self.assertFalse(_process_uses_chromium_profile(profile, browser_only=True))
                cmdline.write_bytes(b"/usr/lib/chromium/chromium\0--user-data-dir=/data/launchpad-profile\0")
                self.assertTrue(_process_uses_chromium_profile(profile, browser_only=True))

    def test_rewritten_process_title_preserves_live_profile_locks(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            proc = root / "proc"
            process = proc / "123"
            process.mkdir(parents=True)
            profile = root / "profile with spaces"
            profile.mkdir()
            lock = profile / "SingletonLock"
            lock.symlink_to("artemis-123")
            cmdline = process / "cmdline"
            real_path = Path

            def path(value: str) -> Path:
                return proc if value == "/proc" else real_path(value)

            with patch("webkiosk.website_catalog.Path", side_effect=path):
                cmdline.write_bytes(f"/usr/lib/chromium/chromium --kiosk --user-data-dir={profile} http://localhost/\0".encode())
                self.assertTrue(_process_uses_chromium_profile(profile, browser_only=True))
                self.assertEqual(_launchpad_browser_pids(profile), [123])
                _remove_stale_chromium_singletons(profile)
                self.assertTrue(lock.is_symlink())
                cmdline.write_bytes(f"/usr/lib/chromium/chromium --user-data-dir={profile}-other\0".encode())
                self.assertFalse(_process_uses_chromium_profile(profile))
                cmdline.write_bytes(f"/usr/lib/chromium/chromium --type=renderer --user-data-dir={profile}\0".encode())
                self.assertTrue(_process_uses_chromium_profile(profile))
                self.assertEqual(_launchpad_browser_pids(profile), [])
                cmdline.write_bytes(b"/usr/bin/python3\0")
                _remove_stale_chromium_singletons(profile)
                self.assertFalse(lock.is_symlink())


class FavoriteWebsiteCatalogTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.favorites_path = Path(self.temporary.name) / "favorite-websites.json"
        self.environment = patch.dict(
            os.environ,
            {"LAUNCHPAD_FAVORITE_WEBSITES_FILE": str(self.favorites_path)},
        )
        self.environment.start()

    def tearDown(self) -> None:
        self.environment.stop()
        self.temporary.cleanup()

    def test_saved_page_persists_and_joins_catalog(self) -> None:
        favorite, added = save_favorite_website(
            "HTTPS://Example.COM:443/guitar/lesson?part=2#solo",
            "  Example   Lesson  ",
        )

        self.assertTrue(added)
        self.assertEqual(favorite.url, "https://example.com/guitar/lesson?part=2")
        self.assertEqual(favorite.title, "Example Lesson")
        self.assertEqual(website_catalog()[-1], favorite)
        self.assertEqual(find_website(favorite.website_id), favorite)
        self.assertEqual(json.loads(self.favorites_path.read_text())["websites"][0]["url"], favorite.url)

        duplicate, added = save_favorite_website(favorite.url, "Changed title")
        self.assertFalse(added)
        self.assertEqual(duplicate, favorite)
        self.assertTrue(favorite_status(favorite.url)[0])

        removed, did_remove = remove_favorite_website("https://example.com/another/page")
        self.assertTrue(did_remove)
        self.assertEqual(removed, favorite)
        self.assertFalse(favorite_status(favorite.url)[0])
        self.assertEqual(json.loads(self.favorites_path.read_text())["websites"], [])

    def test_curated_page_is_already_available_without_duplicate(self) -> None:
        curated = WEBSITE_CATALOG[0]
        favorite, added = save_favorite_website(curated.url, curated.title)

        self.assertFalse(added)
        self.assertEqual(favorite, curated)
        self.assertFalse(self.favorites_path.exists())
        self.assertTrue(favorite_status(f"{curated.url.rstrip('/')}/another/page?view=full")[0])

        removed, did_remove = remove_favorite_website(curated.url)
        self.assertFalse(did_remove)
        self.assertEqual(removed, curated)

    def test_only_one_catalog_tile_is_allowed_per_site(self) -> None:
        favorite, added = save_favorite_website("https://example.com/first", "First")
        self.assertTrue(added)

        duplicate, added = save_favorite_website("http://example.com/second?part=2", "Second")
        self.assertFalse(added)
        self.assertEqual(duplicate, favorite)
        self.assertEqual(website_catalog().count(favorite), 1)

    def test_rejects_non_web_and_local_launchpad_urls(self) -> None:
        for url in ("javascript:alert(1)", "file:///tmp/page", "http://127.0.0.1:8764/"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                normalize_website_url(url)


if __name__ == "__main__":
    unittest.main()
