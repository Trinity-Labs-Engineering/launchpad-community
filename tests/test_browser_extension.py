from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from webkiosk.browser_extension import prepare_kiosk_extension


class BrowserExtensionTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.source = self.root / "source"
        self.profile = self.root / "profile"
        self.source.mkdir()
        (self.source / "manifest.json").write_text(json.dumps({
            "manifest_version": 3, "version": "1.0", "name": "Fixture",
            "background": {"service_worker": "background.js"},
        }))
        (self.source / "background.js").write_text("const revision = 'old';")
        (self.source / "content.js").write_text("const toolbar = 'old';")

    def prepare(self):
        runtime = prepare_kiosk_extension(self.source, self.profile)
        manifest = json.loads((runtime / "manifest.json").read_text())
        return runtime, runtime / manifest["background"]["service_worker"]

    def test_blocked_extension_directory_repairs_once_across_restarts(self):
        self.profile.mkdir()
        obstruction = self.profile / "LaunchpadExtension"
        obstruction.write_bytes(b"unexpected file")
        cookies = self.profile / "Default" / "Cookies"
        cookies.parent.mkdir()
        cookies.write_bytes(b"website sign-ins")
        runtime, worker = self.prepare()
        self.assertEqual(runtime, obstruction)
        self.assertTrue(worker.is_file())
        self.assertEqual(self.prepare(), (runtime, worker))
        saved, = self.profile.glob(".launchpad-extension-backup-*/LaunchpadExtension")
        self.assertEqual(saved.read_bytes(), b"unexpected file")
        self.assertEqual(cookies.read_bytes(), b"website sign-ins")

    def test_linked_extension_does_not_write_to_target(self):
        self.profile.mkdir()
        outside = self.root / "outside"
        outside.mkdir()
        (self.profile / "LaunchpadExtension").symlink_to(outside)
        runtime, worker = self.prepare()
        self.assertFalse(runtime.is_symlink())
        self.assertTrue(worker.is_file())
        self.assertEqual(list(outside.iterdir()), [])

    def test_conflicting_asset_directory_is_preserved(self):
        runtime, worker = self.prepare()
        worker.unlink()
        worker.mkdir()
        (worker / "keep").write_bytes(b"original")
        self.assertEqual(self.prepare(), (runtime, worker))
        self.assertTrue(worker.is_file())
        saved, = runtime.glob(".launchpad-extension-backup-*/*/keep")
        self.assertEqual(saved.read_bytes(), b"original")

    def test_background_update_changes_script_url_without_changing_extension_path(self):
        runtime, original_worker = self.prepare()
        original_manifest = json.loads((runtime / "manifest.json").read_text())
        (self.source / "background.js").write_text("const revision = 'new';")
        updated_runtime, updated_worker = self.prepare()
        self.assertEqual(runtime, updated_runtime)
        self.assertNotEqual(original_worker, updated_worker)
        updated_manifest = json.loads((runtime / "manifest.json").read_text())
        self.assertNotEqual(original_manifest['version'], updated_manifest['version'])
        self.assertEqual(updated_manifest['version_name'], '1.0')
        self.assertEqual(updated_worker.read_text(), "const revision = 'new';")
        # Leave a currently running worker's script available until restart.
        self.assertTrue(original_worker.is_file())

    def test_identical_assets_do_not_rewrite_the_manifest_or_worker(self):
        runtime, worker = self.prepare()
        before = (worker.stat().st_mtime_ns, (runtime / "manifest.json").stat().st_mtime_ns)
        self.assertEqual(self.prepare(), (runtime, worker))
        self.assertEqual(before, (worker.stat().st_mtime_ns, (runtime / "manifest.json").stat().st_mtime_ns))

    def test_content_script_update_also_changes_worker_revision(self):
        _, original_worker = self.prepare()
        (self.source / "content.js").write_text("const toolbar = 'new';")
        runtime, updated_worker = self.prepare()
        self.assertNotEqual(original_worker, updated_worker)
        self.assertEqual((runtime / "content.js").read_text(), "const toolbar = 'new';")

    def test_browser_profile_and_packaged_sources_are_preserved(self):
        default = self.profile / "Default"
        default.mkdir(parents=True)
        cookies = default / "Cookies"
        cookies.write_bytes(b"website sign-ins")
        original_manifest = (self.source / "manifest.json").read_bytes()
        self.prepare()
        self.assertEqual(cookies.read_bytes(), b"website sign-ins")
        self.assertEqual((self.source / "manifest.json").read_bytes(), original_manifest)
        self.assertEqual(sorted(p.name for p in self.source.iterdir()), ['background.js', 'content.js', 'manifest.json'])


if __name__ == "__main__":
    unittest.main()
