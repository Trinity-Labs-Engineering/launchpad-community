from __future__ import annotations

import ipaddress
import socket
import shutil
import subprocess
from typing import Any


def _run_command(args: list[str], timeout: float = 10.0) -> tuple[int, str, str]:
    try:
        completed = subprocess.run(args, check=False, capture_output=True, text=True, timeout=timeout)
        return completed.returncode, completed.stdout.strip(), completed.stderr.strip()
    except Exception as exc:
        return 1, "", str(exc)


def _split_nmcli_fields(line: str) -> list[str]:
    parts: list[str] = []
    current = ""
    escape = False
    for char in line:
        if escape:
            current += char
            escape = False
        elif char == "\\":
            escape = True
        elif char == ":":
            parts.append(current)
            current = ""
        else:
            current += char
    parts.append(current)
    return parts


def current_wifi_status(*, include_signal: bool = False) -> dict[str, Any]:
    if not shutil.which("nmcli"):
        return {"ok": False, "message": "nmcli is not available on this system."}
    code, stdout, stderr = _run_command(["nmcli", "-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "dev", "status"])
    if code != 0:
        return {"ok": False, "message": stderr or stdout or "Unable to read Wi-Fi status."}
    fallback: dict[str, Any] | None = None
    for line in stdout.splitlines():
        parts = line.split(":", 3)
        if len(parts) < 4:
            continue
        device, dev_type, state, connection = parts
        if dev_type != "wifi":
            continue
        if state.startswith("connected"):
            status = {
                "ok": True,
                "connected": True,
                "device": device,
                "message": f"Connected: {connection.strip() or 'unknown network'} ({device})",
            }
            if include_signal:
                signal_code, signals, _ = _run_command(
                    ["nmcli", "-t", "-f", "IN-USE,SIGNAL", "dev", "wifi", "list",
                     "ifname", device, "--rescan", "no"],
                    timeout=2.0,
                )
                if signal_code == 0:
                    for signal_line in signals.splitlines():
                        active, _, value = signal_line.partition(":")
                        if active == "*" and value.isascii() and value.isdecimal() and len(value) <= 3:
                            signal = int(value)
                            if 0 <= signal <= 100:
                                status["signal"] = signal
                                break
            return status
        if fallback is None:
            fallback = {
                "ok": True,
                "connected": False,
                "device": device,
                "message": (
                    f"Wi-Fi ready on {device} (not connected)"
                    if state == "disconnected"
                    else f"Wi-Fi state: {state} ({device})"
                ),
            }
    if fallback is not None:
        return fallback
    return {"ok": False, "message": "Wi-Fi interface not detected."}


def detect_wifi_interface() -> str | None:
    status = current_wifi_status()
    device = str(status.get("device", "")).strip()
    if device:
        return device
    if shutil.which("iw"):
        code, stdout, _ = _run_command(["iw", "dev"])
        if code == 0:
            for line in stdout.splitlines():
                if line.strip().startswith("Interface "):
                    return line.strip().split("Interface", 1)[1].strip()
    return None


def wifi_ip_address() -> str:
    """Return the current global IPv4 address for the connected Wi-Fi device.

    NetworkManager can mark a network connected before DHCP has provided an
    address, so this deliberately queries the Wi-Fi device rather than using
    ``hostname -I`` (which can also return an unrelated wired or VPN address).
    """

    status = current_wifi_status()
    device = str(status.get("device", "")).strip()
    if not status.get("connected") or not device:
        return ""

    addresses: list[str] = []
    if shutil.which("nmcli"):
        code, stdout, _ = _run_command(["nmcli", "-g", "IP4.ADDRESS", "device", "show", device])
        if code == 0:
            addresses.extend(line.strip().split("/", 1)[0] for line in stdout.splitlines())

    if not addresses and shutil.which("ip"):
        code, stdout, _ = _run_command(["ip", "-4", "-o", "addr", "show", "dev", device, "scope", "global"])
        if code == 0:
            for line in stdout.splitlines():
                fields = line.split()
                if "inet" in fields:
                    addresses.append(fields[fields.index("inet") + 1].split("/", 1)[0])

    for address in addresses:
        try:
            parsed = ipaddress.ip_address(address)
        except ValueError:
            continue
        if parsed.version == 4 and not parsed.is_loopback and not parsed.is_unspecified:
            return str(parsed)
    return ""


def list_wifi_networks() -> tuple[list[dict[str, Any]], str | None]:
    if not shutil.which("nmcli"):
        return [], "nmcli is not available on this system."
    code, stdout, stderr = _run_command(
        ["nmcli", "-t", "--escape", "yes", "-f", "SSID,SECURITY,SIGNAL,IN-USE", "dev", "wifi", "list"],
        timeout=12.0,
    )
    if code != 0:
        return [], stderr or stdout or "Unable to scan Wi-Fi networks."
    by_ssid: dict[str, dict[str, Any]] = {}
    for line in stdout.splitlines():
        parts = _split_nmcli_fields(line)
        if len(parts) < 4:
            continue
        ssid = parts[0].strip()
        if not ssid:
            continue
        signal = int(parts[2].strip()) if parts[2].strip().isdigit() else -1
        network = {
            "ssid": ssid,
            "security": parts[1].strip(),
            "connected": parts[3].strip() == "*",
            "signal": signal,
        }
        existing = by_ssid.get(ssid)
        if existing and not network["connected"] and signal <= int(existing.get("signal", -1)):
            continue
        by_ssid[ssid] = network
    networks = list(by_ssid.values())
    networks.sort(key=lambda item: (0 if item.get("connected") else 1, -int(item.get("signal", -1)), str(item.get("ssid", "")).lower()))
    return networks, None


def _find_wifi_network(ssid: str) -> dict[str, Any] | None:
    networks, _ = list_wifi_networks()
    return next((network for network in networks if network.get("ssid") == ssid), None)


def _should_retry_with_clean_profile(message: str) -> bool:
    message = message.lower()
    return (
        "802-11-wireless-security.key-mgmt" in message
        or "property is missing" in message
        or "secrets were required" in message
    )


def wifi_snapshot() -> dict[str, Any]:
    status = current_wifi_status()
    networks, error = list_wifi_networks()
    return {
        "status": status,
        "networks": networks,
        "error": error,
    }


def internet_connection_status(*, probe_timeout: float = 1.5) -> dict[str, Any]:
    """Return whether Wi-Fi currently has usable Internet connectivity.

    NetworkManager's connectivity result is preferred because it distinguishes
    a joined access point from a route through to the Internet.  Some images
    disable that check, so an ``unknown`` result falls back to two bounded,
    DNS-free connection probes.
    """

    status = current_wifi_status()
    if not status.get("connected"):
        return {
            "ok": False,
            "connected": False,
            "message": "Connect Artemis to Wi-Fi before opening a website.",
        }

    if shutil.which("nmcli"):
        code, stdout, _ = _run_command(
            ["nmcli", "-t", "networking", "connectivity", "check"],
            timeout=max(1.0, float(probe_timeout) + 0.5),
        )
        connectivity = stdout.strip().lower()
        if code == 0 and connectivity == "full":
            return {
                "ok": True,
                "connected": True,
                "message": "Internet connection available.",
            }
        if code == 0 and connectivity == "portal":
            return {
                "ok": False,
                "connected": True,
                "message": "This network requires sign-in. Open Wi-Fi settings and tap Web sign-in.",
            }
        if code == 0 and connectivity in {"none", "limited"}:
            return {
                "ok": False,
                "connected": True,
                "message": "Wi-Fi is connected, but the Internet is unavailable. Check the Wi-Fi connection and try again.",
            }

    timeout = max(0.05, float(probe_timeout))
    for address in (("1.1.1.1", 443), ("8.8.8.8", 53)):
        try:
            with socket.create_connection(address, timeout=timeout):
                return {
                    "ok": True,
                    "connected": True,
                    "message": "Internet connection available.",
                }
        except OSError:
            continue

    return {
        "ok": False,
        "connected": True,
        "message": "Wi-Fi is connected, but the Internet is unavailable. Check the Wi-Fi connection and try again.",
    }


def connect_wifi(ssid: str, password: str = "") -> dict[str, Any]:
    ssid = ssid.strip()
    if not ssid:
        return {"ok": False, "message": "Enter an SSID or select a network first."}
    interface = detect_wifi_interface()
    if shutil.which("nmcli"):
        network = _find_wifi_network(ssid)
        security = str(network.get("security", "")).strip() if network else ""
        is_open_network = not security or security == "--"
        args = ["nmcli", "dev", "wifi", "connect", ssid]
        if password.strip():
            args.extend(["password", password])
        if interface:
            args.extend(["ifname", interface])
        code, stdout, stderr = _run_command(args, timeout=20.0)
        if code == 0:
            return {"ok": True, "message": f"Connected to {ssid}."}

        message = stderr or stdout or "Failed to connect to Wi-Fi."
        if _should_retry_with_clean_profile(message):
            _run_command(["nmcli", "connection", "delete", "id", ssid], timeout=10.0)
            retry_args = ["nmcli", "dev", "wifi", "connect", ssid]
            if password.strip():
                retry_args.extend(["password", password])
            elif is_open_network:
                retry_args.extend(["hidden", "no"])
            if interface:
                retry_args.extend(["ifname", interface])
            retry_code, retry_stdout, retry_stderr = _run_command(retry_args, timeout=20.0)
            if retry_code == 0:
                return {"ok": True, "message": f"Connected to {ssid}."}
            message = retry_stderr or retry_stdout or message
        return {"ok": False, "message": message}

    if shutil.which("wpa_cli") and interface:
        def wpa_command(*parts: str) -> tuple[int, str, str]:
            return _run_command(["wpa_cli", "-i", interface, *parts], timeout=10.0)

        code, stdout, stderr = wpa_command("add_network")
        if code != 0 or not stdout.strip().isdigit():
            return {"ok": False, "message": stderr or "Failed to create Wi-Fi network profile."}
        network_id = stdout.strip()
        code, _, stderr = wpa_command("set_network", network_id, "ssid", f'"{ssid}"')
        if code != 0:
            return {"ok": False, "message": stderr or "Failed to set Wi-Fi network name."}
        security_parts = ("psk", f'"{password}"') if password.strip() else ("key_mgmt", "NONE")
        code, _, stderr = wpa_command("set_network", network_id, *security_parts)
        if code != 0:
            return {"ok": False, "message": stderr or "Failed to configure Wi-Fi security."}
        wpa_command("enable_network", network_id)
        wpa_command("save_config")
        wpa_command("reconfigure")
        return {"ok": True, "message": f"Connected to {ssid}."}

    return {"ok": False, "message": "Wi-Fi tools not available. Install NetworkManager (nmcli) or wpa_cli."}


def disconnect_wifi() -> dict[str, Any]:
    status = current_wifi_status()
    if not status.get("connected"):
        return {"ok": bool(status.get("ok")), "message": status["message"]}
    code, stdout, stderr = _run_command(["nmcli", "device", "disconnect", status["device"]])
    if code:
        return {"ok": False, "message": stderr or stdout or "Unable to disconnect Wi-Fi."}
    return {"ok": True, "message": stdout or "Wi-Fi disconnected."}


def forget_wifi(ssid: str) -> dict[str, Any]:
    ssid = ssid.strip()
    if not ssid:
        return {"ok": False, "message": "Select a network to forget first."}
    if not shutil.which("nmcli"):
        return {"ok": False, "message": "NetworkManager is required to forget a Wi-Fi network."}

    code, stdout, stderr = _run_command(["nmcli", "connection", "delete", "id", ssid], timeout=10.0)
    if code != 0:
        return {"ok": False, "message": stderr or stdout or f"Unable to forget {ssid}."}
    return {"ok": True, "message": f"Forgot {ssid}."}


def forget_all_wifi() -> None:
    """Remove saved Wi-Fi profiles by UUID, including duplicate SSIDs."""
    if not shutil.which("nmcli"):
        raise RuntimeError("NetworkManager is unavailable; cannot clear saved Wi-Fi networks.")
    code, output, error = _run_command(["nmcli", "-t", "--escape", "yes", "-f", "UUID,TYPE", "connection", "show"])
    if code:
        raise RuntimeError(error or output or "Unable to list saved Wi-Fi networks.")
    for line in output.splitlines():
        fields = _split_nmcli_fields(line)
        if len(fields) == 2 and fields[1] in ("802-11-wireless", "wifi"):
            code, output, error = _run_command(["nmcli", "connection", "delete", "uuid", fields[0]], timeout=20.0)
            if code:
                raise RuntimeError(error or output or "Unable to remove a saved Wi-Fi network.")
