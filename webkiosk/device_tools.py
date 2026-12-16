"""Local touchscreen adapters for the device utilities."""
import json
from pathlib import Path
import subprocess
import sys
import threading

ROOT = Path(__file__).resolve().parents[1]


from appman.bin.prod_to_dev import source_identity, UNAVAILABLE


def source_allowed(*, opening=False):
    try:
        source_identity(opening=opening)
        return True
    except RuntimeError:
        return False


class DeviceTools:
    def __init__(self):
        self.lock = threading.RLock()
        self.shuttle = None
        self.invitation = {}
        self.wizard = None

    def read_invitation(self, process):
        for line in process.stdout:
            try:
                info = json.loads(line)
            except ValueError:
                info = {'message': line.strip()}
            with self.lock:
                if process is self.shuttle:
                    self.invitation = info
        process.wait()

    def start_process(self, args, reserve_storage, **options):
        release = reserve_storage() if reserve_storage else None
        try:
            process = subprocess.Popen(args, text=True, stdout=subprocess.PIPE, **options)
        except Exception:
            if release:
                release()
            raise
        if release:
            def watch():
                process.wait()
                release()
            threading.Thread(target=watch, daemon=True).start()
        return process

    def request(self, tool, action, body, reserve_storage=None):
        with self.lock:
            if tool == 'vnc' and action in ('start', 'stop', 'status'):
                from appman.bin import vnc
                return vnc.action(action)
            if tool == 'shuttle' and action in ('start', 'stop', 'status'):
                active = self.shuttle is not None and self.shuttle.poll() is None
                if action == 'stop' and active:
                    self.shuttle.terminate()
                    self.shuttle.wait(timeout=5)
                    self.invitation = {}
                if action == 'start' and not active:
                    self.invitation = {'message': 'Preparing invitation…'}
                    self.shuttle = self.start_process([sys.executable, str(ROOT/'bin/shuttle.py'), '--launchpad'],
                                                      reserve_storage, stderr=subprocess.STDOUT)
                    threading.Thread(target=self.read_invitation, args=(self.shuttle,), daemon=True).start()
                active = self.shuttle is not None and self.shuttle.poll() is None
                return dict(active=active, **(self.invitation if active else
                            {'message': self.invitation.get('message', '')}))
            if tool == 'prod-to-dev':
                eligible = source_allowed(opening=action in ('eligibility', 'open'))
                if action == 'eligibility':
                    return {'eligible': eligible}
                if not eligible:
                    if self.wizard is not None and self.wizard.poll() is None:
                        self.wizard.stdin.close()
                    self.wizard = None
                    if action == 'close':
                        return {'closed': True}
                    raise ValueError(UNAVAILABLE)
                if action == 'close' and (self.wizard is None or self.wizard.poll() is not None):
                    return {'closed': True}
                if self.wizard is None or self.wizard.poll() is not None:
                    if action != 'open':
                        raise ValueError('Reopen the Prod to Dev wizard.')
                    self.wizard = self.start_process([sys.executable, str(ROOT/'appman/bin/prod_to_dev.py'), '--graphical'],
                                                     reserve_storage, stdin=subprocess.PIPE, start_new_session=True)
                self.wizard.stdin.write(json.dumps(dict(body, action=action)) + '\n')
                self.wizard.stdin.flush()
                line = self.wizard.stdout.readline()
                if not line:
                    raise ValueError('Unable to open Prod to Dev. Check whether another wizard is open.')
                result = json.loads(line)
                if result.get('closed'):
                    self.wizard.wait(timeout=5)
                if 'error' in result:
                    raise ValueError(result['error'])
                return result
            raise ValueError('Unknown device action.')
