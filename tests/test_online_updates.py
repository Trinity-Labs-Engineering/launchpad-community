import hashlib
import io
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.error import HTTPError

from webkiosk.online_updates import BASE_URL, MANIFEST_URL, OnlineUpdateError, OnlineUpdateManager, bundle_url, installed_build_id, parse_manifest

DATA = b'bundle' * 100
BUILD_ID = '2026-10-01T18:50:46Z'

def manifest(**changes):
    return {'schema': 1, 'profile': 'standard', 'version': '1.1.2', 'build_id': BUILD_ID, 'compatible': 'artemis-cm5', 'bundle': {'url': 'releases/update.raucb', 'size': len(DATA), 'sha256': hashlib.sha256(DATA).hexdigest(), **changes}}

class Response(io.BytesIO):
    def __init__(self, data, length=None):
        super().__init__(data)
        self.headers = {} if length is None else {'Content-Length': str(length)}

class OnlineUpdatesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.finished = threading.Event()
        self.notes = self.root / 'release-notes.json'
        self.enterContext(patch('webkiosk.online_updates.installed_profile', return_value='standard'))
        self.notes.write_text(json.dumps({'version': '1.1.1', 'build_id': 'older-build'}))
        self.notes_patch = patch('webkiosk.online_updates._release_notes_file', return_value=self.notes)
        self.notes_patch.start()
        self.addCleanup(self.notes_patch.stop)
        self.opens = []
        def opener(url):
            self.opens.append(url)
            return Response(json.dumps(manifest()).encode()) if url == MANIFEST_URL else Response(DATA, len(DATA))
        self.manager = OnlineUpdateManager(on_finished=self.finished.set, opener=opener)

    def tearDown(self):
        self.manager.cancel(); self.wait(); self.tmp.cleanup()

    def wait(self):
        deadline = time.monotonic() + 3
        while self.manager.snapshot()['active'] and time.monotonic() < deadline:
            time.sleep(.005)
        self.assertFalse(self.manager.snapshot()['active'])
        return self.manager.snapshot()

    def checked(self):
        self.manager.check()
        self.assertEqual(self.wait()['state'], 'available')

    def test_manifest_and_origin_mapping(self):
        expected = BASE_URL + 'releases/update.raucb'
        self.assertEqual(parse_manifest(manifest())['url'], expected)
        self.assertEqual(bundle_url('https://artemis-os-standard-edition.s3.eu-north-1.amazonaws.com/releases/update.raucb'), expected)
        for url in ('https://evil.example/x.raucb', 'http://d36dq8nl4w1wca.cloudfront.net/x.raucb', '/%2e%2e/x.raucb', 'script.sh', 'https://user@d36dq8nl4w1wca.cloudfront.net/x.raucb'):
            with self.subTest(url=url), self.assertRaises(OnlineUpdateError): bundle_url(url)
        for changes in ({'size': -1}, {'size': True}, {'sha256': 'wrong'}):
            with self.assertRaises(OnlineUpdateError): parse_manifest(manifest(**changes))
        wrong = manifest(); wrong['compatible'] = 'other-device'
        with self.assertRaises(OnlineUpdateError): parse_manifest(wrong)

    def test_current_release_does_not_offer_download(self):
        # A changed display name must not change the identity of the build.
        self.notes.write_text(json.dumps({'version': 'renamed-release', 'build_id': BUILD_ID}))
        self.manager.check(); status = self.wait()
        self.assertEqual(status['state'], 'up_to_date')
        self.assertEqual(status['currentBuildId'], BUILD_ID)
        self.assertEqual(status['release']['buildId'], BUILD_ID)
        with self.assertRaises(OnlineUpdateError): self.manager.start(self.root)

    def test_same_name_with_new_build_is_current(self):
        self.notes.write_text(json.dumps({'version':'1.1.2','build_id':'other'}))
        self.manager.check()
        self.assertEqual(self.wait()['state'], 'up_to_date')
        status = self.manager.snapshot()
        self.assertEqual(status['currentVersion'], status['release']['version'])
        self.assertNotEqual(status['currentBuildId'], status['release']['buildId'])

    def test_numbered_bundles_compare_versions_and_reuse_the_boot_check(self):
        payload = {**manifest(), 'version': 'artemis_os_standard_V1.10.0'}
        for local, indicator in [('1.9.11', 'available'), ('1.10', 'current'), ('1.11.0', 'ahead')]:
            with self.subTest(local=local):
                self.notes.write_text(json.dumps({'version': local, 'build_id': 'other-build'}))
                self.manager._opener = lambda url: Response(json.dumps(payload).encode())
                self.manager.check()
                self.assertEqual(self.wait()['indicator'], indicator)
                self.assertEqual(self.manager.check(only_if_idle=True)['indicator'], indicator)
                if indicator != 'available':
                    with self.assertRaises(OnlineUpdateError):
                        self.manager.start(self.root)

    def test_successful_install_of_downloaded_bundle_marks_current(self):
        self.checked()
        self.manager.start(self.root)
        downloaded = self.wait()
        self.manager.installed_bundle('different.raucb')
        self.assertEqual(self.manager.snapshot()['state'], 'ready')
        self.manager.installed_bundle(downloaded['path'])
        self.assertEqual(self.manager.snapshot()['indicator'], 'current')
        self.assertEqual(self.manager.snapshot()['state'], 'up_to_date')

    def test_old_images_without_build_id_require_comparable_versions(self):
        self.notes.write_text(json.dumps({'version': '1.1.1'}))
        self.assertEqual(installed_build_id(), '')
        self.checked()
        for value in ({'version': 'bad'}, [], {}):
            self.notes.write_text(json.dumps(value))
            self.manager.check()
            self.assertEqual(self.wait()['indicator'], 'unknown')
            with self.assertRaises(OnlineUpdateError):
                self.manager.start(self.root)

    def test_sd_only_feed_and_downgrade(self):
        from webkiosk.online_updates import SD_MANIFEST_URL, version_number
        for prefix in ('artemis_os_sd_V','artemis_os_standard_V','V',''):
            for ext in ('.raucb', ''):
                self.assertGreater(version_number(prefix+'1.1.10'+ext), version_number('1.1.2'))
        with patch('webkiosk.online_updates.installed_profile', return_value='sd-production'):
            self.notes.write_text(json.dumps({'version':'artemis_os_sd_V1.1.10.raucb'}))
            self.manager.check()
            self.assertEqual(self.wait()['indicator'], 'unknown')
            self.assertEqual(self.opens, [SD_MANIFEST_URL])
            with self.assertRaises(OnlineUpdateError):
                parse_manifest({**manifest(), 'profile':'sd-production', 'version':'artemis_os_standard_V1.1.12'})
            self.manager._opener = lambda url: Response(json.dumps({**manifest(), 'profile':'sd-production'}).encode())
            self.manager.check()
            self.assertEqual(self.wait()['indicator'], 'ahead')

    def test_missing_or_invalid_manifest_id_never_falls_back_to_name(self):
        for build_id in (None, '', ' ', 123, True, 'bad\nid', 'x' * 161):
            with self.subTest(build_id=build_id):
                self.checked()
                payload = manifest()
                if build_id is None:
                    del payload['build_id']
                else:
                    payload['build_id'] = build_id
                original = self.manager._opener
                self.manager._opener = lambda url: Response(json.dumps(payload).encode())
                self.manager.check(); status = self.wait()
                self.assertEqual(status['state'], 'failed')
                self.assertIsNone(status['release'])
                self.assertIn('build_id', status['message'])
                with self.assertRaises(OnlineUpdateError): self.manager.start(self.root)
                self.manager._opener = original

    def test_verified_download_is_published_and_preserves_existing_files(self):
        existing = self.root / 'keep.raucb'; existing.write_bytes(b'keep')
        (self.root / '.wifi-update-abandoned.part').write_bytes(b'interrupted')
        self.checked(); self.manager.start(self.root); status = self.wait()
        self.assertEqual(status['state'], 'ready')
        self.assertEqual(status['progress'], 100)
        self.assertEqual(status['received'], len(DATA))
        self.assertEqual((self.root / status['path']).read_bytes(), DATA)
        self.assertEqual(existing.read_bytes(), b'keep')
        self.assertEqual(list(self.root.glob('*.part')), [])
        self.assertTrue(self.finished.is_set())
        self.assertEqual(self.opens, [MANIFEST_URL, BASE_URL + 'releases/update.raucb'])

    def test_invalid_downloads_never_become_installable(self):
        for data, length in ((b'corrupt', None), (DATA[:-1], None), (DATA + b'x', None), (DATA, len(DATA)+1)):
            with self.subTest(size=len(data), length=length):
                self.checked(); original = self.manager._opener
                self.manager._opener = lambda url: Response(data, length)
                self.manager.start(self.root)
                self.assertEqual(self.wait()['state'], 'failed')
                self.assertEqual(list(self.root.iterdir()), [self.notes])
                self.manager._opener = original

    def test_no_space_does_not_start_network_transfer(self):
        self.checked()
        with patch('webkiosk.online_updates.shutil.disk_usage', return_value=SimpleNamespace(free=0)), self.assertRaisesRegex(OnlineUpdateError, 'Not enough space'):
            self.manager.start(self.root)
        self.assertFalse(self.manager.snapshot()['active'])
        self.assertEqual(len(self.opens), 1)

    def test_progress_cancel_and_concurrency(self):
        data = b'a' * (512 * 1024)
        self.checked()
        self.manager._state['release'].update(size=len(data), sha256=hashlib.sha256(data).hexdigest())
        started, release = threading.Event(), threading.Event()
        class Paused(Response):
            def read(inner, size=-1):
                if inner.tell() > 0: started.set(); release.wait(2)
                return super().read(size)
        self.manager._opener = lambda url: Paused(data)
        self.manager.start(self.root)
        self.assertTrue(started.wait(1))
        self.assertEqual(self.manager.snapshot()['received'], 256 * 1024)
        self.assertEqual(self.manager.snapshot()['progress'], 50)
        self.assertEqual(list(self.root.glob('*.raucb')), [])
        with self.assertRaises(OnlineUpdateError): self.manager.check()
        with self.assertRaises(OnlineUpdateError): self.manager.start(self.root)
        self.manager.cancel(); release.set()
        self.assertEqual(self.wait()['state'], 'cancelled')
        self.assertEqual(list(self.root.iterdir()), [self.notes])
        self.assertTrue(self.finished.is_set())

    def test_check_failure_clears_previous_release(self):
        self.checked()
        def forbidden(url): raise HTTPError(url, 403, 'Forbidden', {}, None)
        self.manager._opener = forbidden
        self.manager.check(); status = self.wait()
        self.assertEqual(status['state'], 'failed')
        self.assertIsNone(status['release'])
        self.assertIn('403', status['message'])
