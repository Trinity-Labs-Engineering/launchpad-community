from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from webkiosk.file_manager import FileManagerConflict, FileManagerError, RestrictedFileManager
from webkiosk.download_routing import normalize_downloads_once
from webkiosk.storage_report import storage_report
from webkiosk.usb_transfer import _parse_status, rauc_slot_status, rauc_update_status, storage_status


class RestrictedFileManagerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.environment = patch.dict(
            os.environ,
            {
                "LAUNCHPAD_USER_FILES_ROOT": str(self.root),
                "LAUNCHPAD_USER_DOWNLOADS_DIR": str(self.root / "Downloads"),
                "LAUNCHPAD_USER_IMPORTS_DIR": str(self.root / "Imports"),
                "LAUNCHPAD_USER_RECORDINGS_DIR": str(self.root / "Recordings"),
                "LAUNCHPAD_USER_UPDATES_DIR": str(self.root / "Updates"),
                "HOUSTON_DATA_DIR": str(self.root / "data"),
            },
        )
        self.environment.start()
        for name in ("Downloads", "Imports", "Recordings", "Updates"):
            (self.root / name).mkdir()
        self.manager = RestrictedFileManager()

    def tearDown(self) -> None:
        self.environment.stop()
        self.temporary.cleanup()

    def test_download_folder_rename_move_and_delete(self) -> None:
        source = self.root / "Downloads" / "take.wav"
        source.write_bytes(b"audio")

        folder = self.manager.mkdir("downloads", "", "Song One")
        moved = self.manager.move("downloads", "take.wav", "Song One")
        renamed = self.manager.rename("downloads", "Song One/take.wav", "final.wav")

        self.assertEqual(folder, self.root / "Downloads" / "Song One")
        self.assertEqual(moved.name, "take.wav")
        self.assertEqual(renamed.name, "final.wav")
        listing = self.manager.list("downloads", "Song One")
        self.assertEqual([entry["name"] for entry in listing["entries"]], ["final.wav"])
        self.manager.delete("downloads", "Song One")
        self.assertFalse(folder.exists())

    def test_data_partition_lists_and_manages_arbitrary_files_and_folders(self) -> None:
        data = self.root / "data"
        (data / "Downloads").mkdir(parents=True)
        (data / "Downloads" / "readme.txt").write_text("notes", encoding="utf-8")

        listing = self.manager.list("data")
        self.assertEqual(listing["entries"][0]["name"], "Downloads")
        self.assertEqual(listing["entries"][0]["kind"], "directory")
        self.assertEqual(listing["entries"][0]["size"], 0)

        self.manager.rename("data", "Downloads/readme.txt", "notes.txt")
        self.manager.move("data", "Downloads/notes.txt", "")
        self.assertTrue((data / "notes.txt").is_file())
        self.manager.delete("data", "notes.txt")
        self.assertFalse((data / "notes.txt").exists())

    def test_mass_delete_loose_files_and_report_preset_nam_usage(self) -> None:
        data = self.root / "data"
        nam_dir = data / "NAM"
        preset_dir = data / "presets" / "lead"
        nam_dir.mkdir(parents=True)
        preset_dir.mkdir(parents=True)
        first = nam_dir / "first.nam"
        second = nam_dir / "second.nam"
        first.write_bytes(b"first")
        second.write_bytes(b"second")
        (preset_dir / "preset.json").write_text(json.dumps({"name": "Lead", "type": "Preset"}), encoding="utf-8")
        (preset_dir / "virtual-primary.json").write_text(
            json.dumps({"pedals": [{"metadata": {"amp_stage_config": {"nam": {"fileA": str(first)}}}}]}),
            encoding="utf-8",
        )

        listing = self.manager.list("data", "NAM")
        first_entry = next(entry for entry in listing["entries"] if entry["name"] == "first.nam")
        self.assertEqual(first_entry["presetUsages"][0]["name"], "Lead")
        root_listing = self.manager.list("data")
        nam_entry = next(entry for entry in root_listing["entries"] if entry["name"] == "NAM")
        self.assertEqual(nam_entry["presetUsages"][0]["name"], "Lead")
        with self.assertRaises(FileManagerConflict):
            self.manager.delete("data", "NAM")
        with self.assertRaises(FileManagerConflict):
            self.manager.delete_many("data", ["NAM/first.nam", "NAM/second.nam"])

        deleted = self.manager.delete_many(
            "data",
            ["NAM/first.nam", "NAM/second.nam"],
            confirm_referenced=True,
        )
        self.assertEqual(deleted, [first, second])
        self.assertFalse(first.exists())
        self.assertFalse(second.exists())

    def test_mass_delete_rejects_folders_without_deleting_any_selection(self) -> None:
        downloads = self.root / "Downloads"
        file_path = downloads / "keep.txt"
        folder = downloads / "Folder"
        file_path.write_text("keep", encoding="utf-8")
        folder.mkdir()

        with self.assertRaisesRegex(FileManagerError, "loose files"):
            self.manager.delete_many("downloads", ["keep.txt", "Folder"])

        self.assertTrue(file_path.exists())
        self.assertTrue(folder.exists())

    def test_imports_category_exposes_nam_and_ir_without_leaving_user_files(self) -> None:
        (self.root / "Imports" / "NAM").mkdir()
        (self.root / "Imports" / "IR").mkdir()
        (self.root / "Imports" / "NAM" / "amp.nam").write_bytes(b"model")

        listing = self.manager.list("imports")
        self.assertEqual([entry["name"] for entry in listing["entries"]], ["IR", "NAM"])
        nested = self.manager.list("imports", "NAM")
        self.assertEqual([entry["name"] for entry in nested["entries"]], ["amp.nam"])

    def test_reports_and_empties_transfer_volume_trash(self) -> None:
        trash_root = self.root / ".Trashes"
        trashed_file = trash_root / "501" / ".Trash-1000" / "files" / "old-pack.zip"
        trashed_file.parent.mkdir(parents=True)
        trashed_file.write_bytes(b"trash-data")
        (trash_root / "metadata").write_bytes(b"info")

        self.assertEqual(self.manager.trash_size(), 14)
        reclaimed = self.manager.empty_trash()

        self.assertEqual(reclaimed, 14)
        self.assertTrue(trash_root.is_dir())
        self.assertEqual(list(trash_root.iterdir()), [])
        self.assertEqual(self.manager.trash_size(), 0)

    def test_rejects_traversal_absolute_hidden_and_symlink_paths(self) -> None:
        outside = self.root / "outside"
        outside.mkdir()
        (outside / "secret").write_text("secret", encoding="utf-8")
        (self.root / "Downloads" / "escape").symlink_to(outside, target_is_directory=True)

        for path in ("../outside/secret", "/etc/passwd", ".hidden", "escape/secret"):
            with self.subTest(path=path), self.assertRaises(FileManagerError):
                self.manager.delete("downloads", path)

    def test_rejects_collisions_and_cross_platform_reserved_names(self) -> None:
        (self.root / "Downloads" / "existing").mkdir()
        with self.assertRaises(FileManagerConflict):
            self.manager.mkdir("downloads", "", "existing")
        for name in ("CON", "bad:name", "trailing."):
            with self.subTest(name=name), self.assertRaises(FileManagerError):
                self.manager.mkdir("downloads", "", name)
        with self.assertRaises(FileManagerError):
            self.manager.mkdir("downloads", "", "\ud800")

    def test_rejects_file_as_parent_with_controlled_error(self) -> None:
        (self.root / "Downloads" / "not-a-folder").write_bytes(b"file")
        with self.assertRaisesRegex(FileManagerError, "not a folder"):
            self.manager.mkdir("downloads", "not-a-folder", "child")

    def test_recording_rename_updates_display_name_without_changing_id(self) -> None:
        session = self.root / "Recordings" / "song-123"
        session.mkdir()
        (session / "session.json").write_text(
            json.dumps({"id": "song-123", "name": "First Take", "mixdown_file": "mixdown.wav"}),
            encoding="utf-8",
        )
        (session / "mixdown.wav").write_bytes(b"mix")

        result = self.manager.rename("recordings", "song-123", "Final Take")
        metadata = json.loads((session / "session.json").read_text(encoding="utf-8"))

        self.assertEqual(result, session)
        self.assertEqual(metadata["id"], "song-123")
        self.assertEqual(metadata["name"], "Final Take")
        entry = self.manager.list("recordings")["entries"][0]
        self.assertEqual(entry["name"], "Final Take")
        self.assertEqual(entry["path"], "song-123")
        self.assertEqual(entry["kind"], "recording")
        with self.assertRaises(FileManagerError):
            self.manager.mkdir("recordings", "", "Folder")
        with self.assertRaises(FileManagerError):
            self.manager.move("recordings", "song-123", "")

    def test_asset_libraries_combine_installed_and_pending_files(self) -> None:
        data = self.root / "data"
        for parent, filename in ((data / "NAM" / "Amps", "Clean.NAM"),
                                 (data / "IR" / "Cabinets", "Cab.aiff"),
                                 (self.root / "Imports" / "NAM" / "Pack", "New.nam"),
                                 (self.root / "Imports" / "IR", "Room.FLAC")):
            parent.mkdir(parents=True, exist_ok=True)
            (parent / filename).write_bytes(b"asset")
        (data / "NAM" / "Amps" / "notes.txt").write_text("notes")
        (data / "IR" / "Cabinets" / "other.nam").write_bytes(b"wrong type")
        (data / "NAM" / ".private").mkdir()
        (data / "NAM" / ".private" / "hidden.nam").write_bytes(b"hidden")
        (data / "NAM" / "linked.nam").symlink_to(data / "NAM" / "Amps" / "Clean.NAM")
        (data / "NAM" / "linked-folder").symlink_to(data / "NAM" / "Amps", target_is_directory=True)
        preset = data / "presets" / "stage"
        preset.mkdir(parents=True)
        (preset / "preset.json").write_text(json.dumps({"name": "Stage", "nam": str(data / "NAM" / "Amps" / "Clean.NAM"), "ir": "Cabinets/Cab.aiff"}))
        nam = self.manager.asset_library("nam")["entries"]
        ir = self.manager.asset_library("ir")["entries"]
        self.assertEqual([entry["name"] for entry in nam], ["Clean.NAM", "New.nam"])
        self.assertEqual([entry["name"] for entry in ir], ["Cab.aiff", "Room.FLAC"])
        self.assertEqual(nam[0]["group"], "Amps")
        self.assertEqual(nam[1]["category"], "imports")
        self.assertEqual(nam[1]["path"], "NAM/Pack/New.nam")
        self.assertEqual(nam[0]["presetUsages"][0]["name"], "Stage")
        self.assertEqual(ir[0]["presetUsages"][0]["name"], "Stage")
        with self.assertRaises(FileManagerConflict):
            self.manager.delete_many("data", [ir[0]["path"]])
        self.manager.rename("imports", nam[1]["path"], "Renamed.nam")
        self.assertTrue((self.root / "Imports" / "NAM" / "Pack" / "Renamed.nam").is_file())
        with self.assertRaises(FileManagerConflict):
            self.manager.delete_many("data", [nam[0]["path"]])
        self.manager.delete_many("data", [nam[0]["path"]], confirm_referenced=True)
        self.assertEqual(len(self.manager.asset_library("nam")["entries"]), 1)

    def test_asset_library_rejects_invalid_kinds_and_symlink_roots(self) -> None:
        self.assertEqual(self.manager.asset_library("nam")["entries"], [])
        for kind in ("", "../NAM", "recordings"):
            with self.assertRaises(FileManagerError):
                self.manager.asset_library(kind)
        data = self.root / "data"
        data.mkdir()
        (data / "NAM").symlink_to(self.root / "Imports", target_is_directory=True)
        with self.assertRaises(FileManagerError):
            self.manager.asset_library("nam")

    def test_audio_library_keeps_current_loops_atomic_and_filters_imports(self) -> None:
        loop = self.root / "Recordings" / "loop-id"
        loop.mkdir()
        (loop / "recording.json").write_text(json.dumps({"version": 2, "id": "loop-id", "name": "Evening loop", "tracks": [{"path": "track-1.wav"}]}))
        (loop / "track-1.wav").write_bytes(b"audio")
        (self.root / "Recordings" / "take.wav").write_bytes(b"audio")
        imports = self.root / "Imports"
        (imports / "Drums").mkdir()
        (imports / "Drums" / "kick.FLAC").write_bytes(b"audio")
        (imports / "notes.txt").write_text("not audio")
        for folder in ("NAM", "IR", ".hidden"):
            (imports / folder).mkdir()
            (imports / folder / "cab.wav").write_bytes(b"not a sample")
        (imports / "linked.wav").symlink_to(loop / "track-1.wav")
        (imports / "linked-folder").symlink_to(loop, target_is_directory=True)
        entries = self.manager.audio_library()["entries"]
        self.assertEqual({entry["name"] for entry in entries}, {"Evening loop", "take.wav", "kick.FLAC"})
        self.assertEqual(next(entry for entry in entries if entry["kind"] == "recording")["path"], "loop-id")
        self.manager.rename("recordings", "loop-id", "Final loop")
        metadata = json.loads((loop / "recording.json").read_text())
        self.assertEqual(metadata["name"], "Final loop")
        self.assertEqual(metadata["id"], "loop-id")
        self.assertEqual(metadata["tracks"], [{"path": "track-1.wav"}])
        with self.assertRaises(FileManagerError):
            self.manager.delete("recordings", "loop-id/track-1.wav")
        self.manager.delete("recordings", "loop-id")
        self.assertFalse(loop.exists())

    def test_audio_library_hides_invalid_sessions_and_symlink_metadata(self) -> None:
        for name in ("mismatch", "symlink"):
            folder = self.root / "Recordings" / name
            folder.mkdir()
            (folder / "track.wav").write_bytes(b"audio")
        metadata = self.root / "outside.json"
        metadata.write_text(json.dumps({"id": "symlink", "name": "External"}))
        (self.root / "Recordings" / "symlink" / "recording.json").symlink_to(metadata)
        (self.root / "Recordings" / "mismatch" / "recording.json").write_text(json.dumps({"id": "wrong", "name": "Wrong"}))
        self.assertEqual(self.manager.audio_library()["entries"], [])

    def test_mass_delete_accepts_complete_recording_sessions_and_loose_exports(self) -> None:
        recordings = self.root / "Recordings"
        sessions = []
        for token in ("first-loop", "second-loop"):
            folder = recordings / token
            folder.mkdir()
            (folder / "recording.json").write_text(
                json.dumps({"version": 2, "id": token, "name": token, "tracks": []}),
                encoding="utf-8",
            )
            sessions.append(folder)
        exported = recordings / "Song-1-261020-1530.wav"
        exported.write_bytes(b"audio")

        deleted = self.manager.delete_many(
            "recordings",
            [sessions[0].name, exported.name, sessions[1].name],
        )

        self.assertEqual(deleted, [sessions[0], exported, sessions[1]])
        self.assertTrue(all(not path.exists() for path in deleted))

    def test_mass_delete_rejects_invalid_recording_directories(self) -> None:
        recordings = self.root / "Recordings"
        invalid = recordings / "not-a-session"
        invalid.mkdir()
        exported = recordings / "keep.wav"
        exported.write_bytes(b"audio")

        with self.assertRaisesRegex(FileManagerError, "complete recording sessions"):
            self.manager.delete_many("recordings", [invalid.name, exported.name])

        self.assertTrue(invalid.exists())
        self.assertTrue(exported.exists())

    def test_hides_invalid_or_mismatched_recording_session_directories(self) -> None:
        missing = self.root / "Recordings" / "missing"
        missing.mkdir()
        mismatched = self.root / "Recordings" / "actual-id"
        mismatched.mkdir()
        (mismatched / "session.json").write_text(
            json.dumps({"id": "different-id", "name": "Wrong Session", "relative_path": "actual-id"}),
            encoding="utf-8",
        )

        self.assertEqual(self.manager.list("recordings")["entries"], [])

    def test_rejects_category_configuration_outside_user_files_root(self) -> None:
        with patch.dict(os.environ, {"LAUNCHPAD_USER_DOWNLOADS_DIR": str(self.root.parent / "protected")}), self.assertRaisesRegex(
            FileManagerError,
            "outside the user-files volume",
        ):
            self.manager.list("downloads")

    def test_update_install_candidate_is_canonical_rauc_bundle_only(self) -> None:
        bundle = self.root / "Updates" / "artemis.raucb"
        bundle.write_bytes(b"bundle")
        (self.root / "Updates" / "notes.txt").write_text("notes", encoding="utf-8")

        self.assertEqual(self.manager.update_bundle("artemis.raucb"), bundle)
        with self.assertRaises(FileManagerError):
            self.manager.update_bundle("notes.txt")


class UsbStatusParsingTests(unittest.TestCase):
    def test_parses_helper_status(self) -> None:
        payload = _parse_status(
            "available=1\nmode=usb\nlocal_mounted=0\nhost_connected=1\n"
            "mount_point=/data/artemis/user-files\nmessage=Connected to host\n"
        )
        self.assertTrue(payload["available"])
        self.assertTrue(payload["installed"])
        self.assertEqual(payload["mode"], "usb")
        self.assertFalse(payload["localMounted"])
        self.assertTrue(payload["hostConnected"])
        self.assertEqual(payload["message"], "Connected to host")

    def test_parses_rauc_dbus_progress_from_restricted_helper(self) -> None:
        helper_output = (
            "available=1\n"
            "progress=(isi) 42 \"Installing rootfs\" 2\n"
            "operation=s \"installing\"\n"
            "last_error=s \"\"\n"
            "message=RAUC progress is available.\n"
        )
        completed = subprocess.CompletedProcess([], 0, stdout=helper_output, stderr="")
        with patch("webkiosk.usb_transfer.subprocess.run", return_value=completed):
            progress = rauc_update_status()
        self.assertTrue(progress["available"])
        self.assertEqual(progress["operation"], "installing")
        self.assertEqual(progress["percent"], 42)
        self.assertEqual(progress["progressMessage"], "Installing rootfs")

    def test_parses_rootfs_slot_status_from_restricted_helper(self) -> None:
        helper_output = json.dumps(
            {
                "compatible": "artemis-cm5",
                "booted": "rootfs.0",
                "boot_primary": "rootfs.0",
                "slots": [
                    {"bootfs.0": {"class": "bootfs", "state": "active", "boot_status": None}},
                    {"rootfs.1": {"class": "rootfs", "state": "inactive", "boot_status": "bad"}},
                    {
                        "rootfs.0": {
                            "class": "rootfs",
                            "state": "booted",
                            "boot_status": "good",
                            "slot_status": {"bundle": {"version": "0.9.0"}},
                        }
                    },
                ],
            }
        )
        completed = subprocess.CompletedProcess([], 0, stdout=helper_output, stderr="")
        with patch("webkiosk.usb_transfer.subprocess.run", return_value=completed):
            status = rauc_slot_status()
        self.assertTrue(status["available"])
        self.assertEqual(status["booted"], "rootfs.0")
        self.assertEqual(
            status["slots"],
            [
                {"name": "rootfs.1", "state": "inactive", "bootStatus": "bad"},
                {"name": "rootfs.0", "state": "booted", "bootStatus": "good", "bundleVersion": "0.9.0"},
            ],
        )

    def test_parses_root_aggregate_storage_status(self) -> None:
        required = {
            "user_total": 100, "user_used": 25, "user_available": 75, "user_downloads": 10, "user_recordings": 10,
            "user_updates": 3, "user_imports": 1, "user_other": 1, "data_total": 1000, "data_used": 450,
            "data_available": 550, "data_transfer_image": 200, "data_app": 100, "data_logs": 50, "data_system": 50,
            "data_settings": 25, "data_other": 25,
        }
        helper_output = "".join(f"{key}={value}\n" for key, value in required.items())
        completed = subprocess.CompletedProcess([], 0, stdout=helper_output, stderr="")
        with patch("webkiosk.usb_transfer.subprocess.run", return_value=completed):
            status = storage_status()
        self.assertEqual(status, required)


class DownloadImportRoutingTests(unittest.TestCase):
    def test_sorts_completed_downloads_into_protected_houston_libraries(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            downloads = root / "houston-data" / "Downloads"
            downloads.mkdir(parents=True)
            imports = root / "user-files" / "Imports"
            imports.mkdir(parents=True)
            (downloads / "amp.nam").write_bytes(b"nam")
            (downloads / "room.wav").write_bytes(b"wav")
            (downloads / "._amp.nam").write_bytes(b"appledouble")
            (downloads / "partial.crdownload").write_bytes(b"partial")
            (downloads / "readme.txt").write_text("keep me", encoding="utf-8")
            with patch.dict(
                os.environ,
                {
                    "HOUSTON_DATA_DIR": str(root / "houston-data"),
                    "LAUNCHPAD_USER_DOWNLOADS_DIR": str(downloads),
                    "LAUNCHPAD_USER_IMPORTS_DIR": str(imports),
                },
            ):
                moved = normalize_downloads_once(min_age_seconds=0)

            self.assertEqual(moved, 2)
            self.assertEqual((imports / "NAM" / "amp.nam").read_bytes(), b"nam")
            self.assertEqual((imports / "IR" / "room.wav").read_bytes(), b"wav")
            nam_manifest = json.loads((imports / "NAM" / "manifest.json").read_text(encoding="utf-8"))
            ir_manifest = json.loads((imports / "IR" / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(nam_manifest["collections"][0]["name"], "Individual Downloads")
            self.assertEqual(nam_manifest["collections"][0]["files"], ["amp.nam"])
            self.assertEqual(ir_manifest["collections"][0]["files"], ["room.wav"])
            self.assertTrue((downloads / "partial.crdownload").exists())
            self.assertTrue((downloads / "readme.txt").exists())
            self.assertFalse((downloads / "._amp.nam").exists())
            self.assertFalse((imports / "NAM" / "._amp.nam").exists())

    def test_zip_download_is_expanded_then_its_assets_are_sorted(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            downloads = root / "houston-data" / "Downloads"
            downloads.mkdir(parents=True)
            imports = root / "user-files" / "Imports"
            imports.mkdir(parents=True)
            archive = imports / "tone-pack.zip"
            import zipfile

            with zipfile.ZipFile(archive, "w") as bundle:
                bundle.writestr("models/amp.nam", b"nam")
                bundle.writestr("cabs/room.wav", b"wav")
                bundle.writestr("__MACOSX/models/._amp.nam", b"appledouble")
                bundle.writestr("notes/readme.txt", b"keep")
            with patch.dict(
                os.environ,
                {
                    "HOUSTON_DATA_DIR": str(root / "houston-data"),
                    "LAUNCHPAD_USER_DOWNLOADS_DIR": str(downloads),
                    "LAUNCHPAD_USER_IMPORTS_DIR": str(imports),
                },
            ):
                moved = normalize_downloads_once(min_age_seconds=0)

            self.assertEqual(moved, 2)
            self.assertFalse(archive.exists())
            self.assertEqual((imports / "NAM" / "tone-pack" / "amp.nam").read_bytes(), b"nam")
            self.assertEqual((imports / "IR" / "room.wav").read_bytes(), b"wav")
            nam_manifest = json.loads((imports / "NAM" / "manifest.json").read_text(encoding="utf-8"))
            ir_manifest = json.loads((imports / "IR" / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(nam_manifest["collections"][0]["sourceArchive"], "tone-pack.zip")
            self.assertEqual(nam_manifest["collections"][0]["files"], ["tone-pack/amp.nam"])
            self.assertEqual(ir_manifest["collections"][0]["sourceArchive"], "tone-pack.zip")
            self.assertEqual(ir_manifest["collections"][0]["files"], ["room.wav"])
            self.assertFalse(any(path.name.endswith(".extracting") for path in imports.iterdir()))
            self.assertFalse(any(path.name.endswith(".importing") for path in imports.rglob("*")))

    def test_zip_without_supported_assets_is_retained(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            downloads = root / "houston-data" / "Downloads"
            downloads.mkdir(parents=True)
            imports = root / "user-files" / "Imports"
            imports.mkdir(parents=True)
            archive = imports / "documents.zip"
            import zipfile

            with zipfile.ZipFile(archive, "w") as bundle:
                bundle.writestr("notes/readme.txt", b"keep")
            with patch.dict(
                os.environ,
                {
                    "HOUSTON_DATA_DIR": str(root / "houston-data"),
                    "LAUNCHPAD_USER_DOWNLOADS_DIR": str(downloads),
                    "LAUNCHPAD_USER_IMPORTS_DIR": str(imports),
                },
            ):
                moved = normalize_downloads_once(min_age_seconds=0)

            self.assertEqual(moved, 0)
            self.assertTrue(archive.exists())

    def test_storage_report_separates_trash_from_other_user_files(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            trash_file = root / ".Trash-1000" / "files" / "deleted.bin"
            trash_file.parent.mkdir(parents=True)
            trash_file.write_bytes(b"trash")
            values = {
                "user_total": 100, "user_used": 30, "user_available": 70, "user_downloads": 1,
                "user_recordings": 2, "user_updates": 3, "user_imports": 4, "user_other": 20,
                "data_total": 100, "data_used": 40, "data_available": 60, "data_transfer_image": 10,
                "data_app": 10, "data_logs": 5, "data_system": 5, "data_settings": 5, "data_other": 5,
            }
            with patch.dict(os.environ, {"LAUNCHPAD_USER_FILES_ROOT": str(root)}), patch(
                "webkiosk.storage_report.storage_status",
                return_value=values,
            ):
                report = storage_report()

            categories = {item["label"]: item["size"] for item in report["userVolume"]["categories"]}
            self.assertEqual(report["trashSize"], 5)
            self.assertEqual(categories["Trash"], 5)
            self.assertEqual(categories["Other user files"], 15)


if __name__ == "__main__":
    unittest.main()
