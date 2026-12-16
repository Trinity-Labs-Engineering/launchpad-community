from __future__ import annotations

import tkinter as tk
from collections.abc import Callable

from pages import style
from webkiosk.app_catalog import ApplicationSpec, resolve_first_available_command, visible_app_catalog


class InstallerPage(tk.Frame):
    def __init__(self, parent: tk.Misc, on_install: Callable[[ApplicationSpec], None]) -> None:
        super().__init__(parent, bg=style.BG)
        self._on_install = on_install
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)

        tk.Label(
            self,
            text="Installer",
            bg=style.BG,
            fg=style.TEXT,
            font=(style.FONT_FAMILY, 32, "bold"),
        ).grid(row=0, column=0, sticky="ew", pady=(8, 16))

        self._list = tk.Frame(self, bg=style.BG)
        self._list.grid(row=1, column=0, sticky="nsew")
        self._list.columnconfigure(0, weight=1)

    def refresh(self) -> None:
        style.clear_children(self._list)
        for row, app in enumerate(visible_app_catalog()):
            installed = resolve_first_available_command(app) is not None or app.standard
            item = tk.Frame(
                self._list,
                bg=style.PANEL,
                highlightthickness=1,
                highlightbackground=style.CARD_BORDER,
            )
            item.grid(row=row, column=0, sticky="ew", pady=7)
            item.columnconfigure(1, weight=1)

            icon = tk.Canvas(item, width=74, height=74, bg=style.PANEL, highlightthickness=0)
            icon.create_rectangle(10, 10, 64, 64, fill=app.icon_primary, outline=app.icon_accent, width=3)
            icon.create_text(37, 37, text=app.icon_letter, fill=app.icon_accent, font=(style.FONT_FAMILY, 25, "bold"))
            icon.grid(row=0, column=0, rowspan=2, padx=16, pady=12)

            tk.Label(
                item,
                text=app.title,
                bg=style.PANEL,
                fg=style.TEXT,
                font=(style.FONT_FAMILY, 18, "bold"),
                anchor="w",
            ).grid(row=0, column=1, sticky="ew", pady=(12, 0))

            note = app.install_note or app.description
            tk.Label(
                item,
                text=note,
                bg=style.PANEL,
                fg=style.MUTED,
                font=(style.FONT_FAMILY, 12),
                wraplength=690,
                justify="left",
                anchor="w",
            ).grid(row=1, column=1, sticky="ew", pady=(2, 12))

            label = "Installed" if installed else "Install"
            button = style.make_button(item, label, lambda selected=app: self._on_install(selected), width=11)
            button.grid(row=0, column=2, rowspan=2, padx=16, pady=16, sticky="nsew")
            if installed:
                button.configure(text="Update")
