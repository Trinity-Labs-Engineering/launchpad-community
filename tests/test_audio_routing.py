from __future__ import annotations

import unittest
from unittest import mock

from webkiosk import audio_routing


class AudioRoutingTests(unittest.TestCase):
    def tearDown(self) -> None:
        audio_routing._monitor_thread = None
        audio_routing._capture_monitor_thread = None

    def test_return_to_launchpad_disconnects_both_guitarix_engines_only(self) -> None:
        connections = {
            "system:capture_2": {"houston_vl1_amp:in_0", "chromium:in_0"},
            "houston_vl1_amp:in_0": {"system:capture_2"},
            "houston_vl1_fx:out_0": {"system:playback_2"},
            "houston_vl2_fx:out_0": {"system:playback_1"},
            "chromium:out_0": {"system:playback_2"},
        }
        with (
            mock.patch("webkiosk.audio_routing.jack_available", return_value=(True, None)),
            mock.patch("webkiosk.audio_routing._jack_tool", return_value="jack_disconnect"),
            mock.patch("webkiosk.audio_routing._connection_map", side_effect=[connections, {"system:capture_2": {"chromium:in_0"}}]),
            mock.patch("webkiosk.audio_routing._run", return_value=mock.Mock(returncode=0)) as run,
            mock.patch("webkiosk.audio_routing.append_json_log"),
        ):
            result = audio_routing.disconnect_houston_guitarix_routes()

        self.assertTrue(result.ok)
        self.assertEqual(result.connections_made, 3)
        self.assertEqual(len(run.call_args_list), 3)
        self.assertFalse(any("chromium" in str(call.args) for call in run.call_args_list))

    def test_unreadable_or_still_connected_guitarix_graph_fails_handoff(self) -> None:
        connections = {"houston_vl1_fx:out_0": {"system:playback_1"}}
        with (
            mock.patch.object(audio_routing, "append_json_log"),
            mock.patch.object(audio_routing, "jack_available", return_value=(True, None)),
            mock.patch.object(audio_routing, "_jack_tool", return_value="jack_disconnect"),
            mock.patch.object(audio_routing, "_run", return_value=mock.Mock(returncode=1, stdout="", stderr="offline")),
        ):
            self.assertFalse(audio_routing.disconnect_houston_guitarix_routes().ok)
            with mock.patch.object(audio_routing, "_connection_map", return_value=connections):
                self.assertFalse(audio_routing.disconnect_houston_guitarix_routes().ok)

    def test_browser_source_discovery_never_falls_back_to_houston_meters(self) -> None:
        ports = [
            "houston_meter_pre:post_out_l",
            "houston_meter_pre:post_out_r",
            "houston_vl1_fx:out_0",
        ]
        properties = {port: {"output"} for port in ports}
        with (
            mock.patch("webkiosk.audio_routing._port_properties", return_value=properties),
            mock.patch("webkiosk.audio_routing.append_json_log"),
        ):
            selected = audio_routing._choose_browser_sources(ports)

        self.assertEqual(selected, (None, None))

    def test_browser_capture_discovery_never_falls_back_to_houston_ports(self) -> None:
        ports = [
            "houston_meter_pre:in_l",
            "houston_meter_pre:in_r",
            "houston_vl1_fx:in_0",
        ]
        properties = {port: {"input"} for port in ports}
        with (
            mock.patch("webkiosk.audio_routing._port_properties", return_value=properties),
            mock.patch("webkiosk.audio_routing.append_json_log"),
        ):
            selected = audio_routing._choose_browser_capture_sinks(ports)

        self.assertEqual(selected, (None, None))

    def test_browser_source_discovery_selects_one_chromium_stereo_client(self) -> None:
        ports = ["chromium.P.42:out_000", "chromium.P.42:out_001"]
        properties = {port: {"output"} for port in ports}
        with (
            mock.patch("webkiosk.audio_routing._port_properties", return_value=properties),
            mock.patch("webkiosk.audio_routing.append_json_log"),
        ):
            left, right = audio_routing._choose_browser_sources(ports)

        self.assertEqual({left, right}, set(ports))

    def test_browser_route_connects_logical_left_and_right_to_codec_vl1_and_vl2(self) -> None:
        ports = [
            "system:playback_1",
            "system:playback_2",
            "chromium.P.42:out_000",
            "chromium.P.42:out_001",
        ]
        with (
            mock.patch("webkiosk.audio_routing.jack_available", return_value=(True, None)),
            mock.patch("webkiosk.audio_routing.list_jack_ports", return_value=ports),
            mock.patch(
                "webkiosk.audio_routing._choose_browser_sources",
                return_value=("chromium.P.42:out_000", "chromium.P.42:out_001"),
            ),
            mock.patch("webkiosk.audio_routing._connection_map", return_value={}),
            mock.patch("webkiosk.audio_routing._connect_if_needed", return_value=True) as connect,
            mock.patch("webkiosk.audio_routing._graph_snapshot", return_value={}),
            mock.patch("webkiosk.audio_routing.append_json_log"),
        ):
            result = audio_routing.ensure_browser_audio_route()

        self.assertTrue(result.ok)
        self.assertEqual(
            [(call.args[0], call.args[1]) for call in connect.call_args_list],
            [
                ("chromium.P.42:out_000", "system:playback_2"),
                ("chromium.P.42:out_001", "system:playback_1"),
            ],
        )

    def test_physical_port_configuration_is_converted_to_logical_channel_order(self) -> None:
        with mock.patch.dict(
            "os.environ",
            {
                "LAUNCHPAD_JACK_PLAYBACK_PORTS": "codec:out1,codec:out2",
                "LAUNCHPAD_JACK_CAPTURE_PORTS": "codec:in1,codec:in2",
            },
            clear=True,
        ):
            self.assertEqual(audio_routing._playback_ports(), ("codec:out2", "codec:out1"))
            self.assertEqual(audio_routing._capture_ports(), ("codec:in2", "codec:in2"))

    def test_capture_routes_input_one_to_both_browser_channels(self) -> None:
        ports = ["system:capture_2", "chromium.C.42:in_000", "chromium.C.42:in_001"]
        properties = {port: {"input"} for port in ports[1:]}
        with (
            mock.patch.dict("os.environ", {}, clear=True),
            mock.patch("webkiosk.audio_routing.jack_available", return_value=(True, None)),
            mock.patch("webkiosk.audio_routing.list_jack_ports", return_value=ports),
            mock.patch("webkiosk.audio_routing._port_properties", return_value=properties),
            mock.patch("webkiosk.audio_routing._connection_map", return_value={}),
            mock.patch("webkiosk.audio_routing._connect_if_needed", return_value=True) as connect,
            mock.patch("webkiosk.audio_routing._graph_snapshot", return_value={}),
            mock.patch("webkiosk.audio_routing.append_json_log"),
        ):
            result = audio_routing.ensure_browser_capture_route()
        self.assertTrue(result.ok)
        self.assertEqual({(c.args[0], c.args[1]) for c in connect.call_args_list}, {
            ("system:capture_2", "chromium.C.42:in_000"),
            ("system:capture_2", "chromium.C.42:in_001"),
        })

    def test_monitor_keeps_polling_after_successful_route(self) -> None:
        successful = audio_routing.AudioRouteResult(True, "connected")
        with (
            mock.patch("webkiosk.audio_routing.time.monotonic", side_effect=[0.0, 0.0, 0.1, 0.2, 0.3]),
            mock.patch("webkiosk.audio_routing.time.sleep"),
            mock.patch("webkiosk.audio_routing.ensure_browser_audio_route", return_value=successful) as ensure,
            mock.patch("webkiosk.audio_routing._graph_snapshot", return_value={}),
            mock.patch("webkiosk.audio_routing.append_json_log"),
        ):
            audio_routing._monitor_worker(0.25, 0.01)

        self.assertEqual(ensure.call_count, 3)
        ensure.assert_called_with(log_state=False)

    def test_capture_monitor_keeps_polling_after_successful_route(self) -> None:
        successful = audio_routing.AudioRouteResult(True, "connected")
        with (
            mock.patch("webkiosk.audio_routing.time.monotonic", side_effect=[0.0, 0.0, 0.1, 0.2, 0.3]),
            mock.patch("webkiosk.audio_routing.time.sleep"),
            mock.patch("webkiosk.audio_routing.ensure_browser_capture_route", return_value=successful) as ensure,
            mock.patch("webkiosk.audio_routing._graph_snapshot", return_value={}),
            mock.patch("webkiosk.audio_routing.append_json_log"),
        ):
            audio_routing._capture_monitor_worker(0.25, 0.01)

        self.assertEqual(ensure.call_count, 3)
        ensure.assert_called_with(log_state=False)

    def test_monitor_is_armed_even_when_initial_route_is_connected(self) -> None:
        successful = audio_routing.AudioRouteResult(True, "connected")
        thread = mock.Mock()
        with (
            mock.patch("webkiosk.audio_routing.ensure_browser_audio_route", return_value=successful),
            mock.patch("webkiosk.audio_routing.start_browser_capture_monitor", return_value=successful),
            mock.patch("webkiosk.audio_routing.threading.Thread", return_value=thread),
            mock.patch("webkiosk.audio_routing.append_json_log"),
        ):
            result = audio_routing.start_browser_audio_monitor()

        self.assertTrue(result.ok)
        thread.start.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
