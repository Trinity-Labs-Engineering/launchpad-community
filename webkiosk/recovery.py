"""Recovery operations shared by the kiosk and its standalone fallback."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from webkiosk import usb_transfer

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = Path('/usr/share/artemis/launchpad.tar.gz')


def runtime():
    return Path(os.environ.get('XDG_RUNTIME_DIR') or f'/run/user/{os.getuid()}') / 'artemis-repair'


def rollback_target():
    status = usb_transfer.rauc_slot_status()
    current = status.get('booted')
    target = {'rootfs.0': 'rootfs.1', 'rootfs.1': 'rootfs.0'}.get(current)
    if not status.get('available') or not target:
        raise RuntimeError(status.get('message') or 'Unable to identify the running system.')
    slots = {item['name']: item for item in status['slots']}
    other = slots.get(target, {})
    if other.get('bootStatus') != 'good' or other.get('installStatus') == 'failed':
        raise RuntimeError('No verified system is available in the other slot.')
    return {'current': current, 'target': target, 'version': other.get('bundleVersion', '')}


def run(command, timeout=30, **options):
    result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            timeout=timeout, **options)
    if result.returncode:
        lines = result.stdout.decode(errors='replace').strip().splitlines()
        raise RuntimeError(lines[-1][:240] if lines else 'The recovery operation failed.')
    return result.stdout


def rollback(target):
    if target != rollback_target()['target']:
        raise RuntimeError('The selected system changed. Check the slots again.')
    run(usb_transfer._command('rollback', target), timeout=60)
    return 'Restarting Artemis…'


def fresh_profile():
    # A private profile for this boot only. Never remove cookies or sign-ins.
    base = runtime()
    base.mkdir(parents=True, exist_ok=True)
    profile = Path(tempfile.mkdtemp(dir=base, prefix='profile-'))
    link = profile / 'next'
    link.symlink_to(profile)
    link.replace(base / 'browser')
    return 'Fresh browser ready. Return to Launchpad to use it until restart.'


def rebuild(*, source=False):
    if source:
        # build.sh enforces the image source policy, including writable mounts.
        run([ROOT / 'bin/build.sh'], timeout=1200)
        return 'Launchpad rebuilt from source. Return to Launchpad.'
    if not ARCHIVE.is_file():
        raise RuntimeError('This system has no bundled repair copy. Try a fresh browser or rollback.')
    base = runtime()
    base.mkdir(parents=True, exist_ok=True)
    # Publish only a complete, validated tree. The root partition may be read-only.
    stage = Path(tempfile.mkdtemp(dir=base, prefix='assets-'))
    run(['tar', '-xzf', ARCHIVE, '-C', stage])
    run([sys.executable, ROOT / 'bin/validate_assets.py', stage / 'ui/dist',
         stage / 'webkiosk/dismiss_extension'])
    link = stage / 'next'
    link.symlink_to(stage)
    link.replace(base / 'current')
    fresh_profile()
    return 'Launchpad rebuilt for this boot. Return to Launchpad to open it with a fresh browser.'
