"""Offline touchscreen recovery. Runs outside Launchpad, Chromium and VTE."""
import os
from pathlib import Path
from queue import Empty, Queue
import subprocess
import sys
import threading
import tkinter as tk

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from webkiosk import recovery

BG, PANEL, EDGE = '#121212', '#222222', '#404040'
TEXT, MUTED, ORANGE = '#ececec', '#bcbcbc', '#F15025'
FONT = 'Creato Display'
SSH = ['sudo', '-n', '/usr/local/sbin/artemis-ssh-access']


class Panel:
    def __init__(self, window):
        self.window = window
        window.title('Artemis Recovery')
        window.configure(bg=BG, cursor='none')
        window.geometry('1560x720+0+0')
        window.attributes('-fullscreen', True)
        window.protocol('WM_DELETE_WINDOW', self.retry)
        self.exit_code = 0
        self.busy = False
        self.keyboard = None
        self.results = Queue()
        self.home()
        window.after(100, self.poll)

    def clear(self):
        self.stop_keyboard()
        for child in self.window.winfo_children():
            child.destroy()

    def label(self, text, x, y, width, height, size=26, color=TEXT):
        item = tk.Label(self.window, text=text, font=(FONT, -size), fg=color,
                        bg=BG, anchor='w', justify='left', wraplength=width-10)
        item.place(x=x, y=y, width=width, height=height)
        return item

    def button(self, text, command, x, y, width, height=78, primary=False):
        button = tk.Button(self.window, text=text, command=command, font=(FONT, -27),
                           fg=TEXT, bg=ORANGE if primary else PANEL, activeforeground='white',
                           activebackground='#a3391c' if primary else PANEL, relief='flat', highlightthickness=2,
                           highlightbackground=BG if primary else EDGE, highlightcolor=ORANGE,
                           wraplength=width-24, bd=0)
        button.place(x=x, y=y, width=width, height=height)

    def retry(self):
        if not self.busy:
            self.window.quit()

    def terminal(self):
        self.exit_code = 10
        self.window.quit()

    def home(self):
        self.clear()
        self.label('ARTEMIS', 48, 26, 220, 42, 26, ORANGE)
        self.label('System Recovery', 48, 72, 1030, 74, 56)
        self.button('Return to Launchpad', self.retry, 1112, 46, 400, 92, True)
        failure = os.getenv('ARTEMIS_KIOSK_FAILURE', 'Launchpad is unavailable.')
        self.label(failure, 48, 150, 1460, 68, 26, MUTED)
        actions = [
            ('Fresh Browser', lambda: self.confirm('Fresh Browser',
             'Use a clean browser until restart. Your saved browser profile and sign-ins will stay on the device.',
             recovery.fresh_profile)),
            ('Rebuild Launchpad', lambda: self.confirm('Rebuild Launchpad',
             'Restore the bundled interface and use a fresh browser until restart. Your sounds and settings will stay in place.',
             recovery.rebuild)),
            ('Roll Back Update', lambda: self.work('Checking System Slots', recovery.rollback_target, self.review)),
            ('Set Device Password', lambda: self.work('Checking Device Password', self.configured,
             lambda ready: self.finished('A device password is already set.') if ready else self.password())),
            ('Recovery Terminal', lambda: self.work('Checking Device Password', self.configured,
             lambda ready: self.terminal() if ready else self.password())),
            ('Restart Artemis', lambda: self.confirm('Restart Artemis',
             'Save any work and eject USB storage before restarting.', self.restart, 'Restart')),
        ]
        for i, (name, callback) in enumerate(actions):
            self.button(name, callback, 48 + i % 3 * 496, 248 + i // 3 * 146, 472, 126)
        self.label('Try Fresh Browser first. Open Recovery Terminal for Houston repair, files and AppMan.',
                   48, 564, 1450, 60, 24, MUTED)
        if Path('/etc/artemis/development-user').exists():
            self.button('Build From Source', lambda: self.confirm('Build From Source',
                        'Recompile Launchpad on a writable development card. Internet access may be required.',
                        lambda: recovery.rebuild(source=True)), 48, 630, 470, 68)

    @staticmethod
    def restart():
        recovery.run(recovery.usb_transfer._command('reboot'))
        return 'Restarting Artemis…'

    @staticmethod
    def configured():
        return b'password_configured=1' in recovery.run([*SSH, 'status']).splitlines()

    def review(self, info):
        self.confirm('Roll Back Update',
                     f"Restart from {info['target']} ({info['version'] or 'verified system'}) instead of {info['current']}? "
                     "Save your work first. This changes the OS only. Firmware and shared data stay in place.",
                     lambda: recovery.rollback(info['target']), 'Roll Back and Restart')

    def confirm(self, title, description, operation, action=None):
        self.clear()
        self.label('SYSTEM RECOVERY', 92, 90, 1200, 50, 24, ORANGE)
        self.label(title, 92, 154, 1350, 90, 54)
        self.label(description, 92, 258, 1320, 168, 30, MUTED)
        self.button('Cancel', self.home, 92, 510, 400, 98)
        self.button(action or title, lambda: self.work(title, operation), 874, 510, 594, 98, True)

    def work(self, title, operation, done=None):
        if self.busy:
            return
        self.busy = True
        self.clear()
        self.label(title, 92, 122, 1360, 90, 52)
        self.label('Please wait. Keep Artemis powered on.', 92, 235, 1360, 110, 28, MUTED)

        def worker():
            try:
                self.results.put((done or self.finished, operation()))
            except Exception as error:
                self.results.put((self.error, str(error)))

        threading.Thread(target=worker, daemon=True).start()

    def poll(self):
        try:
            callback, result = self.results.get_nowait()
        except Empty:
            pass
        else:
            self.busy = False
            callback(result)
        self.window.after(100, self.poll)

    def error(self, message):
        self.finished(message, 'Recovery Unavailable')

    def finished(self, message, title='Recovery Status'):
        self.clear()
        self.label(title, 92, 122, 1360, 90, 52)
        self.label(message, 92, 235, 1360, 180, 30, MUTED)
        self.button('Back to Recovery', self.home, 92, 510, 440, 98)
        self.button('Return to Launchpad', self.retry, 930, 510, 538, 98, True)

    def stop_keyboard(self):
        if self.keyboard and self.keyboard.poll() is None:
            self.keyboard.terminate()
            self.keyboard.wait(timeout=3)
        self.keyboard = None

    def show_keyboard(self, _event=None):
        if not self.keyboard or self.keyboard.poll() is not None:
            self.keyboard = subprocess.Popen([sys.executable, ROOT / 'recovery/system_keyboard.py',
                                              str(os.getpid()), '--show', '--password'])

    def password(self):
        self.clear()
        self.label('Set Device Password', 42, 16, 640, 64, 42)
        self.button('Cancel', self.home, 980, 14, 252, 70)
        self.button('Save Password', self.save_password, 1246, 14, 274, 70, True)
        self.fields = []
        for x, title in [(44, 'Device Password'), (794, 'Confirm Password')]:
            self.label(title, x, 88, 710, 44, 24, MUTED)
            entry = tk.Entry(self.window, show='•', font=(FONT, -28), bg=PANEL, fg=TEXT,
                             insertbackground=TEXT, relief='flat', highlightthickness=2,
                             highlightcolor=ORANGE, highlightbackground=EDGE)
            entry.place(x=x, y=138, width=720, height=68)
            entry.bind('<ButtonRelease-1>', self.show_keyboard)
            self.fields.append(entry)
        self.hint = self.label('Use at least six characters. Setting a local password leaves SSH disabled.',
                               44, 210, 1440, 54, 22, MUTED)
        self.fields[0].focus_set()

    def save_password(self):
        value, again = (field.get() for field in self.fields)
        if value != again or len(value) < 6 or len(value.encode()) > 128:
            self.hint.configure(text='Enter matching passwords of at least six characters and at most 128 bytes.', fg=ORANGE)
            return

        def save():
            recovery.run([*SSH, 'setup-password'], input=value.encode())
            return 'Password saved. Open Recovery Terminal to use the maintenance tools.'

        self.work('Setting Device Password', save)


if __name__ == '__main__':
    root = tk.Tk()
    panel = Panel(root)
    root.mainloop()
    panel.stop_keyboard()
    root.destroy()
    sys.exit(panel.exit_code)
