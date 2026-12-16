from contextlib import contextmanager
import importlib.util
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

spec = importlib.util.spec_from_file_location('firmware_control', Path(__file__).resolve().parents[1] / 'recovery/firmware_control.py')
control = importlib.util.module_from_spec(spec)
spec.loader.exec_module(control)


class RecoveryFirmwareControlTests(unittest.TestCase):
    def test_status_requires_response_and_distinguishes_unknown(self):
        class AcpTimeout(Exception): pass
        self.assertEqual(control.handle_command('status', ping=Mock(), exclusive=None, helper='helper'), 'ONLINE')
        self.assertEqual(control.handle_command('status', ping=Mock(side_effect=AcpTimeout()), exclusive=None, helper='helper'), 'OFFLINE')
        self.assertEqual(control.handle_command('status', ping=Mock(side_effect=OSError('UART busy')), exclusive=None, helper='helper'), 'UNKNOWN')

    def test_flash_releases_uart_and_checks_response(self):
        calls = []
        @contextmanager
        def exclusive():
            calls.append('released')
            yield
            calls.append('restored')
        def ping(**kwargs): calls.append('ping')
        def run(*args, **kwargs):
            calls.append('flash')
            return subprocess.CompletedProcess(args, 0, '')
        with patch.object(control.subprocess, 'run', side_effect=run):
            result = control.handle_command('flash', ping=ping, exclusive=exclusive, helper='/helper', restored=lambda: calls.append('subscribe'))
        self.assertEqual(result, 'OK')
        self.assertEqual(calls, ['released', 'flash', 'restored', 'ping', 'subscribe'])

    def test_failed_flash_reports_error(self):
        @contextmanager
        def exclusive(): yield
        failed = subprocess.CompletedProcess([], 1, 'flasher: UART busy\n')
        ping = Mock()
        with patch.object(control.subprocess, 'run', return_value=failed):
            result = control.handle_command('flash', ping=ping, exclusive=exclusive, helper='/helper')
        self.assertEqual(result, 'ERROR: flasher: UART busy')
        ping.assert_not_called()

    def test_socket_round_trip_and_cleanup(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {'XDG_RUNTIME_DIR': directory}):
            server = control.FirmwareControlServer(lambda command: 'ONLINE' if command == 'status' else 'OK')
            try:
                with patch.dict(os.environ, {'ARTEMIS_RECOVERY_FIRMWARE_SOCKET': str(server.path)}):
                    self.assertEqual(control.request('status'), 'ONLINE')
                self.assertEqual(server.path.stat().st_mode & 0o777, 0o600)
            finally:
                server.close()
            self.assertFalse(server.path.exists())


if __name__ == '__main__': unittest.main()
