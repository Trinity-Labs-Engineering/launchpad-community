from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
import zipfile

from webkiosk.asset_provenance import asset_manifest_lock, provenance_path
from webkiosk import download_routing
from webkiosk.file_manager import RestrictedFileManager, FileManagerConflict


class DownloadProvenanceTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.data = self.root / "data"
        self.user = self.root / "user"
        self.downloads = self.user / "Downloads"
        self.inbox = self.downloads / "tone3000-web"
        self.imports = self.user / "Imports"
        self.inbox.mkdir(parents=True)
        self.environment = patch.dict(os.environ, {
            "HOUSTON_DATA_DIR": str(self.data),
            "LAUNCHPAD_HOUSTON_DATA_DIR": str(self.data),
            "LAUNCHPAD_USER_FILES_ROOT": str(self.user),
            "LAUNCHPAD_USER_DOWNLOADS_DIR": str(self.downloads),
            "LAUNCHPAD_HOUSTON_DOWNLOADS_DIR": str(self.data / "Downloads"),
            "LAUNCHPAD_USER_IMPORTS_DIR": str(self.imports),
            "LAUNCHPAD_BROWSER_DOWNLOAD_ROOT": str(self.user),
        })
        self.environment.start()
        self.addCleanup(self.environment.stop)
        self.manager = RestrictedFileManager()

    def assertProvenance(self, path):
        self.assertEqual(json.loads(provenance_path(path).read_text()),
                         {"version": 1, "source": "t3k", "origin": "webkiosk"})


    def test_zip_provenance_follows_every_asset_and_uniquified_name(self):
        for relative in ("NAM/pack", "IR"):
            (self.imports / relative).mkdir(parents=True)
        (self.imports / "IR/cab.wav").write_bytes(b"old audio")
        archive = self.inbox / "pack.zip"
        with zipfile.ZipFile(archive, "w") as bundle:
            bundle.writestr("one/amp.nam", b"model one")
            bundle.writestr("two/amp.nam", b"model two")
            bundle.writestr("cabs/cab.wav", b"audio")
            bundle.writestr("../../bad.nam", b"unsafe")
            bundle.writestr("one/amp.nam.provenance.json", '{"source":"other"}')
        self.assertEqual(download_routing.normalize_downloads_once(min_age_seconds=0), 3)
        self.assertFalse(archive.exists())
        for relative in ("NAM/pack (1)/amp.nam", "NAM/pack (1)/amp (1).nam", "IR/cab (1).wav"):
            self.assertProvenance(self.imports / relative)
        for kind, expected_files in (("NAM", {"pack (1)/amp.nam", "pack (1)/amp (1).nam"}),
                                     ("IR", {"cab (1).wav"})):
            collection = json.loads((self.imports / kind / "manifest.json").read_text())["collections"][0]
            self.assertEqual(collection["sourceArchive"], "pack.zip")
            self.assertEqual(set(collection["files"]), expected_files)
        self.assertEqual((self.imports / "IR/cab.wav").read_bytes(), b"old audio")
        self.assertFalse((self.root / "bad.nam").exists())

    def test_generic_zip_is_not_rebranded_by_name_or_inner_metadata(self):
        archive = self.downloads / "tone3000.zip"
        with zipfile.ZipFile(archive, "w") as bundle:
            bundle.writestr("amp.nam", b"model")
            bundle.writestr("amp.nam.provenance.json", '{"source":"t3k"}')
        self.assertEqual(download_routing.normalize_downloads_once(min_age_seconds=0), 1)
        self.assertFalse(provenance_path(self.imports / "NAM/tone3000/amp.nam").exists())

    def test_unsupported_zip_does_not_stop_later_downloads(self):
        archive = self.inbox / "unsupported.zip"
        with zipfile.ZipFile(archive, "w") as bundle:
            bundle.writestr("amp.nam", b"model")
        # Change the method in both ZIP headers to an unsupported method.
        data = bytearray(archive.read_bytes())
        local = data.index(b"PK\x03\x04")
        central = data.index(b"PK\x01\x02")
        data[local + 8:local + 10] = (99).to_bytes(2, "little")
        data[central + 10:central + 12] = (99).to_bytes(2, "little")
        archive.write_bytes(data)
        self.assertEqual(download_routing.normalize_downloads_once(min_age_seconds=0), 0)
        self.assertTrue(archive.exists())
        self.assertFalse((self.imports / "NAM/unsupported").exists())
        (self.inbox / "later.nam").write_bytes(b"complete")
        self.assertEqual(download_routing.normalize_downloads_once(min_age_seconds=0), 1)
        self.assertEqual((self.imports / "NAM/later.nam").read_bytes(), b"complete")
        self.assertProvenance(self.imports / "NAM/later.nam")

    def test_zip_import_refuses_before_extraction_when_working_space_is_exhausted(self):
        archive = self.inbox / "large-pack.zip"
        with zipfile.ZipFile(archive, "w") as bundle:
            bundle.writestr("amp.nam", b"model")
        disk_usage = type("DiskUsage", (), {"free": 1})()
        with patch("webkiosk.download_routing.shutil.disk_usage", return_value=disk_usage):
            self.assertEqual(download_routing.normalize_downloads_once(min_age_seconds=0), 0)
        self.assertTrue(archive.exists())
        self.assertFalse((self.imports / "NAM/large-pack").exists())
        self.assertFalse(any(path.name.endswith(".extracting") for path in self.imports.iterdir()))

    def test_legacy_hidden_inbox_remains_importable(self):
        legacy = self.downloads / ".tone3000-web"
        legacy.mkdir()
        with zipfile.ZipFile(legacy / "old-pack.zip", "w") as bundle:
            bundle.writestr("amp.nam", b"model")
            bundle.writestr("cab.wav", b"audio")
        self.assertEqual(download_routing.normalize_downloads_once(min_age_seconds=0), 2)
        self.assertProvenance(self.imports / "NAM/old-pack/amp.nam")
        self.assertProvenance(self.imports / "IR/cab.wav")

    def test_other_browser_root_files_are_not_treated_as_downloads(self):
        backup = self.user / "houston-backup.zip"
        with zipfile.ZipFile(backup, "w") as bundle:
            bundle.writestr("NAM/amp.nam", b"backup model")
        self.assertEqual(download_routing.normalize_downloads_once(min_age_seconds=0), 0)
        self.assertTrue(backup.exists())
        self.assertEqual(self.manager.asset_library("nam")["entries"], [])

    def test_provenance_failure_does_not_block_existing_asset_flow(self):
        (self.inbox / "amp.nam").write_bytes(b"model")
        with patch("webkiosk.download_routing.write_json_atomic", side_effect=OSError("read only metadata")):
            self.assertEqual(download_routing.normalize_downloads_once(min_age_seconds=0), 1)
        self.assertEqual((self.imports / "NAM/amp.nam").read_bytes(), b"model")

    def test_orphan_metadata_does_not_brand_an_unrelated_collision(self):
        (self.imports / "NAM").mkdir(parents=True)
        provenance_path(self.imports / "NAM/amp.nam").write_text('{"source":"t3k"}')
        (self.downloads / "amp.nam").write_bytes(b"generic")
        self.assertEqual(download_routing.normalize_downloads_once(min_age_seconds=0), 1)
        self.assertTrue((self.imports / "NAM/amp (1).nam").exists())
        self.assertFalse(provenance_path(self.imports / "NAM/amp (1).nam").exists())

    def test_pending_sidecar_survives_rename_move_and_delete(self):
        (self.inbox / "amp.nam").write_bytes(b"model")
        download_routing.normalize_downloads_once(min_age_seconds=0)
        renamed = self.manager.rename("imports", "NAM/amp.nam", "new.nam")
        self.assertProvenance(renamed)
        self.assertFalse(provenance_path(self.imports / "NAM/amp.nam").exists())
        self.manager.mkdir("imports", "NAM", "Pack")
        moved = self.manager.move("imports", "NAM/new.nam", "NAM/Pack")
        self.assertProvenance(moved)
        self.manager.delete("imports", "NAM/Pack/new.nam")
        self.assertFalse(provenance_path(moved).exists())

    def test_installed_manifest_preserves_provenance_through_file_and_folder_operations(self):
        for kind, suffix in (("NAM", ".nam"), ("IR", ".wav")):
            with self.subTest(kind=kind):
                root = self.data / kind
                (root / "Old").mkdir(parents=True)
                asset = root / "Old" / f"amp{suffix}"
                asset.write_bytes(b"asset")
                manifest = root / "manifest.json"
                metadata = {"id": "collection", "name": "Pack", "source": "t3k", "origin": "plugin", "extra": True}
                manifest.write_text(json.dumps({"version": 1, "collections": [
                    {**metadata, "files": [f"Old/amp{suffix}"]},
                    {"id": "legacy", "files": ["unrelated.nam"]},
                ]}))
                self.manager.rename("data", f"{kind}/Old/amp{suffix}", f"new{suffix}")
                self.manager.rename("data", f"{kind}/Old", "New")
                self.manager.move("data", f"{kind}/New/new{suffix}", kind)
                collection = json.loads(manifest.read_text())["collections"][0]
                self.assertEqual(collection, {**metadata, "files": [f"new{suffix}"]})
                self.manager.delete("data", f"{kind}/new{suffix}")
                collections = json.loads(manifest.read_text())["collections"]
                self.assertEqual(collections[0], {**metadata, "files": []})
                self.assertEqual(collections[1]["files"], ["unrelated.nam"])

    def test_failed_rename_rolls_back_sidecar_and_manifest(self):
        root = self.data / "NAM"
        root.mkdir(parents=True)
        asset = root / "amp.nam"
        asset.write_bytes(b"asset")
        provenance_path(asset).write_text(json.dumps(download_routing.TONE3000_WEB_PROVENANCE))
        manifest = root / "manifest.json"
        document = {"version": 1, "collections": [{"source": "t3k", "files": ["amp.nam"]}]}
        manifest.write_text(json.dumps(document))
        original_rename = Path.rename

        def rename(source, target):
            if source == asset:
                raise OSError("read only asset")
            return original_rename(source, target)

        with patch.object(Path, "rename", rename), self.assertRaises(OSError):
            self.manager.rename("data", "NAM/amp.nam", "new.nam")
        self.assertProvenance(asset)
        self.assertFalse(provenance_path(root / "new.nam").exists())
        self.assertEqual(json.loads(manifest.read_text()), document)

    def test_pending_rename_cannot_reuse_an_unrelated_provenance_file(self):
        (self.imports / "NAM").mkdir(parents=True)
        asset = self.imports / "NAM/amp.nam"
        asset.write_bytes(b"generic")
        provenance_path(self.imports / "NAM/new.nam").write_text('{"source":"t3k"}')
        with self.assertRaises(FileManagerConflict):
            self.manager.rename("imports", "NAM/amp.nam", "new.nam")
        self.assertTrue(asset.exists())

    def test_manifest_reader_cannot_observe_a_half_finished_rename(self):
        root = self.data / "NAM"
        root.mkdir(parents=True)
        asset = root / "amp.nam"
        asset.write_bytes(b"asset")
        manifest = root / "manifest.json"
        manifest.write_text(json.dumps({"version": 1, "collections": [
            {"source": "t3k", "files": ["amp.nam"]},
        ]}))
        reader_started = threading.Event()
        reader_acquired = threading.Event()
        observations = []

        def read_like_houston():
            reader_started.set()
            with asset_manifest_lock(root):
                reader_acquired.set()
                collection = json.loads(manifest.read_text())["collections"][0]
                observations.append((collection["source"], collection["files"],
                                     (root / collection["files"][0]).is_file()))

        reader = threading.Thread(target=read_like_houston, daemon=True)
        original_rename = Path.rename

        def rename(source, target):
            if source == asset:
                reader.start()
                self.assertTrue(reader_started.wait(1))
                self.assertFalse(reader_acquired.wait(0.05))
            return original_rename(source, target)

        with patch.object(Path, "rename", rename):
            self.manager.rename("data", "NAM/amp.nam", "new.nam")
        reader.join(2)
        self.assertFalse(reader.is_alive())
        self.assertEqual(observations, [("t3k", ["new.nam"], True)])

    def test_importer_waits_for_download_collection_and_provenance(self):
        for zipped in (False, True):
            with self.subTest(zipped=zipped):
                name = "packed" if zipped else "loose"
                if zipped:
                    with zipfile.ZipFile(self.inbox / f"{name}.zip", "w") as archive:
                        archive.writestr(f"{name}.nam", b"model")
                else:
                    (self.inbox / f"{name}.nam").write_bytes(b"model")
                reader_started = threading.Event()
                reader_acquired = threading.Event()
                observations = []
                root = self.imports / "NAM"
                relative = f"{name}/{name}.nam" if zipped else f"{name}.nam"

                def read_like_houston():
                    reader_started.set()
                    with asset_manifest_lock(root):
                        reader_acquired.set()
                        manifest = json.loads((root / "manifest.json").read_text())
                        collection = next(item for item in manifest["collections"] if relative in item["files"])
                        provenance = json.loads(provenance_path(root / relative).read_text())
                        observations.append((collection["sourceArchive"], provenance["source"],
                                             (root / relative).read_bytes()))

                reader = threading.Thread(target=read_like_houston, daemon=True)
                original_record = download_routing._record_asset_collection

                def record(folder_name, paths, **kwargs):
                    if folder_name == "NAM" and paths:
                        reader.start()
                        self.assertTrue(reader_started.wait(1))
                        self.assertFalse(reader_acquired.wait(0.05))
                    return original_record(folder_name, paths, **kwargs)

                with patch("webkiosk.download_routing._record_asset_collection", side_effect=record):
                    self.assertEqual(download_routing.normalize_downloads_once(min_age_seconds=0), 1)
                reader.join(2)
                self.assertFalse(reader.is_alive())
                self.assertEqual(observations, [(f"{name}.zip" if zipped else None, "t3k", b"model")])


if __name__ == "__main__":
    unittest.main()
