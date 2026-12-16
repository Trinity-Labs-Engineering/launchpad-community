import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile
from webkiosk.archive_import import flatten_route
from webkiosk.user_archive import restore_archive
from webkiosk.file_manager import FileManagerError


class ArchiveImportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.live, self.files = self.root / 'houston', self.root / 'files'
        self.files.mkdir()
        self.live.mkdir()
        env = patch.dict(os.environ, {'LAUNCHPAD_HOUSTON_ROOT': str(self.live), 'LAUNCHPAD_USER_FILES_ROOT': str(self.files)})
        env.start()
        self.addCleanup(env.stop)
        with zipfile.ZipFile(self.files / 'OLD_ARCHIVE.zip', 'w') as z:
            docs = {
                'presets/clean/preset.json': {'type': 'Preset', 'id': 'clean', 'data': ['fw/firmware.json', 'virtual-primary.json']},
                'presets/clean/fw/firmware.json': {'type': 'Firmware', 'state_code': '10000200', 'route_iov': 16, 'route_misc': 64},
                'presets/clean/virtual-primary.json': {'type': 'VirtualConfig', 'pedals': [{'parameters': {'gain': 0.123}, 'metadata': {'nam_path': '/data/artemis/houston/data/NAM/amp.nam'}}]},
                'songs/song.json': {'type': 'Song', 'name': 'Song', 'id': 'song', 'data': ['../presets/clean/preset.json']},
                'setlists/show.json': {'type': 'Setlist', 'data': ['61,0']},
            }
            for path, value in docs.items():
                z.writestr('houston/data/' + path, json.dumps(value))
            z.writestr('houston/data/midi/map.md', '61,0: Load Song: Song\n')
            z.writestr('houston/data/NAM/amp.nam', b'model bytes')
            z.writestr('houston/data/launchpad/settings.json', 'unwanted settings')

    def nam_archive(self, pedal_folder='Pedals', amp_folder='Amps', extra_files=None):
        files = {
            f'NAM/{pedal_folder}/Sansamp.nam': b'incoming pedal',
            f'NAM/{amp_folder}/SVT.nam': b'incoming amp',
            **(extra_files or {}),
        }
        config = {'type': 'VirtualConfig', 'pedals': [
            {'id': 'neural-nam', 'parameters': {'input': 3, 'output': -2},
             'metadata': {'nam_path': f'/data/artemis/houston/data/NAM/{pedal_folder}/Sansamp.nam'}},
            {'type': 'amp', 'metadata': {'amp_stage_config': {
                'nam': {'enabled': True, 'fileA': f'/data/artemis/houston/data/NAM/{amp_folder}/SVT.nam',
                        'folderA': {'id': 'archive:gig', 'name': 'Gig Models',
                                    'path': f'/data/artemis/houston/data/NAM/{amp_folder}/SVT.nam'}},
            }}},
        ]}
        manifest = {'version': 1, 'collections': [{
            'id': 'archive:gig', 'name': 'Gig Models', 'source': 't3k', 'origin': 'webkiosk',
            'sourceArchive': 'Gig.zip', 'files': [path.removeprefix('NAM/') for path in files],
        }]}
        docs = {
            'presets/gig/preset.json': {'type': 'Preset', 'virtual_route': {'v1': 1, 'v2': 0},
                                       'data': ['virtual-primary.json']},
            'presets/gig/virtual-primary.json': config,
            'NAM/manifest.json': manifest,
        }
        with zipfile.ZipFile(self.files / 'NAM_ARCHIVE.zip', 'w') as archive:
            for path, content in files.items():
                archive.writestr('houston/data/' + path, content)
            for path, value in docs.items():
                archive.writestr('houston/data/' + path, json.dumps(value))
        return files

    def imported_nam_paths(self, preset='gig'):
        config = json.loads((self.live / f'data/presets/{preset}/virtual-primary.json').read_text())
        self.assertEqual(config['pedals'][0]['parameters'], {'input': 3, 'output': -2})
        return [Path(config['pedals'][0]['metadata']['nam_path']),
                Path(config['pedals'][1]['metadata']['amp_stage_config']['nam']['fileA'])]

    def test_nam_merge_keeps_empty_existing_role_directories(self):
        self.nam_archive()
        for role in ('Pedals', 'Amps'):
            (self.live / 'data/NAM' / role).mkdir(parents=True)
        restore_archive('NAM_ARCHIVE.zip', merge=True)
        pedal, amp = self.imported_nam_paths()
        self.assertEqual(pedal, self.live / 'data/NAM/Pedals/Sansamp.nam')
        self.assertEqual(amp, self.live / 'data/NAM/Amps/SVT.nam')
        self.assertEqual(pedal.read_bytes(), b'incoming pedal')
        self.assertEqual(amp.read_bytes(), b'incoming amp')
        self.assertFalse(list((self.live / 'data/NAM').glob('*-import-*')))

    def test_nam_merge_preserves_other_models_and_renames_only_file_collisions(self):
        self.nam_archive(extra_files={'NAM/Pedals/Sansamp-import-1.nam': b'another incoming pedal'})
        for relative, content in [('Pedals/Sansamp.nam', b'existing pedal'),
                                  ('Amps/Other.nam', b'existing amp')]:
            path = self.live / 'data/NAM' / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        restore_archive('NAM_ARCHIVE.zip', merge=True)
        pedal, amp = self.imported_nam_paths()
        self.assertEqual(pedal, self.live / 'data/NAM/Pedals/Sansamp-import-2.nam')
        self.assertEqual(pedal.read_bytes(), b'incoming pedal')
        self.assertEqual(amp, self.live / 'data/NAM/Amps/SVT.nam')
        self.assertEqual((pedal.parent / 'Sansamp-import-1.nam').read_bytes(), b'another incoming pedal')
        self.assertEqual((pedal.parent / 'Sansamp.nam').read_bytes(), b'existing pedal')
        self.assertEqual((amp.parent / 'Other.nam').read_bytes(), b'existing amp')

    def test_repeated_nam_merge_keeps_presets_bound_to_their_own_models(self):
        self.nam_archive()
        for number in range(3):
            restore_archive('NAM_ARCHIVE.zip', merge=True)
            suffix = f'-import-{number}' if number else ''
            pedal, amp = self.imported_nam_paths('gig' + suffix)
            self.assertEqual(pedal, self.live / f'data/NAM/Pedals/Sansamp{suffix}.nam')
            self.assertEqual(amp, self.live / f'data/NAM/Amps/SVT{suffix}.nam')
            self.assertEqual(pedal.read_bytes(), b'incoming pedal')
            self.assertEqual(amp.read_bytes(), b'incoming amp')
        manifest = json.loads((self.live / 'data/NAM/manifest.json').read_text())
        self.assertEqual(len(manifest['collections']), 1)
        collection = manifest['collections'][0]
        self.assertEqual(collection['source'], 't3k')
        self.assertEqual(collection['origin'], 'webkiosk')
        self.assertEqual(len(collection['files']), 6)
        self.assertTrue(all((self.live / 'data/NAM' / ref).is_file() for ref in collection['files']))
        self.assertFalse(list((self.live / 'data/NAM').glob('*-import-*')))

    def test_merge_repairs_role_names_in_previously_merged_archives(self):
        self.nam_archive(pedal_folder='Pedals-import-1', amp_folder='Amps-import-1-import-2')
        restore_archive('NAM_ARCHIVE.zip', merge=True)
        pedal, amp = self.imported_nam_paths()
        self.assertEqual(pedal, self.live / 'data/NAM/Pedals/Sansamp.nam')
        self.assertEqual(amp, self.live / 'data/NAM/Amps/SVT.nam')
        manifest = json.loads((self.live / 'data/NAM/manifest.json').read_text())
        self.assertCountEqual(manifest['collections'][0]['files'], ['Pedals/Sansamp.nam', 'Amps/SVT.nam'])

    def test_nam_manifest_collision_preserves_existing_provenance(self):
        self.nam_archive()
        nam = self.live / 'data/NAM'
        (nam / 'Pedals').mkdir(parents=True)
        (nam / 'Pedals/Sansamp.nam').write_bytes(b'existing pedal')
        existing = {'id': 'archive:gig', 'name': 'Different Gig', 'source': 'other',
                    'files': ['Pedals/Sansamp.nam']}
        (nam / 'manifest.json').write_text(json.dumps({'version': 1, 'collections': [existing]}))
        restore_archive('NAM_ARCHIVE.zip', merge=True)
        collections = json.loads((nam / 'manifest.json').read_text())['collections']
        self.assertEqual(collections[0], existing)
        self.assertNotEqual(collections[1]['id'], existing['id'])
        self.assertEqual(collections[1]['source'], 't3k')
        self.assertIn('Pedals/Sansamp-import-1.nam', collections[1]['files'])
        self.assertNotIn('Pedals/Sansamp.nam', collections[1]['files'])
        config = json.loads((self.live / 'data/presets/gig/virtual-primary.json').read_text())
        selection = config['pedals'][1]['metadata']['amp_stage_config']['nam']['folderA']
        self.assertEqual(selection['id'], collections[1]['id'])
        self.assertEqual(selection['path'], str(nam / 'Amps/SVT.nam'))

    def test_failed_nam_manifest_commit_rolls_back_models_and_metadata(self):
        import webkiosk.archive_import as module
        self.nam_archive()
        nam = self.live / 'data/NAM'
        (nam / 'Pedals').mkdir(parents=True)
        (nam / 'Pedals/Sansamp.nam').write_bytes(b'existing pedal')
        manifest = nam / 'manifest.json'
        original = b'{"version":1, "collections":[]}\n'
        manifest.write_bytes(original)
        before = {p.relative_to(self.live): p.read_bytes() for p in self.live.rglob('*') if p.is_file()}
        writer = module.write_json_atomic
        def fail_after_write(path, value):
            writer(path, value)
            raise OSError('disk full')
        with patch.object(module, 'write_json_atomic', side_effect=fail_after_write):
            with self.assertRaisesRegex(FileManagerError, 'disk full'):
                restore_archive('NAM_ARCHIVE.zip', merge=True)
        self.assertEqual({p.relative_to(self.live): p.read_bytes() for p in self.live.rglob('*') if p.is_file()}, before)
        self.assertFalse((nam / 'Amps').exists())
        self.assertFalse((self.live / 'data/presets').exists())

    def test_failed_new_nam_manifest_leaves_no_partial_library(self):
        import webkiosk.archive_import as module
        self.nam_archive()
        writer = module.write_json_atomic
        def fail_after_write(path, value):
            writer(path, value)
            raise OSError('disk full')
        with patch.object(module, 'write_json_atomic', side_effect=fail_after_write):
            with self.assertRaisesRegex(FileManagerError, 'disk full'):
                restore_archive('NAM_ARCHIVE.zip', merge=True)
        self.assertEqual(list(self.live.iterdir()), [])

    def test_preview_conversion_collisions_and_references(self):
        existing = self.live / 'data/presets/clean/preset.json'
        existing.parent.mkdir(parents=True)
        existing.write_text('{"type":"Preset","id":"clean","virtual_route":{"v1":0,"v2":0}}')
        original = existing.read_bytes()
        self.assertTrue(restore_archive('OLD_ARCHIVE.zip', inspect=True)['requiresFlatten'])
        with self.assertRaisesRegex(FileManagerError, 'incompatible'):
            restore_archive('OLD_ARCHIVE.zip', merge=True)
        self.assertEqual(existing.read_bytes(), original)
        result = restore_archive('OLD_ARCHIVE.zip', merge=True, flatten=True)
        self.assertEqual(result['mergedFiles'], 6)
        self.assertEqual(existing.read_bytes(), original)
        imported = self.live / 'data/presets/clean-import-1'
        self.assertNotEqual(json.loads((imported / 'preset.json').read_text())['id'], 'clean')
        self.assertEqual(json.loads((imported / 'fw/firmware.json').read_text())['virtual_route'], {'v1': 3, 'v2': 6})
        song = json.loads((self.live / 'data/songs/song.json').read_text())
        self.assertEqual(song['data'], [str(imported / 'preset.json')])
        show = json.loads((self.live / 'data/setlists/show.json').read_text())
        self.assertEqual(show['data'], [str(self.live / 'data/songs/song.json')])
        pedal = json.loads((imported / 'virtual-primary.json').read_text())['pedals'][0]
        self.assertEqual(pedal['parameters']['gain'], 0.123)
        self.assertEqual(Path(pedal['metadata']['nam_path']).read_bytes(), b'model bytes')
        self.assertFalse((self.live / 'data/launchpad/settings.json').exists())
        restore_archive('OLD_ARCHIVE.zip', merge=True, flatten=True)
        self.assertTrue((self.live / 'data/presets/clean-import-2/preset.json').exists())
        self.assertEqual(existing.read_bytes(), original)

    def test_flatten_overrides_stale_editor_bus_and_preserves_modern_routes(self):
        from webkiosk.archive_import import compatibility
        root = self.root / 'staged'
        fw = root / 'presets/fa/fw/firmware.json'
        fw.parent.mkdir(parents=True)
        fw.write_text(json.dumps({'type': 'Firmware', 'state_code': '10000200',
                                  'route_iov': 80, 'route_misc': 192}))
        preset = fw.parent.parent / 'preset.json'
        preset.write_text(json.dumps({'type': 'Preset', 'data': ['fw/firmware.json'],
            'metadata': {'ui_state': {'virtual_loop_positions': {'1': 'A-pre', '2': 'A-post'}}}}))
        compatibility(root, flatten=True)
        expected = {'v1': 3, 'v2': 6}
        self.assertEqual(json.loads(fw.read_text())['virtual_route'], expected)
        converted = json.loads(preset.read_text())
        self.assertEqual(converted['virtual_route'], expected)
        self.assertEqual(converted['metadata']['ui_state']['virtual_loop_positions'],
                         {'1': 'A-post', '2': 'B-post'})
        self.assertEqual(converted['physical_order']['B'], [2, 1, 3])
        before = preset.read_bytes(), fw.read_bytes()
        compatibility(root, flatten=True)
        self.assertEqual(before, (preset.read_bytes(), fw.read_bytes()))

    def test_failure_rolls_back_new_files(self):
        import webkiosk.archive_import as module
        original = module.shutil.copyfileobj
        calls = []
        def fail(source, output):
            calls.append(1)
            if len(calls) == 3:
                raise OSError('disk full')
            return original(source, output)
        with patch.object(module.shutil, 'copyfileobj', side_effect=fail):
            with self.assertRaisesRegex(FileManagerError, 'disk full'):
                restore_archive('OLD_ARCHIVE.zip', merge=True, flatten=True)
        self.assertEqual(list(self.live.rglob('*')), [])

    def test_unsafe_zip_rejected_without_writing(self):
        for name in ['houston/../escape', 'houston/./data/file', 'houston/data/../../escape']:
            with self.subTest(name=name):
                with zipfile.ZipFile(self.files / 'OLD_ARCHIVE.zip', 'w') as z:
                    z.writestr(name, 'bad')
                with self.assertRaises(FileManagerError):
                    restore_archive('OLD_ARCHIVE.zip', merge=True)
                self.assertEqual(list(self.live.rglob('*')), [])

    def test_unrepresentable_order_is_rejected(self):
        with self.assertRaisesRegex(FileManagerError, 'effect order'):
            flatten_route({'state_code': '21345000', 'route_iov': 16, 'route_misc': 0})

    def test_symbolic_link_library_is_rejected(self):
        outside = self.root / 'outside'
        outside.mkdir()
        (self.live / 'data').mkdir()
        (self.live / 'data/NAM').symlink_to(outside, target_is_directory=True)
        with self.assertRaisesRegex(FileManagerError, 'symbolic-link'):
            restore_archive('OLD_ARCHIVE.zip', merge=True, flatten=True)
        self.assertEqual(list(outside.iterdir()), [])

    def test_missing_model_skips_incoming_preset_and_cleans_song(self):
        # A valid ZIP can still be an incomplete sound bundle.
        with zipfile.ZipFile(self.files / 'OLD_ARCHIVE.zip') as original:
            contents = {entry.filename: original.read(entry) for entry in original.infolist() if entry.filename != 'houston/data/NAM/amp.nam'}
        with zipfile.ZipFile(self.files / 'OLD_ARCHIVE.zip', 'w') as archive:
            for name, content in contents.items():
                archive.writestr(name, content)
        report = restore_archive('OLD_ARCHIVE.zip', inspect=True)
        self.assertEqual(report['skippedPresetCount'], 1)
        self.assertIn('missing archived sound dependency', report['skippedPresets'][0]['reason'])
        self.assertEqual(list(self.live.rglob('*')), [])
        existing = self.live / 'data/presets/clean/preset.json'
        existing.parent.mkdir(parents=True)
        existing.write_text('{"type":"Preset","id":"live"}')
        result = restore_archive('OLD_ARCHIVE.zip', merge=True)
        self.assertEqual(result['skippedPresetCount'], 1)
        self.assertEqual(json.loads(existing.read_text())['id'], 'live')
        self.assertFalse((existing.parent.parent / 'clean-import-1').exists())
        song = json.loads((self.live / 'data/songs/song.json').read_text())
        self.assertEqual(song['data'], [])
        with zipfile.ZipFile(self.files / 'OLD_ARCHIVE.zip') as archive:
            self.assertIn('houston/data/presets/clean/preset.json', archive.namelist())

    def test_missing_bundle_dependencies_keep_good_presets_and_remap_default(self):
        with zipfile.ZipFile(self.files / 'OLD_ARCHIVE.zip', 'a') as archive:
            archive.writestr('houston/data/presets/broken/preset.json', json.dumps({
                'type': 'Preset', 'data': ['missing.json']}))
            archive.writestr('houston/data/presets/orphan/virtual-primary.json', json.dumps({
                'type': 'VirtualConfig', 'pedals': [{'metadata': {'nam_path': '/missing.nam'}}]}))
            archive.writestr('houston/data/songs/mixed.json', json.dumps({
                'type': 'Song', 'data': ['../presets/broken/preset.json',
                                        '../presets/clean/preset.json',
                                        '../presets/orphan/preset.json'], 'default_preset_slot': 2}))
        result = restore_archive('OLD_ARCHIVE.zip', merge=True, flatten=True)
        self.assertEqual(result['skippedPresetCount'], 2)
        self.assertTrue((self.live / 'data/presets/clean/preset.json').is_file())
        self.assertFalse((self.live / 'data/presets/broken').exists())
        self.assertFalse((self.live / 'data/presets/orphan').exists())
        song = json.loads((self.live / 'data/songs/mixed.json').read_text())
        self.assertEqual(song['default_preset_slot'], 1)
        self.assertEqual(len(song['data']), 1)
        self.assertTrue(Path(song['data'][0]).is_file())

    def test_flatten_preserves_combined_amp_stages_and_values(self):
        path = 'houston/data/presets/clean/virtual-primary.json'
        with zipfile.ZipFile(self.files / 'OLD_ARCHIVE.zip') as original:
            contents = {entry.filename: original.read(entry) for entry in original.infolist()}
        value = json.loads(contents[path])
        value['pedals'][0]['metadata']['amp_stage_config'] = {
            'head': {'enabled': True, 'tubeIndex': 17},
            'nam': {'enabled': True, 'dualMode': False, 'fileA': '/data/artemis/houston/data/NAM/amp.nam'},
            'ir': {'enabled': False, 'cabFile': ''},
        }
        contents[path] = json.dumps(value)
        with zipfile.ZipFile(self.files / 'OLD_ARCHIVE.zip', 'w') as archive:
            for name, content in contents.items():
                archive.writestr(name, content)
        report = restore_archive('OLD_ARCHIVE.zip', inspect=True)
        self.assertEqual(report['legacyAmpCount'], 1)
        restore_archive('OLD_ARCHIVE.zip', merge=True, flatten=True)
        imported = json.loads((self.live / 'data/presets/clean/virtual-primary.json').read_text())['pedals'][0]
        self.assertEqual(imported['parameters'], value['pedals'][0]['parameters'])
        stages = imported['metadata']['amp_stage_config']
        self.assertEqual(stages['head'], {'enabled': True, 'tubeIndex': 17})
        self.assertTrue(stages['nam']['enabled'])
        self.assertEqual(Path(stages['nam']['fileA']).read_bytes(), b'model bytes')
