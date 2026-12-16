from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import main
from webkiosk import audio_buffer


class AudioBufferTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.preference = self.root / "config/jack-buffer-size"
        self.active = 64
        env = patch.dict(os.environ, {"ARTEMIS_JACK_BUFFER_FILE": str(self.preference),
                                      "ARTEMIS_JACK_SERVICE_MANAGED": "1"})
        env.start()
        self.addCleanup(env.stop)
        self.jack = self.enterContext(patch.object(audio_buffer, "_jack", side_effect=self.fake_jack))

    def fake_jack(self, tool, *args):
        self.assertEqual(tool, "jack_bufsize")
        if args:
            self.active = int(args[0])
            return ""
        return str(self.active)

    def test_changes_live_and_saved_frames_in_both_directions(self):
        for frames in (32, 64):
            status = audio_buffer.save(frames)
            self.assertEqual(status["activeFrames"], frames)
            self.assertEqual(status["selectedFrames"], frames)
            self.assertFalse(status["restartRequired"])
            self.assertEqual(self.active, frames)
            self.assertEqual(self.preference.read_text(), f"{frames}\n")
        self.jack.reset_mock()
        audio_buffer.save(64)
        self.assertEqual(self.jack.call_count, 1)

    def test_strict_values_and_unavailable_system_never_write(self):
        for value in (None, True, 32.0, "64", 0, 128, 256, {}, []):
            with self.subTest(value=value), self.assertRaises(ValueError):
                audio_buffer.save(value)
        self.jack.assert_not_called()
        for response in ("", "unknown"):
            self.jack.side_effect = None
            self.jack.return_value = response
            self.assertFalse(audio_buffer.snapshot()["available"])
            with self.assertRaises(RuntimeError):
                audio_buffer.save(64)
        with patch.dict(os.environ, {"ARTEMIS_JACK_SERVICE_MANAGED": "0"}):
            self.jack.reset_mock()
            self.assertFalse(audio_buffer.snapshot()["available"])
            self.jack.assert_not_called()
        self.assertFalse(self.preference.exists())

    def test_failed_save_restores_live_size_and_preserves_preference(self):
        audio_buffer.save(64)
        with patch.object(audio_buffer.os, "replace", side_effect=OSError("read-only filesystem")):
            with self.assertRaises(OSError):
                audio_buffer.save(32)
        self.assertEqual(self.active, 64)
        self.assertEqual(self.preference.read_text(), "64\n")
        self.assertEqual(list(self.preference.parent.iterdir()), [self.preference])

    def test_unconfirmed_resize_does_not_commit(self):
        self.jack.side_effect = lambda *args: "64"
        with self.assertRaisesRegex(RuntimeError, "did not confirm"):
            audio_buffer.save(32)
        self.assertFalse(self.preference.exists())

    def test_timeout_after_resize_rolls_back(self):
        def resize_then_fail(tool, *args):
            result = self.fake_jack(tool, *args)
            if args == ("32",):
                raise RuntimeError("request timed out")
            return result
        self.jack.side_effect = resize_then_fail
        with self.assertRaisesRegex(RuntimeError, "timed out"):
            audio_buffer.save(32)
        self.assertEqual(self.active, 64)
        self.assertFalse(self.preference.exists())



    def test_api_persists_valid_choice_and_rejects_cross_origin(self):
        server = main.LaunchpadServer(("127.0.0.1", 0), main.LaunchpadRequestHandler, static_dir=self.root)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        url = f"http://127.0.0.1:{server.server_port}/api/system/audio-buffer"
        def request(frames, origin=""):
            req = Request(url, data=json.dumps({"frames": frames}).encode(), method="POST",
                          headers={"Content-Type": "application/json", "Origin": origin})
            try:
                response = urlopen(req, timeout=3)
            except HTTPError as exc:
                response = exc
            with response:
                return response.status, json.load(response)
        try:
            self.active = 32
            server.begin_storage_consumer("app:houston:1")
            self.assertEqual(request(64)[0], 409)
            self.assertEqual(self.active, 32)
            server.complete_storage_consumer("app:houston:1")
            self.assertEqual(request(64)[0], 200)
            with urlopen(url, timeout=3) as response:
                status = json.load(response)
                self.assertEqual(status["activeFrames"], 64)
                self.assertEqual(status["selectedFrames"], 64)
            self.assertEqual(request(128)[0], 400)
            self.assertEqual(request(32, "http://other.example")[0], 403)
            self.assertEqual(self.preference.read_text(), "64\n")
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)
