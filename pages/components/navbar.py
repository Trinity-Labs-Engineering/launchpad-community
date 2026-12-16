from __future__ import annotations

import tkinter as tk
from collections.abc import Callable

from pages import style


class NavBar(tk.Frame):
    def __init__(self, parent: tk.Misc, navigate: Callable[[str], None], power: Callable[[], None]) -> None:
        super().__init__(parent, bg=style.BG)
        self._navigate = navigate
        self._power = power
        self._buttons: dict[str, tk.Button] = {}

        for column in range(6):
            self.columnconfigure(column, weight=1, uniform="nav")
        items = (
            ("apps", "Apps", lambda: self._navigate("apps")),
            ("websites", "Websites", lambda: self._navigate("websites")),
            ("installer", "Install", lambda: self._navigate("installer")),
            ("wifi", "Wi-Fi", lambda: self._navigate("wifi")),
            ("about", "About", lambda: self._navigate("about")),
            ("power", "Power", self._power),
        )
        for index, (key, label, command) in enumerate(items):
            if command is None:
                spacer = tk.Label(self, text="", bg=style.BG)
                spacer.grid(row=0, column=index, sticky="nsew", padx=5)
                continue
            button = style.make_button(self, label, command)
            button.configure(height=2)
            button.grid(row=0, column=index, sticky="nsew", padx=5)
            self._buttons[key] = button

    def set_active(self, page_name: str) -> None:
        for key, button in self._buttons.items():
            if key == page_name:
                button.configure(bg="#3a2818", highlightbackground=style.ACCENT)
            else:
                button.configure(bg="#1f1f1f", highlightbackground="#3d3d3d")
