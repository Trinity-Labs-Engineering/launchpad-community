from __future__ import annotations

import tkinter as tk
from collections.abc import Callable

from pages import style
from pages.components.app_tile import AppTile
from webkiosk.app_catalog import ApplicationSpec, installed_app_specs


class AppsPage(tk.Frame):
    def __init__(
        self,
        parent: tk.Misc,
        on_run: Callable[[ApplicationSpec], None],
        on_update: Callable[[ApplicationSpec], None],
        on_delete: Callable[[ApplicationSpec], None],
        show_installer: Callable[[], None],
    ) -> None:
        super().__init__(parent, bg=style.BG)
        self._on_run = on_run
        self._on_update = on_update
        self._on_delete = on_delete
        self._show_installer = show_installer
        self._apps: list[ApplicationSpec] = []
        self._index = 0
        self._drag_start_x: int | None = None

        self.columnconfigure(1, weight=1)
        self.rowconfigure(1, weight=1)

        tk.Label(
            self,
            text="Launchpad",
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

    def refresh(self) -> None:
        self._apps = installed_app_specs()
        if self._index >= len(self._apps):
            self._index = max(0, len(self._apps) - 1)
        self._render()

    def previous(self) -> None:
        if not self._apps:
            return
        self._index = (self._index - 1) % len(self._apps)
        self._render()

    def next(self) -> None:
        if not self._apps:
            return
        self._index = (self._index + 1) % len(self._apps)
        self._render()

    def _render(self) -> None:
        style.clear_children(self._stage)
        if not self._apps:
            empty = tk.Frame(self._stage, bg=style.BG)
            empty.grid(row=0, column=0, sticky="nsew")
            empty.columnconfigure(0, weight=1)
            empty.rowconfigure(0, weight=1)
            tk.Label(
                empty,
                text="No applications are installed",
                bg=style.BG,
                fg=style.TEXT,
                font=(style.FONT_FAMILY, 28, "bold"),
            ).grid(row=0, column=0, sticky="s")
            style.make_button(empty, "Open Installer", self._show_installer).grid(row=1, column=0, pady=20)
            self._position.configure(text="")
            return

        app = self._apps[self._index]
        tile = AppTile(self._stage, app, self._on_run, self._on_update, self._on_delete)
        tile.grid(row=0, column=0, sticky="nsew")
        tile.bind("<ButtonPress-1>", self._start_drag)
        tile.bind("<ButtonRelease-1>", self._end_drag)
        self._position.configure(text=f"{self._index + 1} / {len(self._apps)}")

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
