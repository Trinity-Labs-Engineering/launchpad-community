import unittest
from unittest.mock import patch

from webkiosk import startup_timing


class StartupTimingTests(unittest.TestCase):
    def test_failed_stage_retains_boot_identity_and_monotonic_duration(self):
        with patch.object(startup_timing, 'append_json_log') as log, \
                patch.object(startup_timing.time, 'monotonic', side_effect=[10.0, 10.0, 10.125, 10.125]):
            with self.assertRaisesRegex(RuntimeError, 'unavailable'):
                with startup_timing.startup_span('audio.jack'):
                    raise RuntimeError('unavailable')
        self.assertEqual(log.call_count, 2)
        first, last = (call.kwargs for call in log.call_args_list)
        self.assertEqual(first['bootElapsedMs'], 10000)
        self.assertEqual(first['state'], 'started')
        self.assertEqual(last['state'], 'failed')
        self.assertEqual(last['durationMs'], 125)
        self.assertEqual(first['bootId'], last['bootId'])
        self.assertEqual(last['error'], 'unavailable')
