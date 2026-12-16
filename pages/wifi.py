from __future__ import annotations

import shutil
import subprocess
import tkinter as tk
from typing import Any

from pages import style


class WifiPage(tk.Frame):
    def __init__(self, parent: tk.Misc) -> None:
        super().__init__(parent, bg=style.BG)
        self._networks: list[dict[str, Any]] = []
        self._selected_ssid = ""

        self.columnconfigure(0, weight=5)
        self.columnconfigure(1, weight=4)
        self.rowconfigure(2, weight=1)

        tk.Label(
            self,
            text="Wi-Fi",
            bg=style.BG,
            fg=style.TEXT,
            font=(style.FONT_FAMILY, 32, "bold"),
        ).grid(row=0, column=0, columnspan=2, sticky="ew", pady=(8, 12))

        tk.Label(
            self,
            text="Available Networks",
            bg=style.BG,
            fg=style.TEXT,
            font=(style.FONT_FAMILY, 18, "bold"),
            anchor="w",
        ).grid(row=1, column=0, sticky="ew", padx=(0, 16))

        self._status = tk.Label(
            self,
            text="Checking Wi-Fi status...",
            bg=style.BG,
            fg=style.ACCENT_HOVER,
            font=(style.FONT_FAMILY, 16, "bold"),
            anchor="w",
            wraplength=460,
        )
        self._status.grid(row=1, column=1, sticky="ew")

        self._network_list = tk.Frame(self, bg=style.BG)
        self._network_list.grid(row=2, column=0, sticky="nsew", padx=(0, 16))
        self._network_list.columnconfigure(0, weight=1)

        form = tk.Frame(self, bg=style.BG)
        form.grid(row=2, column=1, sticky="nsew")
        form.columnconfigure(0, weight=1)
        form.rowconfigure(2, weight=1)

        self._feedback = tk.Label(
            form,
            text="",
            bg=style.BG,
            fg=style.MUTED,
            font=(style.FONT_FAMILY, 13, "bold"),
            anchor="w",
            justify="left",
            wraplength=460,
        )
        self._feedback.grid(row=0, column=0, sticky="ew", pady=(0, 16))

        self._ssid = tk.Entry(form, bg=style.PANEL_ALT, fg=style.TEXT, insertbackground=style.TEXT, font=(style.FONT_FAMILY, 18))
        self._ssid.grid(row=1, column=0, sticky="ew", pady=(0, 12), ipady=12)

        self._password = tk.Entry(
            form,
            bg=style.PANEL_ALT,
            fg=style.TEXT,
            insertbackground=style.TEXT,
            font=(style.FONT_FAMILY, 18),
            show="*",
        )
        self._password.grid(row=2, column=0, sticky="new", pady=(0, 18), ipady=12)

        actions = tk.Frame(form, bg=style.BG)
        actions.grid(row=3, column=0, sticky="ew")
        for column in range(2):
            actions.columnconfigure(column, weight=1, uniform="wifi-actions")
        style.make_button(actions, "Refresh", self.refresh).grid(row=0, column=0, sticky="ew", padx=(0, 6))
        style.make_button(actions, "Connect", self._connect).grid(row=0, column=1, sticky="ew", padx=(6, 0))

    def refresh(self) -> None:
        status, is_error = self._current_wifi_status()
        self._set_status(status, is_error)
        networks, error = self._list_wifi_networks()
        if error:
            self._networks = []
            self._render_networks()
            self._set_feedback(error, True)
            return
        self._networks = networks
        if not self._selected_ssid:
            for network in networks:
                if network.get("connected"):
                    self._selected_ssid = str(network.get("ssid", "")).strip()
                    self._ssid.delete(0, tk.END)
                    self._ssid.insert(0, self._selected_ssid)
                    break
        self._render_networks()
        self._set_feedback("", False)

    @staticmethod
    def _run_command(args: list[str], timeout: float = 10.0) -> tuple[int, str, str]:
        try:
            completed = subprocess.run(args, check=False, capture_output=True, text=True, timeout=timeout)
            return completed.returncode, completed.stdout.strip(), completed.stderr.strip()
        except Exception as exc:
            return 1, "", str(exc)

    @staticmethod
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

    def _current_wifi_status(self) -> tuple[str, bool]:
        if not shutil.which("nmcli"):
            return "nmcli is not available on this system.", True
        code, stdout, stderr = self._run_command(["nmcli", "-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "dev", "status"])
        if code != 0:
            return stderr or stdout or "Unable to read Wi-Fi status.", True
        for line in stdout.splitlines():
            parts = line.split(":", 3)
            if len(parts) < 4:
                continue
            device, dev_type, state, connection = parts
            if dev_type != "wifi":
                continue
            if state.startswith("connected"):
                return f"Connected: {connection.strip() or 'unknown network'} ({device})", False
            if state == "disconnected":
                return f"Wi-Fi ready on {device} (not connected)", False
            return f"Wi-Fi state: {state} ({device})", False
        return "Wi-Fi interface not detected.", True

    def _list_wifi_networks(self) -> tuple[list[dict[str, Any]], str | None]:
        if not shutil.which("nmcli"):
            return [], "nmcli is not available on this system."
        code, stdout, stderr = self._run_command(
            ["nmcli", "-t", "--escape", "yes", "-f", "SSID,SECURITY,SIGNAL,IN-USE", "dev", "wifi", "list"],
            timeout=12.0,
        )
        if code != 0:
            return [], stderr or stdout or "Unable to scan Wi-Fi networks."
        by_ssid: dict[str, dict[str, Any]] = {}
        for line in stdout.splitlines():
            parts = self._split_nmcli_fields(line)
            if len(parts) < 4:
                continue
            ssid = parts[0].strip()
            if not ssid:
                continue
            signal = int(parts[2].strip()) if parts[2].strip().isdigit() else -1
            network = {"ssid": ssid, "security": parts[1].strip(), "connected": parts[3].strip() == "*", "signal": signal}
            existing = by_ssid.get(ssid)
            if existing and not network["connected"] and signal <= int(existing.get("signal", -1)):
                continue
            by_ssid[ssid] = network
        networks = list(by_ssid.values())
        networks.sort(key=lambda item: (0 if item.get("connected") else 1, -int(item.get("signal", -1)), str(item.get("ssid", "")).lower()))
        return networks, None

    def _render_networks(self) -> None:
        style.clear_children(self._network_list)
        if not self._networks:
            tk.Label(
                self._network_list,
                text="No networks found. Tap Refresh to scan again.",
                bg=style.BG,
                fg=style.MUTED,
                font=(style.FONT_FAMILY, 15, "bold"),
                wraplength=580,
            ).grid(row=0, column=0, sticky="ew", pady=18)
            return
        for row, network in enumerate(self._networks):
            ssid = str(network.get("ssid", ""))
            details = []
            if network.get("connected"):
                details.append("Connected")
            if isinstance(network.get("signal"), int):
                details.append(f"Signal {network['signal']}%")
            security = str(network.get("security", "")).strip()
            details.append(security if security and security != "--" else "Open")
            button = style.make_button(self._network_list, f"{ssid}\n{' | '.join(details)}", lambda selected=ssid: self._select(selected))
            button.configure(anchor="w", justify="left")
            button.grid(row=row, column=0, sticky="ew", pady=5)

    def _select(self, ssid: str) -> None:
        self._selected_ssid = ssid
        self._ssid.delete(0, tk.END)
        self._ssid.insert(0, ssid)
        self._set_feedback(f"Selected network: {ssid}", False)

    def _connect(self) -> None:
        ssid = self._ssid.get().strip()
        password = self._password.get()
        if not ssid:
            self._set_feedback("Enter an SSID or select a network first.", True)
            return
        if not shutil.which("nmcli"):
            self._set_feedback("nmcli is not available on this system.", True)
            return
        args = ["nmcli", "dev", "wifi", "connect", ssid]
        if password.strip():
            args.extend(["password", password])
        code, stdout, stderr = self._run_command(args, timeout=20.0)
        if code != 0:
            self._set_feedback(stderr or stdout or "Failed to connect to Wi-Fi.", True)
            return
        self._selected_ssid = ssid
        self._password.delete(0, tk.END)
        self._set_feedback(f"Connected to {ssid}.", False)
        self.refresh()

    def _set_status(self, message: str, is_error: bool) -> None:
        self._status.configure(text=message, fg=style.ERROR if is_error else style.ACCENT_HOVER)

    def _set_feedback(self, message: str, is_error: bool) -> None:
        self._feedback.configure(text=message, fg=style.ERROR if is_error else style.MUTED)
