import os
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from webkiosk import recovery


class RecoveryTests(unittest.TestCase):
    def test_only_confirmed_good_alternate_can_reboot(self):
        target = {'name': 'rootfs.1', 'bootStatus': 'good', 'bundleVersion': '1.1.3'}
        status = {'available': True, 'booted': 'rootfs.0', 'slots': [target]}
        with patch.object(recovery.usb_transfer, 'rauc_slot_status', return_value=status), \
                patch.object(recovery, 'run') as run:
            for changed in [{'bootStatus': 'bad'}, {'bootStatus': ''}, {'installStatus': 'failed'}]:
                status['slots'] = [dict(target, **changed)]
                with self.assertRaises(RuntimeError):
                    recovery.rollback('rootfs.1')
            status['slots'] = [target]
            with self.assertRaises(RuntimeError):
                recovery.rollback('rootfs.0')
            run.assert_not_called()
            self.assertEqual(recovery.rollback_target()['version'], '1.1.3')
            recovery.rollback('rootfs.1')
            self.assertEqual(run.call_args.args[0][-2:], ['rollback', 'rootfs.1'])

    def test_offline_rebuild_validates_before_publish_and_keeps_browser_data(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, XDG_RUNTIME_DIR=temp):
            root = Path(temp)
            dist = root / 'ui/dist'
            ext = root / 'webkiosk/dismiss_extension'
            dist.mkdir(parents=True)
            ext.mkdir(parents=True)
            (dist / 'index.html').write_text('<script src="app.js"></script>')
            (dist / 'app.js').write_text('ready')
            for suffix in ('js', 'css'):
                (ext / ('onscreen-keyboard.' + suffix)).write_text('ready')
            archive = root / 'repair.tar.gz'
            with patch.object(recovery, 'ARCHIVE', archive):
                with tarfile.open(archive, 'w:gz') as payload:
                    payload.add(dist, 'ui/dist')
                    payload.add(ext, 'webkiosk/dismiss_extension')
                recovery.rebuild()
                current = recovery.runtime() / 'current'
                active = current.resolve()
                profile = recovery.runtime() / 'browser'
                (profile / 'Cookies').write_text('original')
                preserved = profile.resolve()
                recovery.fresh_profile()
                self.assertNotEqual(profile.resolve(), preserved)
                self.assertEqual((preserved / 'Cookies').read_text(), 'original')
                with tarfile.open(archive, 'w:gz'):
                    pass
                with self.assertRaises(RuntimeError):
                    recovery.rebuild()
                self.assertEqual(current.resolve(), active)
