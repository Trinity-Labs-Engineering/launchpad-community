#!/usr/bin/env python3
"""Native Wayland recovery terminal and the shared Wayland keyboard."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import sys

import gi

gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
gi.require_version("GtkLayerShell", "0.1")
gi.require_version("Vte", "2.91")
from gi.repository import Gdk, GLib, Gtk, GtkLayerShell, Pango, Vte  # noqa: E402


APP_DIR = Path(__file__).resolve().parent.parent
DEFAULT_COMMAND = APP_DIR / "run_recovery.sh"
FOOTSWITCH_SEQUENCES = ("\x1b[25~", "\x1b[26~", "\x1b[28~", "\x1b[29~", "\x1b[31~")
# Native recovery runs after the Launchpad process has released the UART. Add
# the application root explicitly so it can subscribe directly to that same
# hardware event source without relying on the closed browser session.
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))


sys.path.insert(0, str(APP_DIR.parent / "onscreen-keyboard" / "native"))
from gtk_keyboard.keyboard import KEYBOARD_CSS, RecoveryKeyboard  # noqa: E402


CSS = b"""
window, .terminal-shell { background: #090909; }
.recovery-toggle {
  min-width: 44px; min-height: 44px; padding: 0; margin: 8px;
  border: 1px solid #53616c; border-radius: 6px;
  background: #293640; color: #edf3f7; font-size: 24px;
}
.recovery-controls {
  padding: 6px; background: #202830;
}
.recovery-controls label {
  margin: 0 10px; color: #edf3f7; font: bold 20px sans-serif;
}
.recovery-controls button {
  min-width: 48px; min-height: 48px; padding: 6px 12px; margin-left: 6px;
  border: 1px solid #53616c; border-radius: 6px;
  background: #293640; color: #edf3f7; font: 20px sans-serif;
}
"""


class RecoveryTerminal(Gtk.Window):
    def __init__(self) -> None:
        super().__init__(title="Artemis Recovery Terminal")
        self.set_decorated(False)
        self.connect("destroy", Gtk.main_quit)
        self.connect("destroy", self._stop_footswitch)
        self.footswitch_unsubscribe = None
        self.footswitch_colors = ""
        GtkLayerShell.init_for_window(self)
        GtkLayerShell.set_namespace(self, "artemis-recovery-terminal")
        # Chromium's fullscreen kiosk can occupy TOP on some wlroots builds.
        # Recovery is an explicit modal handoff, so it must be above that
        # surface even while the browser shutdown is still in progress.
        GtkLayerShell.set_layer(self, GtkLayerShell.Layer.OVERLAY)
        for edge in (
            GtkLayerShell.Edge.LEFT,
            GtkLayerShell.Edge.RIGHT,
            GtkLayerShell.Edge.TOP,
            GtkLayerShell.Edge.BOTTOM,
        ):
            GtkLayerShell.set_anchor(self, edge, True)
        GtkLayerShell.set_keyboard_mode(self, GtkLayerShell.KeyboardMode.EXCLUSIVE)

        overlay = Gtk.Overlay()
        overlay.get_style_context().add_class("terminal-shell")
        self.add(overlay)

        self.terminal = Vte.Terminal()
        # Pango's 22pt is approximately 29px at the device DPI, matching the
        # React terminal's 28px default while retaining the TUI's full layout.
        self.font_size = 22
        self._apply_font_size()
        self.terminal.set_scrollback_lines(4000)
        self.terminal.set_allow_hyperlink(False)
        self.terminal.connect("window-title-changed", self._terminal_title_changed)
        self.guided_font_size = None
        self.terminal.set_cursor_blink_mode(Vte.CursorBlinkMode.OFF)
        self.terminal.connect("child-exited", lambda *_args: self.destroy())
        overlay.add(self.terminal)

        self.toggle = Gtk.Button(label="☰")
        self.toggle.set_tooltip_text("Show recovery terminal controls")
        self.toggle.set_halign(Gtk.Align.END)
        self.toggle.set_valign(Gtk.Align.START)
        self.toggle.set_focus_on_click(False)
        self.toggle.get_style_context().add_class("recovery-toggle")
        self.toggle.connect("clicked", self._show_controls)
        overlay.add_overlay(self.toggle)

        self.controls = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        self.controls.set_halign(Gtk.Align.FILL)
        self.controls.set_valign(Gtk.Align.START)
        self.controls.get_style_context().add_class("recovery-controls")
        self.controls.pack_start(Gtk.Label(label="Recovery Terminal"), False, False, 0)
        self.controls.pack_start(self._control_button("Text −", self._smaller_text), False, False, 0)
        self.controls.pack_start(self._control_button("Text +", self._larger_text), False, False, 0)
        spacer = Gtk.Box()
        self.controls.pack_start(spacer, True, True, 0)
        self.controls.pack_start(self._control_button("Keyboard", self._show_keyboard), False, False, 0)
        self.controls.pack_start(self._control_button("Hide", self._hide_controls), False, False, 0)
        self.controls.pack_start(self._control_button("Return to Launchpad", self._close), False, False, 0)
        overlay.add_overlay(self.controls)

        self.keyboard = RecoveryKeyboard(self._keyboard_hidden)
        self._start_footswitch()
        from firmware_control import FirmwareControlServer, handle_command
        from webkiosk.artemis_footswitch import firmware_flash_exclusive, ping_firmware
        helper = os.environ.get("LAUNCHPAD_USB_TRANSFER_HELPER", "/usr/local/sbin/artemis-usb-transfer")
        self.firmware_control = FirmwareControlServer(
            lambda command: handle_command(
                command, ping=ping_firmware, exclusive=firmware_flash_exclusive,
                helper=helper, restored=lambda: GLib.idle_add(self._restore_footswitch),
            )
        )
        self.connect("destroy", lambda *_args: self.firmware_control.close())
        self._spawn_shell()

    def _terminal_title_changed(self, terminal: Vte.Terminal) -> None:
        # The public-key QR needs more rows than the maintenance menu. Keep
        # both codes visible on the pedal without asking for manual zooming.
        if terminal.get_window_title() == "Artemis Prod To Dev":
            if self.guided_font_size is None:
                self.guided_font_size = self.font_size
                self.font_size = 12
                self._apply_font_size()
        elif self.guided_font_size is not None:
            self.font_size = self.guided_font_size
            self.guided_font_size = None
            self._apply_font_size()

    def _start_footswitch(self) -> None:
        try:
            from webkiosk.artemis_footswitch import subscribe_footswitch_events
            from webkiosk.led_calibration import read_led_palette

            self.footswitch_colors = " ".join(read_led_palette())

            self.footswitch_unsubscribe = subscribe_footswitch_events(
                self._footswitch_event,
            )
        except Exception as exc:
            print(f"recovery footswitch unavailable: {exc}", file=sys.stderr)

    def _restore_footswitch(self) -> bool:
        if self.footswitch_unsubscribe is None:
            self._start_footswitch()
        return False

    def _stop_footswitch(self, *_args) -> None:
        if self.footswitch_unsubscribe is not None:
            self.footswitch_unsubscribe()
            self.footswitch_unsubscribe = None

    def _footswitch_event(self, event: dict) -> None:
        if not event.get("pressed"):
            return
        switch_id = int(event.get("switchId") or event.get("switch") or 0)
        if 1 <= switch_id <= len(FOOTSWITCH_SEQUENCES):
            GLib.idle_add(self._send_footswitch_key, switch_id)

    def _send_footswitch_key(self, switch_id: int) -> bool:
        self.terminal.feed_child(FOOTSWITCH_SEQUENCES[switch_id - 1].encode())
        return False

    @staticmethod
    def _control_button(label: str, callback) -> Gtk.Button:
        button = Gtk.Button(label=label)
        button.set_focus_on_click(False)
        button.connect("clicked", callback)
        return button

    def _apply_font_size(self) -> None:
        self.terminal.set_font(Pango.FontDescription(f"Monospace {self.font_size}"))

    def _smaller_text(self, _button=None) -> None:
        self.font_size = max(8, self.font_size - 1)
        self._apply_font_size()
        self.terminal.grab_focus()

    def _larger_text(self, _button=None) -> None:
        self.font_size = min(28, self.font_size + 1)
        self._apply_font_size()
        self.terminal.grab_focus()

    def _show_controls(self, _button=None) -> None:
        self.toggle.hide()
        self.controls.show_all()

    def _hide_controls(self, _button=None) -> None:
        self.controls.hide()
        self.toggle.show()
        self.terminal.grab_focus()

    def _close(self, _button=None) -> None:
        self.destroy()

    def _spawn_shell(self) -> None:
        command = os.environ.get("ARTEMIS_RECOVERY_COMMAND", str(DEFAULT_COMMAND))
        shell_command = (
            'printf "Artemis native recovery terminal\\n\\n"; '
            '"$ARTEMIS_RECOVERY_COMMAND"; status=$?; '
            'printf "\\nRecovery tool exited with status %s. An interactive shell is now available.\\n" "$status"; '
            'exec /bin/bash --noprofile --norc'
        )
        env = os.environ.copy()
        env["ARTEMIS_RECOVERY_COMMAND"] = command
        env["ARTEMIS_RECOVERY_FIRMWARE_SOCKET"] = str(self.firmware_control.path)
        env["TERM"] = "xterm-256color"
        env["COLORTERM"] = "truecolor"
        env["ARTEMIS_FOOTSWITCH_COLORS"] = self.footswitch_colors
        envv = [f"{name}={value}" for name, value in env.items()]
        self.terminal.spawn_async(
            Vte.PtyFlags.DEFAULT,
            str(APP_DIR),
            ["/bin/bash", "--noprofile", "--norc", "-c", shell_command],
            envv,
            GLib.SpawnFlags.DEFAULT,
            None,
            None,
            -1,
            None,
            self._spawned,
            None,
        )

    def _spawned(self, _terminal: Vte.Terminal, pid: int, error: GLib.Error | None, *_args) -> None:
        if error is not None:
            print(f"could not start recovery shell: {error}", file=sys.stderr)
        elif pid <= 0:
            print("could not start recovery shell: VTE returned no child process", file=sys.stderr)

    def _keyboard_hidden(self) -> None:
        self.terminal.grab_focus()

    def _show_keyboard(self, _button=None) -> None:
        self.terminal.grab_focus()
        self.keyboard.show_all()

    def start(self) -> None:
        self.show_all()
        self.controls.hide()
        self.toggle.show()
        self.terminal.grab_focus()


def check_runtime() -> None:
    missing = [command for command in ("wtype", "/bin/bash") if shutil.which(command) is None]
    if missing:
        raise RuntimeError(f"missing recovery runtime commands: {', '.join(missing)}")
    if not GtkLayerShell.is_supported():
        raise RuntimeError("the compositor does not support wlr-layer-shell")


def install_styles() -> None:
    provider = Gtk.CssProvider()
    provider.load_from_data(CSS + KEYBOARD_CSS)
    screen = Gdk.Screen.get_default()
    if screen is not None:
        Gtk.StyleContext.add_provider_for_screen(screen, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)


def main() -> int:
    check_runtime()
    install_styles()
    window = RecoveryTerminal()
    window.start()
    Gtk.main()
    window.keyboard.destroy()
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"Artemis native recovery terminal failed: {exc}", file=sys.stderr)
        raise SystemExit(1)
