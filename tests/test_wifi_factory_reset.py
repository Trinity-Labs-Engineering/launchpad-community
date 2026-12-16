import unittest
from unittest.mock import patch

from webkiosk import wifi_manager


class WifiFactoryResetTests(unittest.TestCase):
    def test_removes_only_wifi_connections_by_uuid(self):
        with patch.object(wifi_manager.shutil, "which", return_value="/usr/bin/nmcli"), \
             patch.object(wifi_manager, "_run_command", side_effect=[
                 (0, "uuid-1:802-11-wireless\nuuid-2:ethernet\nuuid-3:wifi", ""),
                 (0, "", ""), (0, "", ""),
             ]) as run:
            wifi_manager.forget_all_wifi()
        self.assertEqual(run.call_args_list[1].args[0][-1], "uuid-1")
        self.assertEqual(run.call_args_list[2].args[0][-1], "uuid-3")
        self.assertEqual(run.call_count, 3)

    def test_errors_are_reported(self):
        with patch.object(wifi_manager.shutil, "which", return_value="/usr/bin/nmcli"), \
             patch.object(wifi_manager, "_run_command", return_value=(1, "", "denied")):
            with self.assertRaisesRegex(RuntimeError, "denied"):
                wifi_manager.forget_all_wifi()
