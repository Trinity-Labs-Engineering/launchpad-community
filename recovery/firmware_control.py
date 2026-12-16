"""Coordinate recovery-shell firmware operations with its UART-owning terminal."""
from __future__ import annotations

import os
import json
import time
import urllib.request
from pathlib import Path
import socket
import socketserver
import subprocess
import sys
import threading

SOCKET_NAME = 'artemis-recovery-firmware.sock'


def socket_path() -> Path:
    return Path(os.environ.get('ARTEMIS_RECOVERY_FIRMWARE_SOCKET') or (Path(os.environ.get('XDG_RUNTIME_DIR', '/tmp')) / SOCKET_NAME))


def handle_command(command: str, *, ping, exclusive, helper: str, restored=lambda: None) -> str:
    if command == 'status':
        try:
            ping(timeout=0.2, retries=1)
            return 'ONLINE'
        except Exception as exc:
            return 'OFFLINE' if type(exc).__name__ == 'AcpTimeout' else 'UNKNOWN'
    if command != 'flash':
        return 'ERROR: unsupported operation'
    try:
        with exclusive():
            result = subprocess.run(['sudo', '-n', helper, 'flash-firmware'], text=True,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            if result.returncode:
                lines = [line.strip() for line in result.stdout.splitlines() if line.strip()]
                return 'ERROR: ' + (lines[-1][:160] if lines else 'firmware flash failed')
        ping(timeout=0.5, retries=3)
        restored()
        return 'OK'
    except Exception as exc:
        return 'ERROR: ' + str(exc).replace('\n', ' ')[:160]


class _Handler(socketserver.StreamRequestHandler):
    def handle(self):
        command = self.rfile.readline(64).decode('ascii', 'replace').strip()
        result = self.server.operation(command)
        self.wfile.write((result + '\n').encode())


class FirmwareControlServer:
    def __init__(self, operation):
        self.path = Path(os.environ.get('XDG_RUNTIME_DIR', '/tmp')) / f'artemis-recovery-firmware-{os.getpid()}.sock'
        self.path.unlink(missing_ok=True)
        self.server = socketserver.UnixStreamServer(str(self.path), _Handler)
        os.chmod(self.path, 0o600)
        self.server.operation = operation
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.path.unlink(missing_ok=True)


def request(command: str) -> str:
    path = os.environ.get('ARTEMIS_RECOVERY_FIRMWARE_SOCKET')
    if path:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(600 if command == 'flash' else 3)
            client.connect(path)
            client.sendall((command + '\n').encode())
            with client.makefile('r', encoding='utf-8') as stream:
                return stream.readline().strip()
    # The browser terminal shares Launchpad's UART owner. Ask Launchpad to
    # perform the handoff and flash instead of opening another serial client.
    port = int(os.environ.get('LAUNCHPAD_PORT', '8764'))
    base = f'http://127.0.0.1:{port}'
    def api(path, data=None):
        req = urllib.request.Request(base + path, data=data, headers={'Content-Type': 'application/json'})
        with urllib.request.urlopen(req, timeout=5) as response:
            return json.load(response)
    if command == 'status':
        status = api('/api/footswitch/status')['footswitch']
        if status.get('suspended') or not status.get('enabled'):
            return 'UNKNOWN'
        responding = status.get('firmwareResponding')
        return 'ONLINE' if responding is True else 'OFFLINE' if responding is False else 'UNKNOWN'
    if command != 'flash':
        return 'ERROR: unsupported operation'
    api('/api/updates/firmware/flash', b'{}')
    deadline = time.monotonic() + 600
    while time.monotonic() < deadline:
        firmware = api('/api/updates/status')['update']['firmware']
        if not firmware.get('active'):
            if firmware.get('state') == 'succeeded':
                for _ in range(20):
                    if request('status') == 'ONLINE':
                        return 'OK'
                    time.sleep(0.5)
                return 'ERROR: flashed firmware is not responding'
            return 'ERROR: ' + str(firmware.get('message') or 'firmware flash failed')[:160]
        time.sleep(0.5)
    return 'ERROR: firmware flash is still running; check Updates'


if __name__ == '__main__':
    try:
        print(request(sys.argv[1]))
    except (OSError, IndexError, ValueError, KeyError):
        print('UNKNOWN' if len(sys.argv) > 1 and sys.argv[1] == 'status' else 'ERROR: recovery firmware control unavailable')
