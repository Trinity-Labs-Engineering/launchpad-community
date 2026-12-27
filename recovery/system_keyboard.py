#!/usr/bin/env python3
"""Touch keyboard for the focused application on Artemis Wayland."""

from __future__ import annotations

import argparse
import fcntl
import os
from pathlib import Path
import select
import sys

from recovery_terminal import (
    GLib, Gtk, GtkLayerShell, RecoveryKeyboard, check_runtime, install_styles,
)


def show_keyboard_toggle(owner: select.poll, *, start_open: bool = False, password: bool = False) -> None:
    toggle = Gtk.Window(title="Artemis On-Screen Keyboard")
    toggle.set_decorated(False)
    toggle.set_resizable(False)
    GtkLayerShell.init_for_window(toggle)
    GtkLayerShell.set_namespace(toggle, "artemis-keyboard-toggle")
    GtkLayerShell.set_layer(toggle, GtkLayerShell.Layer.OVERLAY)
    GtkLayerShell.set_anchor(toggle, GtkLayerShell.Edge.RIGHT, True)
    GtkLayerShell.set_anchor(toggle, GtkLayerShell.Edge.BOTTOM, True)
    GtkLayerShell.set_keyboard_mode(toggle, GtkLayerShell.KeyboardMode.NONE)
    toggle.connect("destroy", Gtk.main_quit)

    keyboard = RecoveryKeyboard(Gtk.main_quit if start_open else toggle.show_all, clipboard_tools=not password)
    button = Gtk.Button(label="⌨")
    button.set_tooltip_text("Show on-screen keyboard")
    button.set_focus_on_click(False)
    button.get_style_context().add_class("recovery-toggle")
    toggle.add(button)

    def open_keyboard(_button: Gtk.Button) -> None:
        toggle.hide()
        keyboard.show_all()

    def check_owner() -> bool:
        if owner.poll(0):
            Gtk.main_quit()
            return False
        return True

    button.connect("clicked", open_keyboard)
    if start_open:
        keyboard.show_all()
        print("ready", flush=True)
    else:
        toggle.show_all()
    GLib.timeout_add(250, check_owner)
    Gtk.main()
    keyboard.destroy()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("owner_pid", type=int)
    parser.add_argument("--show", action="store_true")
    parser.add_argument("--password", action="store_true")
    args = parser.parse_args()
    runtime = Path(os.environ["XDG_RUNTIME_DIR"])
    display = Path(os.environ["WAYLAND_DISPLAY"]).name
    try:
        owner_fd = os.pidfd_open(args.owner_pid)
    except ProcessLookupError:
        return 0
    try:
        owner = select.poll()
        owner.register(owner_fd, select.POLLIN)
        lock_path = runtime / f"artemis-keyboard-{display}.lock"
        with lock_path.open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return 0
            if not owner.poll(0):
                check_runtime()
                install_styles()
                show_keyboard_toggle(owner, start_open=args.show, password=args.password)
    finally:
        os.close(owner_fd)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (KeyError, OSError, RuntimeError, ValueError) as exc:
        print(f"Artemis On-Screen Keyboard unavailable: {exc}", file=sys.stderr)
        raise SystemExit(1)
