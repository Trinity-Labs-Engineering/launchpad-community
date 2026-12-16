from __future__ import annotations

import os
import re
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass

from webkiosk.launchpad_logging import append_json_log


# JACK channel 2 is the Artemis VL1/Bus A (physical-left) codec path and
# channel 1 is VL2/Bus B (physical-right). These tuples are logical L/R order.
PLAYBACK_PORTS = ("system:playback_2", "system:playback_1")
CAPTURE_PORTS = ("system:capture_2", "system:capture_1")
DEFAULT_BROWSER_CLIENT_HINTS = (
    "chromium",
    "chrome",
    "google-chrome",
    "brave",
    "vivaldi",
    "browser",
    "apulse",
    "alsa-jack",
    "pulse",
    "pipewire",
)
BLOCKED_BROWSER_PORT_TOKENS = (
    "system:",
    "capture_",
    "monitor",
    "input",
    "mic",
    "source",
)
BLOCKED_BROWSER_CAPTURE_TOKENS = (
    "system:",
    "playback_",
    "monitor",
    "output",
    "sink",
)
_monitor_lock = threading.Lock()
_monitor_thread: threading.Thread | None = None
_capture_monitor_lock = threading.Lock()
_capture_monitor_thread: threading.Thread | None = None


@dataclass(frozen=True)
class AudioRouteResult:
    ok: bool
    message: str
    connections_made: int = 0


def disconnect_houston_guitarix_routes() -> AudioRouteResult:
    """Isolate resident Houston engines from the kiosk JACK graph."""

    available, detail = jack_available()
    if not available:
        return AudioRouteResult(False, detail or "JACK is not available.")
    if not _jack_tool("jack_disconnect"):
        return AudioRouteResult(False, "jack_disconnect is not available.")

    names = (
        os.getenv("HOUSTON_GUITARIX_JACK_NAME_A", "houston_vl1").strip() or "houston_vl1",
        os.getenv("HOUSTON_GUITARIX_JACK_NAME_B", "houston_vl2").strip() or "houston_vl2",
    )
    engine_clients = {f"{name}_{stage}" for name in names for stage in ("amp", "fx")}
    try:
        connections = _connection_map(required=True)
    except RuntimeError as exc:
        return AudioRouteResult(False, str(exc))
    visited: set[tuple[str, str]] = set()
    disconnected = 0
    failures: list[str] = []
    for source, peers in connections.items():
        for peer in peers:
            if _client_name(source) not in engine_clients and _client_name(peer) not in engine_clients:
                continue
            edge = tuple(sorted((source, peer)))
            if edge in visited:
                continue
            visited.add(edge)
            try:
                result = _run(["jack_disconnect", source, peer])
                if result.returncode != 0:
                    result = _run(["jack_disconnect", peer, source])
            except Exception as exc:
                failures.append(f"{source} -> {peer}: {exc}")
                continue
            if result.returncode == 0:
                disconnected += 1
            else:
                failures.append(f"{source} -> {peer}: {(result.stderr or result.stdout).strip()}")

    if visited:
        try:
            remaining = _connection_map(required=True)
        except RuntimeError as exc:
            return AudioRouteResult(False, str(exc), disconnected)
        if any(peers and _client_name(port) in engine_clients for port, peers in remaining.items()):
            failures.append("Houston Guitarix is still connected to JACK.")
        else:
            # A peer can disappear between enumeration and disconnection.
            failures.clear()

    append_json_log("audio-route", "houston_guitarix_routes_disconnected", count=disconnected, failures=failures)
    if failures:
        return AudioRouteResult(False, "Could not disconnect all Houston Guitarix JACK routes.", disconnected)
    return AudioRouteResult(True, "Houston Guitarix JACK routes disconnected.", disconnected)


def _run(args: list[str], timeout: float = 2.0) -> subprocess.CompletedProcess[str]:
    return subprocess.run(args, check=False, capture_output=True, text=True, timeout=timeout,
                          env={**os.environ, "JACK_NO_START_SERVER": "1"})


def _jack_tool(name: str) -> str | None:
    return shutil.which(name)


def _clean_jack_detail(detail: str) -> str:
    lowered = detail.lower()
    if "jack server is not running" in lowered or "cannot connect to server" in lowered:
        return "JACK is not running yet."
    lines = [line.strip() for line in detail.splitlines() if line.strip()]
    return lines[-1] if lines else "JACK is not running yet."


def jack_available() -> tuple[bool, str | None]:
    if not _jack_tool("jack_lsp"):
        return False, "jack_lsp is not available."
    try:
        completed = _run(["jack_lsp"], timeout=1.2)
    except Exception as exc:
        return False, f"Unable to query JACK: {exc}"
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout).strip()
        return False, _clean_jack_detail(detail)
    return True, None


def list_jack_ports() -> list[str]:
    completed = _run(["jack_lsp"], timeout=2.0)
    if completed.returncode != 0:
        return []
    return [line.strip() for line in completed.stdout.splitlines() if line.strip()]


def _port_properties() -> dict[str, set[str]]:
    if not _jack_tool("jack_lsp"):
        return {}
    try:
        completed = _run(["jack_lsp", "-p"], timeout=2.0)
    except Exception:
        return {}
    if completed.returncode != 0:
        return {}

    properties: dict[str, set[str]] = {}
    current_port: str | None = None
    for raw_line in completed.stdout.splitlines():
        if not raw_line.strip():
            continue
        if raw_line[:1].isspace():
            if current_port is None:
                continue
            detail = raw_line.strip().lower()
            if detail.startswith("properties:"):
                detail = detail.split(":", 1)[1]
            for token in re.split(r"[\s,]+", detail):
                cleaned = token.strip()
                if cleaned:
                    properties.setdefault(current_port, set()).add(cleaned)
            continue
        current_port = raw_line.strip()
        properties.setdefault(current_port, set())
    return properties


def _connection_map(*, required: bool = False) -> dict[str, set[str]]:
    try:
        completed = _run(["jack_lsp", "-c"], timeout=2.0)
        if completed.returncode != 0 or not completed.stdout.strip():
            raise RuntimeError("JACK returned no connection graph.")
    except (OSError, subprocess.SubprocessError, RuntimeError) as exc:
        if required:
            raise RuntimeError("Could not verify the JACK connections.") from exc
        return {}

    connections: dict[str, set[str]] = {}
    current_port: str | None = None
    for raw_line in completed.stdout.splitlines():
        if not raw_line.strip():
            continue
        if raw_line[:1].isspace():
            if current_port:
                connections.setdefault(current_port, set()).add(raw_line.strip())
            continue
        current_port = raw_line.strip()
        connections.setdefault(current_port, set())
    return connections


def _graph_snapshot(ports: list[str] | None = None) -> dict[str, object]:
    selected_ports = ports if ports is not None else list_jack_ports()
    properties = _port_properties()
    connections = _connection_map()
    return {
        "ports": selected_ports,
        "properties": {port: sorted(properties.get(port, set())) for port in selected_ports},
        "connections": {port: sorted(connections.get(port, set())) for port in selected_ports},
    }


def _client_hints() -> tuple[str, ...]:
    configured = [
        value.strip().lower()
        for value in os.getenv("LAUNCHPAD_BROWSER_JACK_CLIENT_HINTS", "").split(",")
        if value.strip()
    ]
    return tuple(configured or DEFAULT_BROWSER_CLIENT_HINTS)


def _playback_ports() -> tuple[str, str]:
    browser_configured = [
        value.strip()
        for value in os.getenv("LAUNCHPAD_BROWSER_JACK_PLAYBACK_PORTS", "").split(",")
        if value.strip()
    ]
    if len(browser_configured) >= 2:
        return browser_configured[0], browser_configured[1]
    physical = [
        value.strip()
        for value in os.getenv("LAUNCHPAD_JACK_PLAYBACK_PORTS", "").split(",")
        if value.strip()
    ]
    if len(physical) >= 2:
        return physical[1], physical[0]
    return PLAYBACK_PORTS


def _capture_ports() -> tuple[str, str]:
    browser_configured = [
        value.strip()
        for value in os.getenv("LAUNCHPAD_BROWSER_JACK_CAPTURE_PORTS", "").split(",")
        if value.strip()
    ]
    if len(browser_configured) >= 2:
        return browser_configured[0], browser_configured[1]
    physical = [
        value.strip()
        for value in os.getenv("LAUNCHPAD_JACK_CAPTURE_PORTS", "").split(",")
        if value.strip()
    ]
    if len(physical) >= 2:
        return physical[1], physical[1]
    return CAPTURE_PORTS[0], CAPTURE_PORTS[0]


def _client_name(port: str) -> str:
    return str(port).split(":", 1)[0]


def _is_jack_output_port(port: str, properties: dict[str, set[str]]) -> bool:
    port_properties = properties.get(port, set())
    if "input" in port_properties:
        return False
    if "output" in port_properties:
        return True
    return True


def _is_jack_input_port(port: str, properties: dict[str, set[str]]) -> bool:
    port_properties = properties.get(port, set())
    if "output" in port_properties:
        return False
    return "input" in port_properties


def _configured_browser_sources(ports: list[str]) -> tuple[str | None, str | None] | None:
    configured = [
        value.strip()
        for value in os.getenv("LAUNCHPAD_BROWSER_JACK_OUTPUT_PORTS", "").split(",")
        if value.strip()
    ]
    if not configured:
        return None
    available = set(ports)
    selected = [port for port in configured if port in available]
    if not selected:
        return None
    if len(selected) == 1:
        return selected[0], None
    return selected[0], selected[1]


def _configured_browser_capture_sinks(ports: list[str]) -> tuple[str | None, str | None] | None:
    configured_values = (os.getenv("LAUNCHPAD_BROWSER_JACK_INPUT_PORTS", ""),)
    configured = [
        value.strip()
        for raw_values in configured_values
        for value in raw_values.split(",")
        if value.strip()
    ]
    if not configured:
        return None
    available = set(ports)
    selected = [port for port in configured if port in available]
    if not selected:
        return None
    if len(selected) == 1:
        return selected[0], None
    return selected[0], selected[1]


def _is_browser_output_candidate(port: str, properties: dict[str, set[str]]) -> bool:
    lowered = port.lower()
    if any(blocked in lowered for blocked in BLOCKED_BROWSER_PORT_TOKENS):
        return False
    if not _is_jack_output_port(port, properties):
        return False
    return any(hint in lowered for hint in _client_hints())


def _is_browser_capture_candidate(port: str, properties: dict[str, set[str]]) -> bool:
    lowered = port.lower()
    if any(blocked in lowered for blocked in BLOCKED_BROWSER_CAPTURE_TOKENS):
        return False
    if not _is_jack_input_port(port, properties):
        return False
    return any(hint in lowered for hint in _client_hints())


def _channel_score(port: str, channel: int) -> int:
    lowered = port.lower()
    left_tokens = ("front-left", "output_fl", "out_fl", "_fl", ":fl", "left", "_l", ":l", "out_1", "output_1", "1")
    right_tokens = ("front-right", "output_fr", "out_fr", "_fr", ":fr", "right", "_r", ":r", "out_2", "output_2", "2")
    tokens = left_tokens if channel == 0 else right_tokens
    return sum(1 for token in tokens if token in lowered)


def _capture_channel_score(port: str, channel: int) -> int:
    lowered = port.lower()
    left_tokens = ("front-left", "input_fl", "in_fl", "_fl", ":fl", "left", "_l", ":l", "in_000", "input_0", "capture_1")
    right_tokens = ("front-right", "input_fr", "in_fr", "_fr", ":fr", "right", "_r", ":r", "in_001", "input_1", "capture_2")
    tokens = left_tokens if channel == 0 else right_tokens
    return sum(1 for token in tokens if token in lowered)


def _hint_score(port: str) -> int:
    lowered = port.lower()
    hints = _client_hints()
    for index, hint in enumerate(hints):
        if hint in lowered:
            return len(hints) - index
    return 0


def _best_stereo_pair(candidates: list[str], channel_score=_channel_score) -> tuple[str | None, str | None]:
    if not candidates:
        return None, None

    grouped: dict[str, list[str]] = {}
    for port in candidates:
        grouped.setdefault(_client_name(port), []).append(port)

    groups = sorted(
        grouped.values(),
        key=lambda group: (
            max(_hint_score(port) for port in group),
            len(group),
            -candidates.index(group[0]),
        ),
        reverse=True,
    )
    for group in groups:
        if len(group) < 2:
            continue
        left = max(group, key=lambda port: (channel_score(port, 0), -group.index(port)))
        right_candidates = [port for port in group if port != left]
        right = max(right_candidates, key=lambda port: (channel_score(port, 1), -group.index(port)))
        return left, right

    left = max(candidates, key=lambda port: (channel_score(port, 0), _hint_score(port), -candidates.index(port)))
    right = max(candidates, key=lambda port: (channel_score(port, 1), _hint_score(port), -candidates.index(port)))

    if left == right and len(candidates) > 1:
        left = candidates[0]
        right = candidates[1]
    return left, right


def _choose_browser_sources(
    ports: list[str],
    *,
    log_candidates: bool = True,
) -> tuple[str | None, str | None]:
    configured = _configured_browser_sources(ports)
    if configured is not None:
        if log_candidates:
            append_json_log("audio-route", "browser_sources_configured", sources=list(configured), ports=ports)
        return configured

    properties = _port_properties()
    candidates = [port for port in ports if _is_browser_output_candidate(port, properties)]
    if candidates:
        if log_candidates:
            append_json_log("audio-route", "browser_sources_hinted", candidates=candidates, ports=ports)
        return _best_stereo_pair(candidates)

    if log_candidates:
        append_json_log("audio-route", "browser_sources_missing_strict", ports=ports)
    return None, None


def _choose_browser_capture_sinks(ports: list[str], *, log_candidates: bool = True) -> tuple[str | None, str | None]:
    configured = _configured_browser_capture_sinks(ports)
    if configured is not None:
        if log_candidates:
            append_json_log("audio-route", "browser_capture_sinks_configured", sinks=list(configured), ports=ports)
        return configured

    properties = _port_properties()
    candidates = [port for port in ports if _is_browser_capture_candidate(port, properties)]
    if candidates:
        if log_candidates:
            append_json_log("audio-route", "browser_capture_sinks_hinted", candidates=candidates, ports=ports)
        return _best_stereo_pair(candidates, _capture_channel_score)

    if log_candidates:
        append_json_log("audio-route", "browser_capture_sinks_missing_strict", ports=ports)
    return None, None


def _connection_exists(connections: dict[str, set[str]], source: str, target: str) -> bool:
    return target in connections.get(source, set()) or source in connections.get(target, set())


def _connect_if_needed(
    source: str,
    target: str,
    connections: dict[str, set[str]],
    *,
    log_existing: bool = True,
) -> bool:
    if _connection_exists(connections, source, target):
        if log_existing:
            append_json_log("audio-route", "jack_connection_exists", source=source, target=target)
        return False
    if not _jack_tool("jack_connect"):
        append_json_log("audio-route", "jack_connect_unavailable", source=source, target=target)
        return False
    completed = _run(["jack_connect", source, target], timeout=2.0)
    if completed.returncode != 0 and not _connection_exists(connections, source, target):
        append_json_log(
            "audio-route",
            "jack_connect_error",
            source=source,
            target=target,
            returncode=completed.returncode,
            stdout=completed.stdout,
            stderr=completed.stderr,
        )
        return False
    connections.setdefault(source, set()).add(target)
    connections.setdefault(target, set()).add(source)
    append_json_log("audio-route", "jack_connected", source=source, target=target)
    return True


def ensure_browser_capture_route(log_state: bool = True) -> AudioRouteResult:
    available, detail = jack_available()
    if not available:
        if log_state:
            append_json_log("audio-route", "jack_capture_unavailable", detail=detail)
        return AudioRouteResult(False, detail or "JACK is not available.")

    ports = list_jack_ports()
    capture_ports = _capture_ports()
    missing_captures = [port for port in capture_ports if port not in ports]
    if missing_captures:
        if log_state:
            append_json_log("audio-route", "capture_ports_missing", missing=missing_captures, graph=_graph_snapshot(ports))
        return AudioRouteResult(False, f"Missing JACK capture ports: {', '.join(missing_captures)}.")

    left, right = _choose_browser_capture_sinks(ports, log_candidates=log_state)
    if not left and not right:
        if log_state:
            append_json_log("audio-route", "browser_capture_sinks_missing", graph=_graph_snapshot(ports))
        return AudioRouteResult(False, "Browser JACK capture input ports are not visible yet.")

    connections = _connection_map()
    made = 0
    if left:
        made += int(_connect_if_needed(capture_ports[0], left, connections, log_existing=log_state))
    if right:
        made += int(_connect_if_needed(capture_ports[1], right, connections, log_existing=log_state))
    elif left:
        made += int(_connect_if_needed(capture_ports[1], left, connections, log_existing=log_state))

    if made:
        append_json_log("audio-route", "browser_capture_route_connected", left=left, right=right, capturePorts=capture_ports, connectionsMade=made, graph=_graph_snapshot())
        return AudioRouteResult(True, f"Browser capture routed from {capture_ports[0]} and {capture_ports[1]}.", made)
    if log_state:
        append_json_log("audio-route", "browser_capture_route_already_connected", left=left, right=right, capturePorts=capture_ports, graph=_graph_snapshot())
    return AudioRouteResult(True, "Browser capture JACK route is already connected.", 0)


def ensure_browser_audio_route(log_state: bool = True) -> AudioRouteResult:
    available, detail = jack_available()
    if not available:
        if log_state:
            append_json_log("audio-route", "jack_unavailable", detail=detail)
        return AudioRouteResult(False, detail or "JACK is not available.")

    ports = list_jack_ports()
    playback_ports = _playback_ports()
    missing_playbacks = [port for port in playback_ports if port not in ports]
    if missing_playbacks:
        if log_state:
            append_json_log("audio-route", "playback_ports_missing", missing=missing_playbacks, graph=_graph_snapshot(ports))
        return AudioRouteResult(False, f"Missing JACK playback ports: {', '.join(missing_playbacks)}.")

    left, right = _choose_browser_sources(ports, log_candidates=log_state)
    if not left and not right:
        if log_state:
            append_json_log("audio-route", "browser_sources_missing", graph=_graph_snapshot(ports))
        return AudioRouteResult(False, "Browser JACK output ports are not visible yet.")

    connections = _connection_map()
    made = 0
    if left:
        made += int(_connect_if_needed(left, playback_ports[0], connections, log_existing=log_state))
    if right:
        made += int(_connect_if_needed(right, playback_ports[1], connections, log_existing=log_state))
    elif left:
        made += int(_connect_if_needed(left, playback_ports[1], connections, log_existing=log_state))

    if made:
        append_json_log("audio-route", "browser_route_connected", left=left, right=right, playbackPorts=playback_ports, connectionsMade=made, graph=_graph_snapshot())
        return AudioRouteResult(True, f"Browser audio routed to {playback_ports[0]} and {playback_ports[1]}.", made)
    if log_state:
        append_json_log("audio-route", "browser_route_already_connected", left=left, right=right, playbackPorts=playback_ports, graph=_graph_snapshot())
    return AudioRouteResult(True, "Browser audio JACK route is already connected.", 0)


def _monitor_worker(duration_seconds: float, interval_seconds: float) -> None:
    deadline = None if duration_seconds <= 0 else time.monotonic() + duration_seconds
    last_result: AudioRouteResult | None = None
    while deadline is None or time.monotonic() < deadline:
        last_result = ensure_browser_audio_route(log_state=False)
        time.sleep(interval_seconds)

    if last_result is not None:
        append_json_log("audio-route", "browser_monitor_timeout", lastMessage=last_result.message, graph=_graph_snapshot())


def _capture_monitor_worker(duration_seconds: float, interval_seconds: float) -> None:
    deadline = None if duration_seconds <= 0 else time.monotonic() + duration_seconds
    last_result: AudioRouteResult | None = None
    while deadline is None or time.monotonic() < deadline:
        last_result = ensure_browser_capture_route(log_state=False)
        time.sleep(interval_seconds)

    if last_result is not None:
        append_json_log("audio-route", "browser_capture_monitor_timeout", lastMessage=last_result.message, graph=_graph_snapshot())


def start_browser_capture_monitor(duration_seconds: float = 0.0, interval_seconds: float = 1.5) -> AudioRouteResult:
    result = ensure_browser_capture_route()

    global _capture_monitor_thread
    with _capture_monitor_lock:
        if _capture_monitor_thread is not None and _capture_monitor_thread.is_alive():
            return AudioRouteResult(True, "Browser capture JACK monitor is already armed.")
        _capture_monitor_thread = threading.Thread(
            target=_capture_monitor_worker,
            args=(duration_seconds, interval_seconds),
            daemon=True,
        )
        _capture_monitor_thread.start()
    append_json_log("audio-route", "browser_capture_monitor_armed", durationSeconds=duration_seconds, intervalSeconds=interval_seconds, initialMessage=result.message)
    return AudioRouteResult(True, f"{result.message} Browser capture JACK monitor armed.", result.connections_made)


def start_browser_audio_monitor(duration_seconds: float = 0.0, interval_seconds: float = 1.5) -> AudioRouteResult:
    result = ensure_browser_audio_route()
    capture_result = start_browser_capture_monitor(duration_seconds, interval_seconds)

    global _monitor_thread
    with _monitor_lock:
        if _monitor_thread is not None and _monitor_thread.is_alive():
            return AudioRouteResult(True, "Browser audio JACK monitor is already armed.")
        _monitor_thread = threading.Thread(
            target=_monitor_worker,
            args=(duration_seconds, interval_seconds),
            daemon=True,
        )
        _monitor_thread.start()
    append_json_log("audio-route", "browser_monitor_armed", durationSeconds=duration_seconds, intervalSeconds=interval_seconds, initialMessage=result.message)
    append_json_log(
        "audio-route",
        "browser_audio_monitor_capture_state",
        playbackMessage=result.message,
        captureMessage=capture_result.message,
        captureConnectionsMade=capture_result.connections_made,
    )
    return AudioRouteResult(True, f"{result.message} Browser audio JACK monitor armed.", result.connections_made)
