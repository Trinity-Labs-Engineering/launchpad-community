from __future__ import annotations

import tkinter as tk
from collections.abc import Callable

from pages import style
from webkiosk.website_catalog import WebsiteSpec


class WebsiteTile(tk.Frame):
    def __init__(
        self,
        parent: tk.Misc,
        website: WebsiteSpec,
        on_launch: Callable[[WebsiteSpec], None],
    ) -> None:
        super().__init__(parent, bg=style.BG)
        self.website = website
        self._on_launch = on_launch

        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)

        card = tk.Frame(
            self,
            bg=style.PANEL,
            highlightthickness=2,
            highlightbackground=style.CARD_BORDER,
        )
        card.grid(row=0, column=0, sticky="nsew", padx=24, pady=18)
        card.columnconfigure(0, weight=1)
        card.rowconfigure(2, weight=1)

        icon = tk.Canvas(card, width=210, height=210, bg=style.PANEL, highlightthickness=0)
        icon.create_rectangle(12, 12, 198, 198, fill=website.icon_primary, outline=website.icon_accent, width=4)
        icon.create_text(
            105,
            105,
            text=website.icon_letter,
            fill=website.icon_accent,
            font=(style.FONT_FAMILY, 76, "bold"),
        )
        icon.grid(row=0, column=0, pady=(28, 12))

        tk.Label(
            card,
            text=website.title,
            bg=style.PANEL,
            fg=style.TEXT,
            font=(style.FONT_FAMILY, 30, "bold"),
        ).grid(row=1, column=0, sticky="ew")

        tk.Label(
            card,
            text=website.description,
            bg=style.PANEL,
            fg=style.SUBTLE,
            font=(style.FONT_FAMILY, 15),
            wraplength=560,
            justify="center",
        ).grid(row=2, column=0, sticky="n", padx=42, pady=(10, 12))

        controls = tk.Frame(card, bg=style.PANEL)
        controls.grid(row=3, column=0, sticky="ew", padx=42, pady=(0, 34))
        controls.columnconfigure(0, weight=1)

        button = style.make_button(controls, "Launch", self._launch)
        button.grid(row=0, column=0, sticky="ew", padx=6)

    def _launch(self) -> None:
        self._on_launch(self.website)
