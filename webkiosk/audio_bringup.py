from __future__ import annotations

import os
import hashlib
import re
import shlex
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass
from webkiosk import audio_buffer
from webkiosk.startup_timing import startup_span
from pathlib import Path
from typing import Any

from webkiosk.artemis_footswitch import (
    artemis_acp,
    artemis_fw_root,
    firmware_baudrate,
    firmware_client,
    firmware_retries,
    firmware_serial_port,
    firmware_timeout,
    restart_firmware_connection,
    set_launchpad_leds,
)
from webkiosk.data_paths import ensure_houston_user_dirs, houston_data_dir, launchpad_state_dir
from webkiosk.launchpad_logging import append_json_log
from webkiosk.settings import load_webkiosk_audio_mode, save_webkiosk_audio_mode


LAUNCHPAD_FIRMWARE_ROUTE_SLOTS = 242  # 10000;200: L1/VL1 on Bus A, L2/VL2 on Bus B.
LAUNCHPAD_FIRMWARE_ROUTE_MISC = 0xC0  # Bypass physical L1/L2; retain both virtual paths.
# Rev-E no longer attaches V1/V2 to the L1/L2 physical anchors.  Its legacy
# IOV markers must both say "bypassed", while the independent placements are
# set through VIRTUAL_ROUTE_SET.  Keep the Launchpad's two JACK paths at the
# heads of their respective buses, which is the direct equivalent of the old
# L1/VL1-on-A and L2/VL2-on-B startup route.
LAUNCHPAD_REV_E_V1_POSITION = "A_PRE"
LAUNCHPAD_REV_E_V2_POSITION = "B_PRE"
LAUNCHPAD_REV_E_VIRTUAL_POSITIONS = (1, 4)  # A_PRE, B_PRE in ACP 1.4.
REV_E_VIRTUAL_PLACEMENT_FEATURE = 0x0200


@dataclass(frozen=True)
class AudioStageResult:
    ok: bool
    stage: str
    message: str
    detail: str = ""


@dataclass(frozen=True)
class AudioVolumeResult:
    ok: bool
    message: str
    volume: int | None = None
    muted: bool | None = None


@dataclass(frozen=True)
class AudioModeResult:
    ok: bool
    message: str
    mode: str


@dataclass(frozen=True)
class FirmwareStateRecoveryResult:
    ok: bool
    message: str
    route: AudioStageResult
    volume: AudioVolumeResult
    leds: AudioStageResult
    reset: dict[str, Any]


def _clean_text(value: Any) -> str:
    return str(value or "").strip()


def _env_bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return _clean_text(value).lower() in {"1", "true", "yes", "on", "enabled"}


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return int(default)


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return float(default)


_volume_lock = threading.RLock()
_firmware_lock = threading.RLock()
_firmware_recovery_lock = threading.RLock()
_volume_percent = max(0, min(100, _env_int("LAUNCHPAD_VOLUME_BOOT_PERCENT", _env_int("LAUNCHPAD_ALSA_BOOT_VOLUME", 88))))
_volume_muted = False


def _run(command: list[str], *, timeout: float = 2.0) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["JACK_NO_START_SERVER"] = "1"
    return subprocess.run(
        command,
        check=False,
        capture_output=True,
        text=True,
        timeout=max(0.1, float(timeout)),
        env=env,
    )


def _log_dir() -> Path:
    path = houston_data_dir() / "logs" / "launchpad"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _normalize_audio_mode(mode: object | None) -> str:
    normalized = _clean_text(mode if mode is not None else load_webkiosk_audio_mode()).lower()
    if normalized not in {"mono", "stereo"}:
        raise ValueError("Webkiosk audio mode must be 'mono' or 'stereo'.")
    return normalized


def get_webkiosk_audio_mode() -> str:
    return _normalize_audio_mode(None)


def _firmware_supports_rev_e_virtual_placement(client: Any, acp: Any) -> bool:
    """Return whether the connected firmware owns virtual placement separately.

    Older firmware retains the paired L1/VL1 and L2/VL2 route bits. A failed
    query must not be mistaken for an older device.
    """

    get_caps = getattr(client, "get_caps", None)
    if not callable(get_caps):
        raise RuntimeError("Firmware client cannot query capabilities")
    caps = get_caps()
    if not isinstance(caps, dict):
        raise RuntimeError("Invalid firmware capabilities response")
    feature_bits = caps.get("feature_bits")
    if not isinstance(feature_bits, int):
        raise RuntimeError("Firmware capabilities lack feature bits")
    feature = getattr(acp, "FEATURE_VIRTUAL_PLACEMENT", REV_E_VIRTUAL_PLACEMENT_FEATURE)
    return bool(feature_bits & int(feature))


def _write_launchpad_firmware_audio_route(audio_mode: str) -> AudioStageResult:
    if not _env_bool("LAUNCHPAD_FIRMWARE_AUDIO_ROUTE", True):
        return AudioStageResult(True, "firmware-route", "Firmware audio route skipped.")

    acp = artemis_acp(artemis_fw_root())
    output_left, output_right = ("MIX", "MIX") if audio_mode == "mono" else ("BUSA", "BUSB")
    route_slots = _env_int("LAUNCHPAD_FIRMWARE_ROUTE_SLOTS", LAUNCHPAD_FIRMWARE_ROUTE_SLOTS)
    route_misc = _env_int("LAUNCHPAD_FIRMWARE_ROUTE_MISC", LAUNCHPAD_FIRMWARE_ROUTE_MISC)
    port = firmware_serial_port()
    baudrate = firmware_baudrate()
    timeout = _env_float("LAUNCHPAD_FIRMWARE_AUDIO_ROUTE_TIMEOUT_SECONDS", firmware_timeout(0.5))
    retries = _env_int("LAUNCHPAD_FIRMWARE_AUDIO_ROUTE_RETRIES", firmware_retries())
    with _firmware_lock:
        with firmware_client(
            fw_root=artemis_fw_root(),
            port=port,
            baudrate=baudrate,
            timeout=timeout,
            retries=retries,
        ) as client:
            rev_e_virtual_placement = _firmware_supports_rev_e_virtual_placement(client, acp)
            route_iov = int(
                acp.build_route_iov(
                    None,
                    input_a="A",
                    input_b="B",
                    left=output_left,
                    right=output_right,
                    # Rev-E requires both legacy virtual-anchor bits set.
                    v2_bypass=True if rev_e_virtual_placement else False,
                    v1_bypass=True if rev_e_virtual_placement else False,
                )
            )
            applied = client.route_set(route_iov, route_slots, route_misc)
            if rev_e_virtual_placement:
                applied_virtual = client.virtual_route_set(
                    LAUNCHPAD_REV_E_V1_POSITION,
                    LAUNCHPAD_REV_E_V2_POSITION,
                )
                active_virtual = client.virtual_route_get()

    requested_route = (route_iov, route_slots, route_misc)
    applied_route = (int(applied[0]), int(applied[1]), int(applied[2]))
    virtual_detail = ""
    if rev_e_virtual_placement:
        requested_virtual = (LAUNCHPAD_REV_E_V1_POSITION, LAUNCHPAD_REV_E_V2_POSITION)
        if (tuple(int(position) for position in applied_virtual) != LAUNCHPAD_REV_E_VIRTUAL_POSITIONS
                or tuple(int(position) for position in active_virtual) != LAUNCHPAD_REV_E_VIRTUAL_POSITIONS):
            return AudioStageResult(
                False,
                "firmware-route",
                "Firmware did not apply the requested Rev-E virtual placements.",
                f"requestedVirtual={requested_virtual!r} appliedVirtual={applied_virtual!r} activeVirtual={active_virtual!r}",
            )
        virtual_detail = f" virtual={requested_virtual[0]}/{requested_virtual[1]}"
    detail = (
        f"requested=0x{route_iov:02X}/{route_slots}/{route_misc} "
        f"applied=0x{applied_route[0]:02X}/{applied_route[1]}/{applied_route[2]}{virtual_detail}"
    )
    if applied_route != requested_route:
        append_json_log(
            "audio-bringup",
            "firmware_route_mismatch",
            requestedRouteIov=f"0x{route_iov:02X}",
            requestedRouteSlots=route_slots,
            requestedRouteMisc=route_misc,
            appliedRouteIov=f"0x{applied_route[0]:02X}",
            appliedRouteSlots=applied_route[1],
            appliedRouteMisc=applied_route[2],
            audioMode=audio_mode,
        )
        return AudioStageResult(
            False,
            "firmware-route",
            "Firmware canonicalized the Launchpad route; virtual-loop audio is not safely engaged.",
            detail,
        )
    append_json_log(
        "audio-bringup",
        "firmware_route_ready",
        routeIov=f"0x{route_iov:02X}",
        routeSlots=route_slots,
        routeMisc=route_misc,
        audioMode=audio_mode,
        routeDescription=(
            "inputs A/B, outputs MIX/MIX, virtual loops active, physical L1/L2 bypassed"
            if audio_mode == "mono"
            else "inputs A/B, outputs Bus A/Bus B, virtual loops active, physical L1/L2 bypassed"
        ),
        appliedRouteIov=f"0x{applied_route[0]:02X}",
        appliedRouteSlots=applied_route[1],
        appliedRouteMisc=applied_route[2],
    )
    return AudioStageResult(True, "firmware-route", f"Firmware {audio_mode} audio route ready.", detail)


def apply_launchpad_firmware_audio_route(mode: object | None = None) -> AudioStageResult:
    try:
        audio_mode = _normalize_audio_mode(mode)
    except ValueError as exc:
        return AudioStageResult(False, "firmware-route", str(exc))

    try:
        route = _write_launchpad_firmware_audio_route(audio_mode)
        if not route.ok or not _env_bool("LAUNCHPAD_FIRMWARE_AUDIO_ROUTE", True):
            return route
        if _volume_backend() == "firmware":
            volume = _set_firmware_master_volume()
            if not volume.ok:
                return AudioStageResult(False, "firmware-route", volume.message, route.detail)
        return route
    except Exception as first_error:
        append_json_log("audio-bringup", "firmware_route_error", error=str(first_error), recovering=True)
        try:
            recovery = recover_launchpad_firmware_state(
                mode=audio_mode,
                reason="firmware-route-write",
            )
        except Exception as recovery_error:
            append_json_log(
                "audio-bringup",
                "firmware_route_recovery_error",
                error=str(recovery_error),
                initialError=str(first_error),
            )
            return AudioStageResult(
                False,
                "firmware-route",
                f"Firmware audio route failed after UART recovery: {recovery_error}",
            )
        if recovery.route.ok and not recovery.volume.ok:
            return AudioStageResult(False, "firmware-route", recovery.volume.message, recovery.route.detail)
        return recovery.route


def apply_launchpad_firmware_leds(*, enabled: bool = True) -> AudioStageResult:
    """Restore the full-RGB switch legend owned by the Launchpad UI."""

    try:
        result = set_launchpad_leds(
            enabled=enabled,
            fw_root=artemis_fw_root(),
            port=firmware_serial_port(),
            baudrate=firmware_baudrate(),
            timeout=firmware_timeout(),
            retries=firmware_retries(),
        )
    except Exception as exc:
        append_json_log(
            "audio-bringup",
            "firmware_leds_error",
            enabled=enabled,
            error=str(exc),
        )
        return AudioStageResult(False, "firmware-leds", f"Unable to apply Launchpad LEDs: {exc}")

    append_json_log(
        "audio-bringup",
        "firmware_leds_ready",
        enabled=enabled,
        brightness=result["brightness"],
        leds=result["leds"],
    )
    return AudioStageResult(
        True,
        "firmware-leds",
        "Launchpad footswitch LEDs ready." if enabled else "Launchpad footswitch LEDs off.",
    )


def set_webkiosk_audio_mode(mode: object) -> AudioModeResult:
    try:
        normalized = _normalize_audio_mode(mode)
    except ValueError as exc:
        return AudioModeResult(False, str(exc), get_webkiosk_audio_mode())

    result = apply_launchpad_firmware_audio_route(normalized)
    if not result.ok:
        return AudioModeResult(False, result.message, get_webkiosk_audio_mode())
    try:
        save_webkiosk_audio_mode(normalized)
    except OSError as exc:
        append_json_log("audio-bringup", "audio_mode_save_error", mode=normalized, error=str(exc))
        return AudioModeResult(False, f"Audio route changed, but the mode could not be saved: {exc}", normalized)
    append_json_log("audio-bringup", "audio_mode_changed", mode=normalized, detail=result.detail)
    return AudioModeResult(True, f"Webkiosk audio is now {normalized}.", normalized)


def _jack_tool(name: str) -> str | None:
    return shutil.which(name)


def jack_server_running() -> bool:
    if not _jack_tool("jack_lsp"):
        return False
    try:
        result = _run(["jack_lsp"], timeout=0.8)
    except Exception:
        return False
    return result.returncode == 0


def _managed_jack_profile_status() -> tuple[bool, str]:
    expected_rate = _env_int("JACK_SAMPLE_RATE", 48000)
    expected_frames = _env_int("JACK_FRAMES_PER_PERIOD", 32)
    expected_periods = _env_int("JACK_PERIODS", 2)
    expected_priority = _env_int("JACK_REALTIME_PRIORITY", 80)
    actual_rate = audio_buffer.jack_runtime_value("jack_samplerate")
    command = _jack_process_arguments()
    # Query the live server.  The original jackd argv does not reflect a
    # buffer-size change requested after startup.
    actual_frames = audio_buffer.jack_runtime_value("jack_bufsize")
    if actual_frames is not None and actual_frames == audio_buffer.saved_frames():
        expected_frames = actual_frames
    actual_periods = _jack_argument(command, "-n")
    actual_priority = _jack_argument(command, "-P")
    detail = (
        f"rate={actual_rate if actual_rate is not None else 'unknown'}/{expected_rate}, "
        f"frames={actual_frames if actual_frames is not None else 'unknown'}/{expected_frames}, "
        f"periods={actual_periods if actual_periods is not None else 'unknown'}/{expected_periods}, "
        f"priority={actual_priority if actual_priority is not None else 'unknown'}/{expected_priority}"
    )
    ok = (
        actual_rate == expected_rate
        and actual_frames == expected_frames
        and actual_periods == expected_periods
        and actual_priority == expected_priority
    )
    return ok, detail


def _jack_process_arguments() -> list[str]:
    if not _jack_tool("pgrep"):
        return []
    for process_name in ("jackd", "jackdmp"):
        try:
            result = _run(["pgrep", "-x", process_name], timeout=0.8)
        except Exception:
            continue
        if result.returncode != 0:
            continue
        for raw_pid in result.stdout.splitlines():
            if not raw_pid.strip().isdigit():
                continue
            try:
                payload = Path("/proc", raw_pid.strip(), "cmdline").read_bytes()
            except OSError:
                continue
            arguments = [part.decode("utf-8", errors="replace") for part in payload.split(b"\0") if part]
            if arguments:
                return arguments
    return []


def _jack_argument(command: list[str], option: str) -> int | None:
    try:
        index = command.index(option)
        return int(command[index + 1])
    except (ValueError, IndexError):
        return None


def _jack_service_managed() -> bool:
    return _env_bool("ARTEMIS_JACK_SERVICE_MANAGED", False)


def _jack_autostart_allowed() -> bool:
    return _env_bool(
        "LAUNCHPAD_ALLOW_JACK_AUTOSTART",
        _env_bool("ARTEMIS_ALLOW_JACK_AUTOSTART", False),
    )


def _pcm3060_card_line() -> str:
    cards_path = Path("/proc/asound/cards")
    if not cards_path.exists():
        return ""
    for line in cards_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        if "pcm3060" in line.lower():
            return line.strip()
    return ""


def _pcm3060_card_index() -> str:
    line = _pcm3060_card_line()
    if not line:
        return ""
    return line.split("[", 1)[0].strip()


def _jack_profile_args() -> list[str]:
    sample_rate = os.getenv("JACK_SAMPLE_RATE", "48000")
    frames = os.getenv("JACK_FRAMES_PER_PERIOD", os.getenv("PYTARIX_JACK_FRAMES_PER_PERIOD", "32"))
    periods = os.getenv("JACK_PERIODS", "2")
    jack_device = _clean_text(os.getenv("JACK_DEVICE"))
    capture_device = _clean_text(os.getenv("JACK_CAPTURE_DEVICE"))
    playback_device = _clean_text(os.getenv("JACK_PLAYBACK_DEVICE"))
    card_index = _pcm3060_card_index()

    args = ["jackd"]
    if _env_bool("JACK_REALTIME", True):
        priority = _env_int("JACK_REALTIME_PRIORITY", 80)
        if not 1 <= priority <= 99:
            raise ValueError("JACK_REALTIME_PRIORITY must be between 1 and 99")
        args.extend(["-R", "-P", str(priority)])
    else:
        args.append("-r")
    args.extend(["-d", "alsa"])
    if jack_device:
        args.extend(["-d", jack_device])
    elif card_index:
        args.extend(["-P", playback_device or f"hw:{card_index},0", "-C", capture_device or f"hw:{card_index},1", "-i", "2", "-o", "2"])
    else:
        if playback_device:
            args.extend(["-P", playback_device])
        if capture_device:
            args.extend(["-C", capture_device])
    args.extend(["-r", sample_rate, "-p", frames, "-n", periods])
    return args


def browser_alsa_config_path() -> Path:
    configured = _clean_text(os.getenv("LAUNCHPAD_BROWSER_ALSA_CONFIG"))
    if configured:
        return Path(configured).expanduser()
    return launchpad_state_dir() / "asoundrc-launchpad"


def browser_audio_device() -> str:
    configured = _clean_text(
        os.getenv("LAUNCHPAD_APULSE_PLAYBACK_DEVICE")
        or os.getenv("LAUNCHPAD_CHROMIUM_ALSA_OUTPUT_DEVICE")
    )
    return configured or "launchpad_browser"


def browser_capture_device() -> str:
    configured = _clean_text(
        os.getenv("LAUNCHPAD_APULSE_CAPTURE_DEVICE")
        or os.getenv("LAUNCHPAD_CHROMIUM_ALSA_INPUT_DEVICE")
    )
    return configured or "launchpad_browser"


def alsa_jack_plugin_paths() -> tuple[Path, ...]:
    candidates = [
        Path("/usr/lib/alsa-lib/libasound_module_pcm_jack.so"),
        Path("/usr/lib64/alsa-lib/libasound_module_pcm_jack.so"),
    ]
    for base in (Path("/usr/lib"), Path("/usr/lib64")):
        try:
            candidates.extend(base.glob("*/alsa-lib/libasound_module_pcm_jack.so"))
        except OSError:
            continue
    return tuple(sorted({path for path in candidates if path.exists()}))


def configure_browser_alsa_jack() -> Path | None:
    if not _env_bool("LAUNCHPAD_BROWSER_ALSA_JACK", True):
        append_json_log("audio-bringup", "browser_alsa_jack_skipped")
        return None

    configured_browser_ports = [
        value.strip()
        for value in os.getenv("LAUNCHPAD_BROWSER_JACK_PLAYBACK_PORTS", "").split(",")
        if value.strip()
    ]
    physical_playback_ports = [
        value.strip()
        for value in os.getenv("LAUNCHPAD_JACK_PLAYBACK_PORTS", "system:playback_1,system:playback_2").split(",")
        if value.strip()
    ]
    if len(configured_browser_ports) >= 2:
        left, right = configured_browser_ports[:2]
    else:
        codec_out_1 = physical_playback_ports[0] if physical_playback_ports else "system:playback_1"
        codec_out_2 = physical_playback_ports[1] if len(physical_playback_ports) > 1 else "system:playback_2"
        # Artemis codec OUT2 is the VL1/Bus A (physical-left) return, while
        # OUT1 is the VL2/Bus B (physical-right) return.
        left, right = codec_out_2, codec_out_1
    capture_ports = [
        value.strip()
        for value in os.getenv("LAUNCHPAD_JACK_CAPTURE_PORTS", "system:capture_1,system:capture_2").split(",")
        if value.strip()
    ]
    codec_in_2 = capture_ports[1] if len(capture_ports) > 1 else "system:capture_2"
    browser_capture_ports = [
        value.strip()
        for value in os.getenv("LAUNCHPAD_BROWSER_JACK_CAPTURE_PORTS", "").split(",")
        if value.strip()
    ]
    capture_left, capture_right = (
        browser_capture_ports[:2] if len(browser_capture_ports) >= 2 else (codec_in_2, codec_in_2)
    )
    path = browser_alsa_config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    content = f"""
pcm.launchpad_browser_raw {{
  type jack
  playback_ports {{
    0 {left}
    1 {right}
  }}
  capture_ports {{
    0 {capture_left}
    1 {capture_right}
  }}
}}

pcm.launchpad_browser {{
  type plug
  slave.pcm "launchpad_browser_raw"
}}

pcm.launchpad_jack {{
  type plug
  slave.pcm "launchpad_browser_raw"
}}

# Compatibility name used by older Launchpad profiles. Mono/stereo selection
# now happens in the firmware output route, so the browser stream stays open
# while the user changes mode.
pcm.launchpad_mono {{
  type plug
  slave.pcm "launchpad_browser_raw"
}}

pcm.!default {{
  type asym
  playback.pcm "launchpad_browser"
  capture.pcm "launchpad_browser"
}}
""".lstrip()
    temporary = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        # Browser launch and background audio preparation may run concurrently.
        # Readers must see a complete ALSA config from either writer.
        temporary.write_text(content, encoding="utf-8")
        temporary.replace(path)
    except OSError as exc:
        append_json_log("audio-bringup", "browser_alsa_jack_error", path=str(path), error=str(exc))
        return None
    finally:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass

    plugin_paths = [str(path) for path in alsa_jack_plugin_paths()]
    if not plugin_paths:
        append_json_log("audio-bringup", "browser_alsa_jack_plugin_missing", path=str(path))

    append_json_log(
        "audio-bringup",
        "browser_alsa_jack_ready",
        path=str(path),
        left=left,
        right=right,
        pluginPaths=plugin_paths,
        apulsePath=shutil.which("apulse"),
        browserAudioDevice=browser_audio_device(),
        browserCaptureDevice=browser_capture_device(),
    )
    return path


def _apulse_capture_fix() -> Path | None:
    """Build the small apulse compatibility shim once per source revision."""
    source = Path(__file__).with_name("apulse_capture_fix.c")
    try:
        digest = hashlib.sha256(source.read_bytes()).hexdigest()[:16]
        directory = launchpad_state_dir() / "browser-audio"
        directory.mkdir(parents=True, exist_ok=True)
        library = directory / f"apulse-capture-{digest}.so"
        if library.is_file():
            return library
        compiler = shutil.which("cc")
        if not compiler:
            raise OSError("C compiler unavailable")
        temporary = directory / f".{library.name}.{os.getpid()}.{threading.get_ident()}.tmp"
        try:
            subprocess.run([compiler, "-shared", "-fPIC", "-O2", "-o", str(temporary), str(source), "-ldl"], check=True, capture_output=True, timeout=30)
            temporary.replace(library)
        finally:
            temporary.unlink(missing_ok=True)
        return library
    except (OSError, subprocess.SubprocessError) as exc:
        append_json_log("audio-bringup", "apulse_capture_fix_error", error=str(exc))
        return None


def browser_audio_env() -> dict[str, str]:
    path = configure_browser_alsa_jack()
    audio_device = browser_audio_device()
    capture_device = browser_capture_device()
    env = {
        "APULSE_CAPTURE_DEVICE": capture_device,
        "APULSE_PLAYBACK_DEVICE": audio_device,
    }
    if path is not None and path.exists():
        env["ALSA_CONFIG_PATH"] = str(path)
    if _env_bool("LAUNCHPAD_CHROMIUM_APULSE", True) and shutil.which(os.getenv("LAUNCHPAD_APULSE_BIN", "apulse").strip() or "apulse"):
        fix = _apulse_capture_fix()
        if fix:
            env["LD_PRELOAD"] = " ".join(filter(None, (str(fix), os.getenv("LD_PRELOAD", ""))))
    append_json_log(
        "audio-bringup",
        "browser_audio_env",
        audioDevice=audio_device,
        captureDevice=capture_device,
        usesCustomAlsaConfig="ALSA_CONFIG_PATH" in env,
        alsaConfigPath=str(path) if path is not None else "",
    )
    return env


def ensure_jack_server() -> AudioStageResult:
    if not _env_bool("LAUNCHPAD_JACK_AUDIO", True):
        return AudioStageResult(True, "jack", "JACK audio skipped.")

    if jack_server_running():
        if _jack_service_managed():
            profile_ok, detail = _managed_jack_profile_status()
            append_json_log("audio-bringup", "jack_profile", existing=True, ok=profile_ok, detail=detail)
            if not profile_ok:
                return AudioStageResult(False, "jack", "Managed JACK profile does not match audio.env.", detail)
            return AudioStageResult(True, "jack", "Managed JACK audio server is running.", detail)
        append_json_log("audio-bringup", "jack_ready", existing=True, managed=False)
        return AudioStageResult(True, "jack", "JACK audio server is running.")

    if _jack_service_managed():
        append_json_log("audio-bringup", "jack_managed_unavailable", service="artemis-jack.service")
        return AudioStageResult(
            False,
            "jack",
            "Managed JACK audio service is not running.",
            "Check systemctl status artemis-jack.service.",
        )

    if not _jack_autostart_allowed():
        append_json_log("audio-bringup", "jack_autostart_disabled")
        return AudioStageResult(
            False,
            "jack",
            "JACK audio server is not running.",
            "Set LAUNCHPAD_ALLOW_JACK_AUTOSTART=1 only for developer fallback.",
        )

    if not _jack_tool("jackd"):
        append_json_log("audio-bringup", "jack_unavailable", reason="jackd_missing")
        return AudioStageResult(False, "jack", "jackd was not found in PATH.")

    args = _jack_profile_args()
    log_path = _log_dir() / "jackd.log"
    try:
        with open(log_path, "ab", buffering=0) as log:
            log.write(f"\n[{time.strftime('%Y-%m-%d %H:%M:%S')}] Starting: {shlex.join(args)}\n".encode("utf-8"))
            process = subprocess.Popen(args, stdout=log, stderr=log, start_new_session=True)
    except Exception as exc:
        append_json_log("audio-bringup", "jack_start_error", command=args, error=str(exc))
        return AudioStageResult(False, "jack", f"Unable to start JACK: {exc}")

    append_json_log("audio-bringup", "jack_start", command=args, logPath=str(log_path))

    timeout_seconds = _env_float("JACK_SERVER_WAIT_SECONDS", _env_float("LAUNCHPAD_JACK_SERVER_WAIT_SECONDS", 10.0))
    deadline = time.monotonic() + max(0.5, timeout_seconds)
    while time.monotonic() < deadline:
        if jack_server_running():
            append_json_log("audio-bringup", "jack_ready", existing=False)
            return AudioStageResult(True, "jack", "JACK audio server started.")
        if process.poll() is not None:
            append_json_log("audio-bringup", "jack_exit", returncode=process.returncode, logPath=str(log_path))
            return AudioStageResult(False, "jack", f"jackd exited with code {process.returncode}. Check {log_path}.")
        time.sleep(0.2)

    append_json_log("audio-bringup", "jack_timeout", command=args, logPath=str(log_path))
    return AudioStageResult(False, "jack", f"JACK did not become ready. Check {log_path}.")


def _amixer_base_command() -> list[str]:
    card = _clean_text(os.getenv("LAUNCHPAD_ALSA_CARD") or os.getenv("HOUSTON_ALSA_CARD"))
    if not card:
        card = _pcm3060_card_index()
    if card:
        return ["amixer", "-c", card]
    return ["amixer"]


def _alsa_control() -> str:
    return _clean_text(os.getenv("LAUNCHPAD_ALSA_CONTROL")) or "Master"


def _parse_amixer_output(output: str) -> tuple[int | None, bool | None]:
    percents = [int(value) for value in re.findall(r"\[(\d{1,3})%\]", output)]
    volume = max(0, min(100, percents[-1])) if percents else None
    lowered = output.lower()
    muted: bool | None
    if "[off]" in lowered:
        muted = True
    elif "[on]" in lowered:
        muted = False
    else:
        muted = None
    return volume, muted


def _volume_backend() -> str:
    backend = _clean_text(os.getenv("LAUNCHPAD_VOLUME_BACKEND", "firmware")).lower()
    return backend if backend in {"firmware", "alsa"} else "firmware"


def _firmware_volume_bus() -> str:
    bus = _clean_text(os.getenv("LAUNCHPAD_FIRMWARE_VOLUME_BUS", "both")).lower()
    aliases = {
        "a": "a",
        "busa": "a",
        "bus_a": "a",
        "b": "b",
        "busb": "b",
        "bus_b": "b",
        "both": "both",
    }
    return aliases.get(bus, "both")


def _display_db_for_volume(volume: int) -> float:
    minimum = _env_float("LAUNCHPAD_FIRMWARE_VOLUME_MIN_DB", -60.0)
    maximum = _env_float("LAUNCHPAD_FIRMWARE_VOLUME_MAX_DB", 6.0)
    if maximum <= minimum:
        minimum, maximum = -60.0, 6.0
    clamped = max(0, min(100, int(volume)))
    db_value = minimum + (clamped / 100.0) * (maximum - minimum)
    return round(db_value * 2.0) / 2.0


def _attenuation_db_for_volume(volume: int) -> float:
    return max(0.0, min(78.0, -_display_db_for_volume(volume)))


def _write_firmware_master_volume(volume: int, muted: bool) -> AudioVolumeResult:
    global _volume_muted, _volume_percent

    attenuation_db = _attenuation_db_for_volume(volume)
    bus = _firmware_volume_bus()
    port = firmware_serial_port()
    baudrate = firmware_baudrate()
    timeout = _env_float("LAUNCHPAD_FIRMWARE_VOLUME_TIMEOUT_SECONDS", firmware_timeout(0.5))
    retries = _env_int("LAUNCHPAD_FIRMWARE_VOLUME_RETRIES", firmware_retries())
    with _firmware_lock:
        with firmware_client(
            fw_root=artemis_fw_root(),
            port=port,
            baudrate=baudrate,
            timeout=timeout,
            retries=retries,
        ) as client:
            applied_flags = int(client.mixer_set(bus, attenuation_db=attenuation_db, mute=muted))

    with _volume_lock:
        _volume_percent = volume
        _volume_muted = muted

    append_json_log(
        "audio-volume",
        "firmware_volume_write",
        bus=bus,
        volume=volume,
        displayDb=_display_db_for_volume(volume),
        attenuationDb=attenuation_db,
        muted=muted,
        appliedFlags=applied_flags,
    )
    return AudioVolumeResult(True, "Firmware mixer volume updated.", volume, muted)


def _set_firmware_master_volume(volume: int | None = None, muted: bool | None = None) -> AudioVolumeResult:
    with _volume_lock:
        next_volume = _volume_percent if volume is None else max(0, min(100, int(volume)))
        next_muted = _volume_muted if muted is None else bool(muted)

    try:
        return _write_firmware_master_volume(next_volume, next_muted)
    except Exception as first_error:
        append_json_log(
            "audio-volume",
            "firmware_volume_write_error",
            bus=_firmware_volume_bus(),
            volume=next_volume,
            attenuationDb=_attenuation_db_for_volume(next_volume),
            muted=next_muted,
            error=str(first_error),
            recovering=True,
        )
        try:
            recovery = recover_launchpad_firmware_state(
                volume=next_volume,
                muted=next_muted,
                reason="firmware-volume-write",
            )
        except Exception as recovery_error:
            append_json_log(
                "audio-volume",
                "firmware_volume_recovery_error",
                error=str(recovery_error),
                initialError=str(first_error),
            )
            return AudioVolumeResult(
                False,
                f"Unable to update firmware mixer volume after UART recovery: {recovery_error}",
                next_volume,
                next_muted,
            )
        return recovery.volume


def recover_launchpad_firmware_state(
    *,
    mode: object | None = None,
    volume: int | None = None,
    muted: bool | None = None,
    reason: str = "heartbeat",
    force_reset: bool = False,
) -> FirmwareStateRecoveryResult:
    """Recover the MCU/UART and atomically restore Launchpad-owned state."""

    audio_mode = _normalize_audio_mode(mode)
    with _volume_lock:
        desired_volume = _volume_percent if volume is None else max(0, min(100, int(volume)))
        desired_muted = _volume_muted if muted is None else bool(muted)

    with _firmware_recovery_lock:
        reset = restart_firmware_connection(
            fw_root=artemis_fw_root(),
            port=firmware_serial_port(),
            baudrate=firmware_baudrate(),
            timeout=firmware_timeout(),
            retries=firmware_retries(),
            verify_existing=not force_reset,
        )
        route = _write_launchpad_firmware_audio_route(audio_mode)
        if _volume_backend() == "firmware":
            volume_result = _write_firmware_master_volume(desired_volume, desired_muted)
        else:
            volume_result = AudioVolumeResult(
                True,
                "Firmware mixer restore skipped for ALSA volume backend.",
                desired_volume,
                desired_muted,
            )
        led_result = apply_launchpad_firmware_leds()

    ok = route.ok and volume_result.ok and led_result.ok
    append_json_log(
        "audio-bringup",
        "firmware_state_recovered" if ok else "firmware_state_recovery_incomplete",
        reason=reason,
        hardwareReset=bool(reset.get("hardwareReset")),
        alreadyHealthy=bool(reset.get("alreadyHealthy")),
        routeOk=route.ok,
        volumeOk=volume_result.ok,
        ledsOk=led_result.ok,
        audioMode=audio_mode,
        volume=desired_volume,
        muted=desired_muted,
    )
    message = "Firmware UART and Launchpad-owned state recovered." if ok else "Firmware responded, but Launchpad state restore was incomplete."
    return FirmwareStateRecoveryResult(ok, message, route, volume_result, led_result, reset)


def _get_firmware_master_volume() -> AudioVolumeResult:
    with _volume_lock:
        volume = _volume_percent
        muted = _volume_muted
    append_json_log("audio-volume", "firmware_volume_read", volume=volume, muted=muted, bus=_firmware_volume_bus())
    return AudioVolumeResult(True, "Firmware mixer volume ready.", volume, muted)


def _get_alsa_master_volume() -> AudioVolumeResult:
    if not shutil.which("amixer"):
        append_json_log("audio-volume", "volume_read_unavailable", reason="amixer_missing")
        return AudioVolumeResult(False, "amixer was not found in PATH.")

    command = [*_amixer_base_command(), "sget", _alsa_control()]
    try:
        result = _run(command, timeout=2.0)
    except Exception as exc:
        return AudioVolumeResult(False, f"Unable to read audio volume: {exc}")

    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        append_json_log("audio-volume", "volume_read_error", command=command, detail=detail)
        return AudioVolumeResult(False, detail or "Unable to read audio volume.")

    volume, muted = _parse_amixer_output(result.stdout)
    append_json_log("audio-volume", "volume_read", volume=volume, muted=muted)
    return AudioVolumeResult(True, "Audio volume ready.", volume, muted)


def get_master_volume() -> AudioVolumeResult:
    if _volume_backend() == "alsa":
        return _get_alsa_master_volume()
    return _get_firmware_master_volume()


def _set_alsa_master_volume(volume: int | None = None, muted: bool | None = None) -> AudioVolumeResult:
    if not shutil.which("amixer"):
        return AudioVolumeResult(False, "amixer was not found in PATH.")

    base = _amixer_base_command()
    control = _alsa_control()
    commands: list[list[str]] = []
    if volume is not None:
        clamped_volume = max(0, min(100, int(volume)))
        commands.append([*base, "sset", control, f"{clamped_volume}%"])
    if muted is not None:
        commands.append([*base, "sset", control, "mute" if muted else "unmute"])

    if not commands:
        return get_master_volume()

    for command in commands:
        try:
            result = _run(command, timeout=2.0)
        except Exception as exc:
            append_json_log("audio-volume", "volume_write_error", command=command, error=str(exc))
            return AudioVolumeResult(False, f"Unable to update audio volume: {exc}")
        if result.returncode != 0:
            detail = (result.stderr or result.stdout).strip()
            append_json_log("audio-volume", "volume_write_error", command=command, detail=detail)
            return AudioVolumeResult(False, detail or "Unable to update audio volume.")

    append_json_log("audio-volume", "volume_write", volume=volume, muted=muted)
    return _get_alsa_master_volume()


def set_master_volume(volume: int | None = None, muted: bool | None = None) -> AudioVolumeResult:
    if _volume_backend() == "alsa":
        return _set_alsa_master_volume(volume=volume, muted=muted)
    if volume is None and muted is None:
        return get_master_volume()
    return _set_firmware_master_volume(volume=volume, muted=muted)


def ensure_boot_volume() -> AudioStageResult:
    raw_volume = _clean_text(os.getenv("LAUNCHPAD_VOLUME_BOOT_PERCENT", os.getenv("LAUNCHPAD_ALSA_BOOT_VOLUME", "88")))
    volume = None
    if raw_volume:
        try:
            volume = int(raw_volume)
        except ValueError:
            volume = None
    result = set_master_volume(volume=volume, muted=False)
    return AudioStageResult(result.ok, "volume", result.message)


def ensure_startup_jack_server() -> AudioStageResult:
    """Allow independently starting systemd audio to settle off the UI thread."""
    if _jack_service_managed() and _env_bool("LAUNCHPAD_JACK_AUDIO", True):
        budget = max(0.0, min(30.0, _env_float("LAUNCHPAD_JACK_STARTUP_WAIT_SECONDS", 10.0)))
        deadline = time.monotonic() + budget
        while not jack_server_running() and time.monotonic() < deadline:
            time.sleep(min(0.1, max(0.0, deadline - time.monotonic())))
    return ensure_jack_server()


def ensure_launchpad_audio_bringup(*, firmware: bool = True, jack: bool = True, alsa: bool = True) -> list[AudioStageResult]:
    ensure_houston_user_dirs()
    with startup_span("audio.browser-alsa"):
        configure_browser_alsa_jack()
    results: list[AudioStageResult] = []
    if firmware:
        with startup_span("audio.firmware-route"):
            results.append(apply_launchpad_firmware_audio_route())
    if jack:
        with startup_span("audio.jack"):
            results.append(ensure_startup_jack_server())
    if alsa:
        with startup_span("audio.boot-volume"):
            results.append(ensure_boot_volume())
    return results
