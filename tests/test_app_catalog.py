from __future__ import annotations

import os
import tempfile
from pathlib import Path
import unittest
from unittest import mock

from webkiosk.app_catalog import APP_BY_ID, _catalog_release, installed_app_specs, visible_app_catalog
from webkiosk.process_runner import launch_application
from webkiosk.website_catalog import WEBSITE_CATALOG


class CatalogReleaseTests(unittest.TestCase):
    def test_checkout_versions_take_precedence_over_installed_snapshot(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, "RELEASE_NOTES.md").write_text(
                "# Version Number\nArtemis-OS 2.0.0\nHouston Armstrong 3.0\n"
                "Launchpad 4.0\n# Changes\n- Example.\n", encoding="utf-8")
            with mock.patch.dict(os.environ, {"ARTEMIS_REPO_ROOT": directory}), \
                    mock.patch("webkiosk.app_catalog.load_release_notes", return_value={
                        "houstonVersion": "Old", "launchpadVersion": "Old"}):
                release = _catalog_release()
        self.assertEqual(release["houstonVersion"], "Armstrong 3.0")
        self.assertEqual(release["launchpadVersion"], "4.0")

    def test_installed_snapshot_is_used_without_a_document(self) -> None:
        snapshot = {"houstonVersion": "Armstrong 3.0", "launchpadVersion": "4.0"}
        with tempfile.TemporaryDirectory() as directory, \
                mock.patch.dict(os.environ, {"ARTEMIS_REPO_ROOT": directory}), \
                mock.patch("webkiosk.app_catalog.load_release_notes", return_value=snapshot):
            self.assertEqual(_catalog_release(), snapshot)


class ManagedAudioCatalogTests(unittest.TestCase):
    def test_terminal_is_visible_only_for_the_development_account(self) -> None:
        with mock.patch('webkiosk.app_catalog.terminal_available', return_value=True):
            self.assertIn('terminal', {app.app_id for app in installed_app_specs()})
        with mock.patch('webkiosk.app_catalog.terminal_available', return_value=False):
            self.assertNotIn('terminal', {app.app_id for app in visible_app_catalog()})

    def test_groovebox_is_not_launchable(self) -> None:
        app_ids = {app.app_id for app in visible_app_catalog()}

        self.assertNotIn("groovebox", app_ids)

    def test_beta_catalog_excludes_steam_apps(self) -> None:
        app_ids = {app.app_id for app in visible_app_catalog()}

        self.assertNotIn("steam", app_ids)
        self.assertNotIn("steam-link", app_ids)

    def test_beta_website_catalog_replaces_removed_sites_with_google(self) -> None:
        website_ids = {website.website_id for website in WEBSITE_CATALOG}

        self.assertEqual(website_ids, {"tone-3000", "ultimate-guitar", "trinity-labs", "google"})

    def test_managed_profile_hides_and_refuses_standalone_guitarix(self) -> None:
        guitarix = APP_BY_ID["guitarix"]
        with mock.patch.dict(os.environ, {"ARTEMIS_GUITARIX_SERVICE_MANAGED": "1"}, clear=False):
            self.assertNotIn("guitarix", {app.app_id for app in visible_app_catalog()})
            self.assertNotIn("guitarix", {app.app_id for app in installed_app_specs()})
            with mock.patch(
                "webkiosk.process_runner.subprocess.Popen",
                side_effect=AssertionError("managed Guitarix must never be spawned"),
            ):
                ok, message = launch_application(guitarix)

        self.assertFalse(ok)
        self.assertIn("managed VL1/VL2", message)

    def test_unmanaged_development_profile_retains_guitarix_entry(self) -> None:
        with mock.patch.dict(os.environ, {"ARTEMIS_GUITARIX_SERVICE_MANAGED": "0"}, clear=False):
            self.assertIn("guitarix", {app.app_id for app in visible_app_catalog()})


if __name__ == "__main__":
    unittest.main()
