from __future__ import annotations

import tkinter as tk
from collections.abc import Callable

from pages import style
from webkiosk.app_catalog import ApplicationSpec


class AppTile(tk.Frame):
    def __init__(
        self,
        parent: tk.Misc,
        app: ApplicationSpec,
        on_run: Callable[[ApplicationSpec], None],
        on_update: Callable[[ApplicationSpec], None],
        on_delete: Callable[[ApplicationSpec], None],
    ) -> None:
        super().__init__(parent, bg=style.BG)
        self.app = app
        self._on_run = on_run
        self._on_update = on_update
        self._on_delete = on_delete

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
        icon.create_rectangle(12, 12, 198, 198, fill=app.icon_primary, outline=app.icon_accent, width=4)
        icon.create_text(
            105,
            105,
            text=app.icon_letter,
            fill=app.icon_accent,
            font=(style.FONT_FAMILY, 76, "bold"),
        )
        icon.grid(row=0, column=0, pady=(28, 12))

        tk.Label(
            card,
            text=app.title,
            bg=style.PANEL,
            fg=style.TEXT,
            font=(style.FONT_FAMILY, 30, "bold"),
        ).grid(row=1, column=0, sticky="ew")

        tk.Label(
            card,
            text=app.description,
            bg=style.PANEL,
            fg=style.SUBTLE,
            font=(style.FONT_FAMILY, 15),
            wraplength=560,
            justify="center",
        ).grid(row=2, column=0, sticky="n", padx=42, pady=(10, 12))

        controls = tk.Frame(card, bg=style.PANEL)
        controls.grid(row=3, column=0, sticky="ew", padx=42, pady=(0, 34))
        actions = (
            (("Run", self._run),)
            if app.standard
            else (("Update", self._update), ("Run", self._run), ("Delete", self._delete))
        )
        for column in range(len(actions)):
            controls.columnconfigure(column, weight=1, uniform="tile-actions")

        for col, (label, callback) in enumerate(actions):
            button = style.make_button(controls, label, callback)
            button.grid(row=0, column=col, sticky="ew", padx=6)

    def _run(self) -> None:
        self._on_run(self.app)

    def _update(self) -> None:
        self._on_update(self.app)

    def _delete(self) -> None:
        self._on_delete(self.app)
