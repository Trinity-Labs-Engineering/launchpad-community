from __future__ import annotations

import unittest
from unittest.mock import patch

from webkiosk import wifi_manager


class WifiManagerTests(unittest.TestCase):
    def test_internet_status_rejects_a_disconnected_wifi_device_without_probing(self) -> None:
        with (
            patch.object(
                wifi_manager,
                "current_wifi_status",
                return_value={"ok": True, "connected": False, "device": "wlan0"},
            ),
            patch.object(wifi_manager.socket, "create_connection") as connect,
        ):
            result = wifi_manager.internet_connection_status()

        self.assertFalse(result["ok"])
        self.assertFalse(result["connected"])
        self.assertIn("Connect Artemis to Wi-Fi", result["message"])
        connect.assert_not_called()

    def test_internet_status_uses_networkmanager_full_connectivity(self) -> None:
        with (
            patch.object(
                wifi_manager,
                "current_wifi_status",
                return_value={"ok": True, "connected": True, "device": "wlan0"},
            ),
            patch.object(wifi_manager.shutil, "which", return_value="/usr/bin/nmcli"),
            patch.object(wifi_manager, "_run_command", return_value=(0, "full", "")) as run_command,
            patch.object(wifi_manager.socket, "create_connection") as connect,
        ):
            result = wifi_manager.internet_connection_status()

        self.assertTrue(result["ok"])
        run_command.assert_called_once_with(
            ["nmcli", "-t", "networking", "connectivity", "check"],
            timeout=2.0,
        )
        connect.assert_not_called()

    def test_internet_status_directs_captive_wifi_to_web_sign_in(self) -> None:
        with (
            patch.object(wifi_manager, "current_wifi_status", return_value={"connected": True}),
            patch.object(wifi_manager.shutil, "which", return_value="/usr/bin/nmcli"),
            patch.object(wifi_manager, "_run_command", return_value=(0, "portal", "")),
            patch.object(wifi_manager.socket, "create_connection") as connect,
        ):
            result = wifi_manager.internet_connection_status()
            self.assertFalse(result["ok"])
            self.assertIn("Web sign-in", result["message"])
            connect.assert_not_called()

    def test_internet_status_rejects_limited_wifi(self) -> None:
        with (
            patch.object(
                wifi_manager,
                "current_wifi_status",
                return_value={"ok": True, "connected": True, "device": "wlan0"},
            ),
            patch.object(wifi_manager.shutil, "which", return_value="/usr/bin/nmcli"),
            patch.object(wifi_manager, "_run_command", return_value=(0, "limited", "")),
            patch.object(wifi_manager.socket, "create_connection") as connect,
        ):
            result = wifi_manager.internet_connection_status()

        self.assertFalse(result["ok"])
        self.assertTrue(result["connected"])
        self.assertIn("Internet is unavailable", result["message"])
        connect.assert_not_called()

    def test_wifi_ip_address_reads_address_from_connected_wifi_device(self) -> None:
        with (
            patch.object(
                wifi_manager,
                "current_wifi_status",
                return_value={"ok": True, "connected": True, "device": "wlan0"},
            ),
            patch.object(wifi_manager.shutil, "which", side_effect=lambda command: "/usr/bin/" + command if command == "nmcli" else None),
            patch.object(wifi_manager, "_run_command", return_value=(0, "not-an-ip\n192.168.4.22/24", "")) as run_command,
        ):
            self.assertEqual(wifi_manager.wifi_ip_address(), "192.168.4.22")
            run_command.assert_called_once_with(
                ["nmcli", "-g", "IP4.ADDRESS", "device", "show", "wlan0"],
            )

    def test_wifi_ip_address_waits_for_connected_wifi_and_never_uses_other_interfaces(self) -> None:
        with patch.object(
            wifi_manager,
            "current_wifi_status",
            return_value={"ok": True, "connected": False, "device": "wlan0"},
        ), patch.object(wifi_manager, "_run_command") as run_command:
            self.assertEqual(wifi_manager.wifi_ip_address(), "")
            run_command.assert_not_called()

    def test_connect_retries_a_stale_networkmanager_profile(self) -> None:
        commands = [
            (1, "", "Error: 802-11-wireless-security.key-mgmt: property is missing"),
            (0, "", ""),
            (0, "Device 'wlan0' successfully activated", ""),
        ]
        with (
            patch.object(wifi_manager, "detect_wifi_interface", return_value="wlan0"),
            patch.object(wifi_manager.shutil, "which", side_effect=lambda command: "/usr/bin/nmcli" if command == "nmcli" else None),
            patch.object(wifi_manager, "_find_wifi_network", return_value={"ssid": "Studio", "security": "WPA2"}),
            patch.object(wifi_manager, "_run_command", side_effect=commands) as run_command,
        ):
            self.assertEqual(wifi_manager.connect_wifi("Studio", "secret"), {"ok": True, "message": "Connected to Studio."})
            self.assertEqual(run_command.call_count, 3)
            self.assertEqual(run_command.call_args_list[1].args[0], ["nmcli", "connection", "delete", "id", "Studio"])

    def test_forget_wifi_deletes_networkmanager_profile(self) -> None:
        with (
            patch.object(wifi_manager.shutil, "which", return_value="/usr/bin/nmcli"),
            patch.object(wifi_manager, "_run_command", return_value=(0, "Connection deleted", "")) as run_command,
        ):
            self.assertEqual(wifi_manager.forget_wifi("Studio"), {"ok": True, "message": "Forgot Studio."})
            run_command.assert_called_once_with(
                ["nmcli", "connection", "delete", "id", "Studio"],
                timeout=10.0,
            )
