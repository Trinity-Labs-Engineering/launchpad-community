from __future__ import annotations

import base64
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import patch

from webkiosk import packages
from webkiosk.terminal import TerminalSession


class PasswordTests(unittest.TestCase):
    def test_prompt_only_for_privileged_package_operations(self):
        with patch.object(packages, "system_allowed", return_value=False):
            for name in packages.DATA_PACKAGES:
                self.assertFalse(packages.requires_password(name, "install"))
        with patch.object(packages, "system_allowed", return_value=True):
            for name in ("btop", "vnc", "files", "steam"):
                self.assertTrue(packages.requires_password(name, "install"))
                self.assertFalse(packages.requires_password(name, "launch"))


class PackageTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name)
        script = self.home / "appman.sh"
        script.write_text('printf "action=%s key=%s flag=%s\\n" "$1" "$2" "$3"\nexit 7\n')
        script.with_name("REGISTRY.json").write_text(json.dumps({
            "test": {
                "title": "Test package",
                "check": 'test -f "$APPMAN_DIR/appman.sh"',
                "add": ["true"],
                "remove": ["true"],
                "notes": ["Setup note"],
            },
            "bundled": {"check": "true", "run": "true"},
            "missing": {"check": "false"},
        }))
        self.enterContext(patch.object(packages, "APPMAN", script))

    def test_catalog_reflects_registry_checks_and_supported_actions(self):
        catalog = {entry["key"]: entry for entry in packages.package_catalog()}
        self.assertTrue(catalog["test"]["installed"])
        self.assertEqual(catalog["test"]["actions"], ["install", "remove"])
        self.assertEqual(catalog["test"]["notes"], ["Setup note"])
        self.assertEqual(catalog["bundled"]["actions"], ["launch"])
        self.assertFalse(catalog["missing"]["installed"])

    def test_package_program_exits_without_starting_a_shell(self):
        finished = threading.Event()
        command = packages.package_command("test", "remove")
        session = TerminalSession(80, 24, home=self.home, program=command, on_finished=finished.set)
        self.addCleanup(session.close)
        self.assertTrue(finished.wait(3))
        result = session.poll(0)
        self.assertTrue(result["exited"])
        self.assertEqual(result["exitCode"], 7)
        self.assertEqual(base64.b64decode(result["data"]), b"action=remove key=test flag=--yes\r\n")

    def test_rejects_unknown_keys_and_actions(self):
        for key, action in (("test", "launch"), ("bundled", "remove"), ("--yes", "install"), ("test", "shell"), ("test", [])):
            with self.subTest(key=key, action=action), self.assertRaises(ValueError):
                packages.package_command(key, action)

    def test_read_only_actions_and_commands_agree(self):
        self.home.joinpath("REGISTRY.json").write_text(json.dumps({
            key: {"check": "false", "add": ["true"], "update": ["true"], "remove": ["true"]}
            for key in ("files", "steam", "future")
        }))
        with patch.object(packages, "system_allowed", return_value=False):
            entries = {row["key"]: row for row in packages.package_catalog()}
            for action in ("install", "update", "remove"):
                self.assertIn(action, entries["files"]["actions"])
                packages.package_command("files", action)
                for key in ("steam", "future"):
                    self.assertNotIn(action, entries[key]["actions"])
                    self.assertIn("writable standard", entries[key]["notes"][0])
                    with self.assertRaisesRegex(ValueError, "writable standard"):
                        packages.package_command(key, action)
        with patch.object(packages, "system_allowed", return_value=True):
            self.assertIn("add", packages.package_command("steam", "install"))
