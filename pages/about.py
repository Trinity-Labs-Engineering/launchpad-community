from __future__ import annotations

import subprocess
import threading
import tkinter as tk
from collections.abc import Callable

from pages import style
from webkiosk.app_catalog import ROOT_DIR, VERSION


def launchpad_ip_address() -> str:
    try:
        completed = subprocess.run(
            ["hostname", "-I"],
            cwd=str(ROOT_DIR),
            check=False,
            capture_output=True,
            text=True,
            timeout=2,
        )
    except Exception:
        return ""

    if completed.returncode != 0:
        return ""

    return " ".join(part for part in completed.stdout.strip().split() if part)


class AboutPage(tk.Frame):
    def __init__(self, parent: tk.Misc, report_status: Callable[[str, bool], None]) -> None:
        super().__init__(parent, bg=style.BG)
        self._report_status = report_status
        self.columnconfigure(0, weight=1)
        self.rowconfigure(2, weight=1)

        tk.Label(
            self,
            text="Launchpad",
            bg=style.BG,
            fg=style.TEXT,
            font=(style.FONT_FAMILY, 34, "bold"),
        ).grid(row=0, column=0, sticky="ew", pady=(38, 4))

        tk.Label(
            self,
            text=f"Version {VERSION}",
            bg=style.BG,
            fg=style.ACCENT_HOVER,
            font=(style.FONT_FAMILY, 18, "bold"),
        ).grid(row=1, column=0, sticky="ew")

        ip_address = launchpad_ip_address() or "unavailable"
        tk.Label(
            self,
            text=f"IP {ip_address}",
            bg=style.BG,
            fg=style.SUBTLE,
            font=(style.FONT_FAMILY, 15, "bold"),
        ).grid(row=2, column=0, sticky="ew", pady=(8, 0))

        body = tk.Label(
            self,
            text="Artemis Launchpad manages the finite set of applications supported by this repository and starts them from a full-screen, Houston-style shell.",
            bg=style.BG,
            fg=style.SUBTLE,
            font=(style.FONT_FAMILY, 16),
            wraplength=760,
            justify="center",
        )
        body.grid(row=3, column=0, sticky="n", pady=28)

        style.make_button(self, "Update Launchpad", self._update_launchpad, width=18).grid(row=4, column=0, pady=18)

    def _update_launchpad(self) -> None:
        self._report_status("Checking for Launchpad updates...", False)

        def worker() -> None:
            try:
                completed = subprocess.run(
                    ["git", "pull", "--ff-only"],
                    cwd=str(ROOT_DIR),
                    check=False,
                    capture_output=True,
                    text=True,
                    timeout=120,
                )
                message = "\n".join(
                    part.strip()
                    for part in (completed.stdout, completed.stderr)
                    if part and part.strip()
                ).strip()
                self._report_status(message or "Launchpad update check complete.", completed.returncode != 0)
            except Exception as exc:
                self._report_status(f"Launchpad update failed: {exc}", True)

        threading.Thread(target=worker, daemon=True).start()
