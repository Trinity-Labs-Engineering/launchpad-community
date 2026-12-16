import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


SOURCE = Path(__file__).resolve().parents[1]


class StartupAssetsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.app = self.root / "launchpad"
        self.dist = self.app / "ui/dist"
        self.extension = self.app / "webkiosk/dismiss_extension"
        for directory in (self.app / "bin", self.dist / "assets", self.extension):
            directory.mkdir(parents=True)
        shutil.copy(SOURCE / "start_launchpad.sh", self.app)
        shutil.copy(SOURCE / "bin/validate_assets.py", self.app / "bin")
        (self.app / "main.py").write_text("print('APP_STARTED')\n")
        (self.dist / "index.html").write_text(
            '<script type="module" src="/assets/app.js"></script>'
            '<link rel="stylesheet" href="/assets/app.css">'
        )
        for name in ("app.js", "app.css"):
            (self.dist / "assets" / name).write_text("built asset\n")
        for name in ("onscreen-keyboard.js", "onscreen-keyboard.css"):
            (self.extension / name).write_text("built keyboard\n")
        keyboard = self.root / "onscreen-keyboard/src/index.ts"
        keyboard.parent.mkdir(parents=True)
        keyboard.write_text("newer source\n")
        os.utime(keyboard, (2000000000, 2000000000))
        python = self.root / "python"
        python.write_text(
            '#!/bin/sh\n[ "$1" = - ] && exit 0\n'
            f'exec "{sys.executable}" "$@"\n'
        )
        python.chmod(0o755)
        build = self.app / "bin/build.sh"
        build.write_text('#!/bin/sh\nprintf "BUILD_CALLED\\n"\n')
        build.chmod(0o755)
        self.env = {
            **os.environ,
            "LAUNCHPAD_PYTHON_BIN": str(python),
            "HOME": str(self.root),
            "ARTEMIS_HOME": str(self.root),
            "ARTEMIS_HOUSTON_ROOT": str(self.root / "houston"),
            "HOUSTON_DATA_DIR": str(self.root / "data"),
            "ARTEMIS_USER_FILES_ROOT": str(self.root / "user-files"),
            "LAUNCHPAD_RUNTIME_BUILD": "0",
            "WAYLAND_DISPLAY": "",
        }

    def run_startup(self):
        return subprocess.run(
            ["bash", str(self.app / "start_launchpad.sh")],
            env=self.env, text=True, capture_output=True, timeout=10,
        )

    def test_packaged_assets_ignore_newer_source_and_start_offline(self):
        result = self.run_startup()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("APP_STARTED", result.stdout)
        self.assertNotIn("BUILD_CALLED", result.stdout)

    def test_missing_referenced_script_fails_without_building(self):
        (self.dist / "assets/app.js").unlink()
        result = self.run_startup()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("app.js", result.stderr)
        self.assertNotIn("BUILD_CALLED", result.stdout)

    def test_missing_keyboard_fails_without_building(self):
        (self.extension / "onscreen-keyboard.css").unlink()
        result = self.run_startup()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("onscreen-keyboard.css", result.stderr)
        self.assertNotIn("BUILD_CALLED", result.stdout)

    def test_empty_asset_fails_without_building(self):
        (self.dist / "assets/lazy.js").touch()
        result = self.run_startup()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("lazy.js", result.stderr)
        self.assertNotIn("BUILD_CALLED", result.stdout)

    def test_development_mode_still_rebuilds_newer_source(self):
        self.env["LAUNCHPAD_RUNTIME_BUILD"] = "1"
        result = self.run_startup()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("BUILD_CALLED", result.stdout)
        self.assertIn("APP_STARTED", result.stdout)


if __name__ == "__main__":
    unittest.main()
