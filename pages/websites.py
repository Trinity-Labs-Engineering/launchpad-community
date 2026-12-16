from __future__ import annotations

import tkinter as tk
from collections.abc import Callable

from pages import style
from pages.components.website_tile import WebsiteTile
from webkiosk.website_catalog import WebsiteSpec, website_catalog


class WebsitesPage(tk.Frame):
    def __init__(
        self,
        parent: tk.Misc,
        on_launch: Callable[[WebsiteSpec], None],
    ) -> None:
        super().__init__(parent, bg=style.BG)
        self._on_launch = on_launch
        self._websites = list(website_catalog())
        self._index = 0
        self._drag_start_x: int | None = None

        self.columnconfigure(1, weight=1)
        self.rowconfigure(1, weight=1)

        tk.Label(
            self,
            text="Websites",
            bg=style.BG,
            fg=style.TEXT,
            font=(style.FONT_FAMILY, 34, "bold"),
        ).grid(row=0, column=0, columnspan=3, sticky="ew", pady=(8, 0))

        self._prev_button = style.make_button(self, "<", self.previous, width=4)
        self._prev_button.grid(row=1, column=0, sticky="ns", padx=(0, 12), pady=28)

        self._stage = tk.Frame(self, bg=style.BG)
        self._stage.grid(row=1, column=1, sticky="nsew")
        self._stage.columnconfigure(0, weight=1)
        self._stage.rowconfigure(0, weight=1)

        self._next_button = style.make_button(self, ">", self.next, width=4)
        self._next_button.grid(row=1, column=2, sticky="ns", padx=(12, 0), pady=28)

        self._position = tk.Label(
            self,
            text="",
            bg=style.BG,
            fg=style.MUTED,
            font=(style.FONT_FAMILY, 13, "bold"),
        )
        self._position.grid(row=2, column=0, columnspan=3, sticky="ew", pady=(0, 8))

        for sequence, callback in (("<Left>", self.previous), ("<Right>", self.next)):
            self.bind_all(sequence, lambda _event, cb=callback: cb())
        self._stage.bind("<ButtonPress-1>", self._start_drag)
        self._stage.bind("<ButtonRelease-1>", self._end_drag)
        self._render()

    def refresh(self) -> None:
        self._render()

    def previous(self) -> None:
        if not self._websites:
            return
        self._index = (self._index - 1) % len(self._websites)
        self._render()

    def next(self) -> None:
        if not self._websites:
            return
        self._index = (self._index + 1) % len(self._websites)
        self._render()

    def _render(self) -> None:
        style.clear_children(self._stage)
        if not self._websites:
            self._position.configure(text="")
            return

        website = self._websites[self._index]
        tile = WebsiteTile(self._stage, website, self._on_launch)
        tile.grid(row=0, column=0, sticky="nsew")
        tile.bind("<ButtonPress-1>", self._start_drag)
        tile.bind("<ButtonRelease-1>", self._end_drag)
        self._position.configure(text=f"{self._index + 1} / {len(self._websites)}")

    def _start_drag(self, event: tk.Event) -> None:
        self._drag_start_x = int(event.x_root)

    def _end_drag(self, event: tk.Event) -> None:
        if self._drag_start_x is None:
            return
        delta = int(event.x_root) - self._drag_start_x
        self._drag_start_x = None
        if abs(delta) < 60:
            return
        if delta < 0:
            self.next()
        else:
            self.previous()
