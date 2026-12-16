from __future__ import annotations

import base64
import json
import os
from pathlib import Path
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import main
from webkiosk.terminal import TerminalSession, terminal_available


class TerminalSessionTests(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.TemporaryDirectory()
        # Isolate shell startup and history from the real developer account.
        Path(self.home.name, '.bashrc').write_text("PS1='READY> '; HISTFILE=/dev/null\n")
        self.finished = threading.Event()
        self.session = TerminalSession(90, 30, home=Path(self.home.name), on_finished=self.finished.set)
        self.offset = 0
        self.read_until(b'READY> ')

    def tearDown(self):
        self.session.close()
        self.home.cleanup()

    def read_until(self, expected):
        output = b''
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            result = self.session.poll(self.offset)
            self.offset = result['next']
            output += base64.b64decode(result['data'])
            if expected in output:
                return output
        self.fail(f'Missing {expected!r} in {output!r}')

    def test_shell_home_tty_persistent_state_and_exit(self):
        self.session.write("printf '\\nHOME=%s CWD=%s\\n' \"$HOME\" \"$PWD\"; tty; export CHECK=works\r")
        output = self.read_until(b'READY> ')
        self.assertIn(f'HOME={self.home.name} CWD={self.home.name}'.encode(), output)
        self.assertIn(b'/dev/pts/', output)
        self.assertNotIn(b'no job control', output)
        self.session.write("printf '\\nVALUE=%s\\n' \"$CHECK\"\r")
        self.assertIn(b'VALUE=works', self.read_until(b'READY> '))
        self.session.write('exit\r')
        self.assertTrue(self.finished.wait(3))
        self.assertTrue(self.session.poll(self.offset)['exited'])
        self.assertEqual(self.session.process.returncode, 0)

    def test_resize(self):
        self.session.resize(101, 17)
        self.session.write('stty size\r')
        self.read_until(b'17 101')

    def test_initial_command_runs_before_interactive_shell(self):
        command = Path(self.home.name, 'initial-command.sh')
        command.write_text('#!/usr/bin/env bash\nprintf "INITIAL_COMMAND=%s\\n" "$PWD"\n')
        self.session.close()
        self.finished = threading.Event()
        self.session = TerminalSession(
            90,
            30,
            home=Path(self.home.name),
            on_finished=self.finished.set,
            initial_command=command,
        )
        self.offset = 0
        output = self.read_until(b'READY> ')
        self.assertIn(f'INITIAL_COMMAND={self.home.name}'.encode(), output)
        self.assertIn(b'Artemis exited with status 0', output)

    def test_interrupt_and_eof(self):
        self.session.write('sleep 20\r')
        time.sleep(0.1)
        self.session.write('\x03')
        self.read_until(b'READY> ')
        self.session.write('\x04')
        self.assertTrue(self.finished.wait(3))

    def test_utf8_and_ansi_output_is_preserved_and_replayable(self):
        self.session.write("printf '\\033[31mλ🎵\\033[0m\\n'\r")
        first = self.session.poll(self.offset)
        replay = self.session.poll(self.offset)
        self.assertTrue(base64.b64decode(replay['data']).startswith(base64.b64decode(first['data'])))
        self.assertIn('λ🎵'.encode(), base64.b64decode(replay['data']) + self.read_until(b'READY> '))

    def test_invalid_requests_and_abandoned_session_cleanup(self):
        for size in [(0, 2), (80, -1), (True, 20), ('80', 24), (501, 24)]:
            with self.assertRaises(ValueError):
                self.session.resize(*size)
        with self.assertRaises(ValueError):
            self.session.write('x' * 65537)
        with self.assertRaises(ValueError):
            self.session.poll(-1)
        with patch('webkiosk.terminal.LEASE_SECONDS', 0.01):
            self.assertTrue(self.finished.wait(3))
        self.assertIsNotNone(self.session.process.poll())

    def test_close_terminates_foreground_job(self):
        self.session.write('sleep 60\r')
        time.sleep(0.1)
        foreground = os.tcgetpgrp(self.session.master)
        self.session.close()
        self.assertTrue(self.finished.is_set())
        # A child can briefly remain a zombie awaiting its system reaper.
        stat = Path(f'/proc/{foreground}/stat')
        self.assertTrue(not stat.exists() or stat.read_text().split(') ')[1].startswith('Z'))

    def test_output_backpressure_preserves_large_output(self):
        with patch('webkiosk.terminal.BUFFER_LIMIT', 32768):
            self.session.write("printf '%*s' 131072 '' | tr ' ' x; printf '\\nDONE\\n'\r")
            time.sleep(0.2)
            with self.session.condition:
                self.assertLessEqual(len(self.session.buffer), 32768)
            output = self.read_until(b'\r\nDONE\r\n')
            self.assertIn(b'x' * 131072, output)


class TerminalApiTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.server = main.LaunchpadServer(('127.0.0.1', 0), main.LaunchpadRequestHandler, static_dir=Path(self.temp.name))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f'http://127.0.0.1:{self.server.server_port}'

    def tearDown(self):
        self.server.terminal.close()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(2)
        self.temp.cleanup()

    def request(self, action, body=None, headers=None, *, endpoint='terminal'):
        request = Request(f'{self.url}/api/{endpoint}/{action}',
            data=json.dumps(body or {}).encode(),
            headers={'Content-Type': 'application/json', 'Origin': self.url, **(headers or {})})
        try:
            response = urlopen(request, timeout=4)
        except HTTPError as exc:
            response = exc
        with response:
            return response.status, json.load(response)

    def test_password_setup_required_before_spawning_terminal_or_privileged_installer(self):
        with patch("main.terminal_available", return_value=True), patch(
                "main.ssh_access_action", return_value={"passwordConfigured": False}) as status:
            self.assertEqual(self.request("start"), (409, {"ok": False, "devicePasswordRequired": True,
                             "message": "Set a device password first."}))
            with patch("main.package_command", return_value=("bash",)), patch(
                    "main.requires_password", return_value=True):
                code, result = self.request("start", {"key":"btop","action":"install"}, endpoint="package-session")
                self.assertEqual(code, 409)
                self.assertTrue(result["devicePasswordRequired"])
            self.assertEqual(status.call_count, 2)

    def test_origin_host_and_profile_guards(self):
        for headers in [{'Origin': 'https://example.com'}, {'Origin': ''},
                        {'Origin': 'null'}, {'Origin': 'http://127.0.0.1:5173'},
                        {'Host': 'evil.example'}, {'Sec-Fetch-Site': 'cross-site'}]:
            self.assertEqual(self.request('start', headers=headers)[0], 403)
        with patch('main.terminal_available', return_value=False):
            self.assertEqual(self.request('start')[0], 403)
        with patch('webkiosk.terminal.os.geteuid', return_value=0):
            self.assertFalse(terminal_available())

    @unittest.skipIf(os.geteuid() == 0, 'requires an unprivileged account')
    def test_package_session_uses_its_own_local_api(self):
        endpoint = 'package-session'
        self.assertEqual(self.request('start', headers={'Origin': ''}, endpoint=endpoint)[0], 403)
        self.assertEqual(self.request('start', {'key': 'unknown', 'action': 'launch'}, endpoint=endpoint)[0], 400)
        command = ('/bin/bash', '-c', 'printf "package finished\n"')
        with patch.object(main.LaunchpadRequestHandler, '_require_application_storage', return_value={}), \
                patch('main.package_command', return_value=command) as resolve, \
                patch('main.terminal_available', return_value=False):
            status, result = self.request('start', {'key': 'example', 'action': 'update'}, endpoint=endpoint)
            self.assertEqual(status, 200, result)
            self.assertIsNone(self.server.terminal.session)
            session_id = result['sessionId']
            self.assertEqual(self.request('debug-mode', {'sessionId': session_id}, endpoint=endpoint)[0], 400)
            self.server.package_session.session.thread.join(3)
            status, output = self.request('poll', {'sessionId': session_id}, endpoint=endpoint)
            self.assertEqual(status, 200, output)
            self.assertTrue(output['exited'])
            self.assertEqual(output['exitCode'], 0)
            self.assertEqual(base64.b64decode(output['data']), b'package finished\r\n')
            self.assertFalse(self.server.storage_consumers)
            resolve.assert_called_once_with('example', 'update')

    @unittest.skipUnless(terminal_available(), 'requires the development account')
    def test_full_api_lifecycle_and_storage_lease(self):
        home = Path(self.temp.name)
        (home / '.bashrc').write_text("PS1='READY> '; HISTFILE=/dev/null\n")
        # Exercise both real menus without a device password or a sudo ticket.
        sudo = home / 'sudo'
        sudo.write_text('#!/bin/sh\n[ "$1" = -S ] && read -r password && [ "$password" = test-password ]\n')
        sudo.chmod(0o700)
        with patch.object(main.LaunchpadRequestHandler, '_require_application_storage', return_value={}), \
                patch('webkiosk.terminal.pwd.getpwuid', return_value=SimpleNamespace(pw_name='dev', pw_dir=str(home))), \
                patch.dict(os.environ, {'PATH': f'{home}:{os.environ["PATH"]}', 'APPMAN_STATE_DIR': str(home / 'appman')}):
            status, result = self.request('start', {'cols': 80, 'rows': 20})
        self.assertEqual(status, 200, result)
        session_id = result['sessionId']
        self.assertTrue(any(owner.startswith('app:terminal:') for owner in self.server.storage_consumers))
        self.assertEqual(self.request('input', {'sessionId': 'wrong', 'data': 'exit\r'})[0], 400)
        self.assertEqual(self.request('resize', {'sessionId': session_id, 'cols': 99, 'rows': 19})[0], 200)
        after = 0

        def read_until(expected):
            nonlocal after
            output = b''
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                status, result = self.request('poll', {'sessionId': session_id, 'after': after})
                self.assertEqual(status, 200, result)
                after = result['next']
                output += base64.b64decode(result['data'])
                if expected in output:
                    return
                if result['exited']:
                    break
            self.fail(f'Missing {expected!r} in {output[-1000:]!r}')

        def send(data):
            status, result = self.request('input', {'sessionId': session_id, 'data': data})
            self.assertEqual(status, 200, result)

        read_until(b'Device Password for Sudo:')
        send('test-password\r')
        read_until(b'AppMan')
        send('1')
        read_until(b'0-9 choose')
        send('0')
        read_until(b'AppMan')
        send('0')
        read_until(b'READY> ')
        send('exit\r')
        for _ in range(10):
            status, result = self.request('poll', {'sessionId': session_id, 'after': after})
            self.assertEqual(status, 200)
            after = result['next']
            if result['exited']:
                break
        self.assertTrue(result['exited'])
        self.server.terminal.session.thread.join(2)
        self.assertFalse(self.server.storage_consumers)

    @unittest.skipUnless(terminal_available(), 'requires the development account')
    def test_active_update_blocks_start(self):
        self.server.begin_storage_consumer('update:test')
        self.assertEqual(self.request('start')[0], 400)
        self.assertIsNone(self.server.terminal.session)


if __name__ == '__main__':
    unittest.main()
