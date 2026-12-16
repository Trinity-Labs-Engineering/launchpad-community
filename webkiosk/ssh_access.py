from __future__ import annotations
import os
import socket
from pathlib import Path
import subprocess

HELPER = Path('/usr/local/sbin/artemis-ssh-access')

def action(name: str, password: str = '') -> dict:
    if name not in {'status', 'enable', 'disable', 'reset', 'setup-password'}:
        raise ValueError('Invalid SSH action.')
    if not HELPER.is_file():
        return {'available': False, 'enabled': False, 'mode': '', 'message': 'SSH settings are unavailable on this system.'}
    command = [str(HELPER), name]
    if os.geteuid() != 0:
        command[:0] = ['sudo', '-n']
    try:
        result = subprocess.run(command, input=password, capture_output=True, text=True, timeout=20, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError('Unable to change SSH access.') from exc
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or 'Unable to change SSH access.')
    values = dict(line.split('=', 1) for line in result.stdout.splitlines() if '=' in line)
    if values.get('enabled') not in {'0', '1'}:
        raise RuntimeError('Unable to determine SSH service state.')
    return {'available': True, 'enabled': values['enabled'] == '1', 'disabledOnBoot': values.get('disabled_on_boot') == '1', 'mode': values.get('mode', ''), 'hostname': socket.getfqdn(),
            'passwordConfigured': values.get('password_configured', '1') == '1',
            'username': values.get('username', 'artemis-mod'),
            'minimumPasswordLength': int(values.get('minimum_password_length', '14'))}
