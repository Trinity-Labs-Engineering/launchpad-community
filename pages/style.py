from __future__ import annotations

import tkinter as tk
from tkinter import ttk


BG = "#050505"
PANEL = "#101010"
PANEL_ALT = "#171717"
TEXT = "#ffffff"
MUTED = "#9ca3af"
SUBTLE = "#d1d5db"
ACCENT = "#f97316"
ACCENT_HOVER = "#ffb661"
ERROR = "#ff7f7f"
SUCCESS = "#86efac"
CARD_BORDER = "#3a3a3a"

FONT_FAMILY = "Inter"
WINDOW_WIDTH = 1280
WINDOW_HEIGHT = 720


def configure_root(root: tk.Tk) -> None:
    root.configure(background=BG)
    root.title("Launchpad")
    root.geometry(f"{WINDOW_WIDTH}x{WINDOW_HEIGHT}")
    root.minsize(960, 540)
    root.attributes("-fullscreen", True)
    root.attributes("-topmost", True)
    root.config(cursor="none")


def configure_ttk(root: tk.Tk) -> None:
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass
    style.configure(
        "Launchpad.Horizontal.TProgressbar",
        troughcolor=PANEL_ALT,
        background=ACCENT,
        bordercolor=PANEL_ALT,
        lightcolor=ACCENT,
        darkcolor=ACCENT,
    )


def make_button(parent: tk.Misc, text: str, command=None, *, width: int | None = None) -> tk.Button:
    return tk.Button(
        parent,
        text=text,
        command=command,
        width=width or 10,
        bg="#1f1f1f",
        fg=TEXT,
        activebackground="#2c241f",
        activeforeground=TEXT,
        highlightbackground="#3d3d3d",
        highlightcolor=ACCENT,
        bd=1,
        relief="solid",
        font=(FONT_FAMILY, 14, "bold"),
        padx=14,
        pady=10,
    )


def clear_children(widget: tk.Misc) -> None:
    for child in widget.winfo_children():
        child.destroy()
