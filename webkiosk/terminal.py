"""One local development terminal, with bounded output and a browser lease."""
from __future__ import annotations

import base64
import errno
import fcntl
import os
from pathlib import Path
import pwd
import select
import signal
import struct
import subprocess
import sys
import termios
import threading
import time
import uuid

from webkiosk.led_calibration import read_led_palette


BUFFER_LIMIT = 1024 * 1024
LEASE_SECONDS = 30
DEFAULT_COMMAND = Path(__file__).resolve().parents[1] / "appman" / "artemis.sh"


def terminal_available() -> bool:
    # Production runs as artemis. Never expose this shell as root or another user.
    try:
        dev = pwd.getpwnam("dev")
        return os.geteuid() == dev.pw_uid and Path(dev.pw_dir).is_dir() and Path("/bin/bash").is_file()
    except KeyError:
        return False


def dimensions(cols: object, rows: object) -> tuple[int, int]:
    if type(cols) is not int or type(rows) is not int or not (2 <= cols <= 500 and 1 <= rows <= 200):
        raise ValueError("Invalid terminal size.")
    return cols, rows


class TerminalSession:
    def __init__(self, cols: int, rows: int, *, home: Path, on_finished=lambda: None,
                 initial_command: Path | None = None, program: tuple[str, ...] = ()):
        self.session_id = uuid.uuid4().hex
        self.condition = threading.Condition(threading.RLock())
        self.input_lock = threading.Lock()
        self.buffer = bytearray()
        self.offset = 0
        self.last_seen = time.monotonic()
        self.stopping = False
        self.ended = False
        self.on_finished = on_finished
        self.master, slave = os.openpty()
        try:
            self.resize(cols, rows)
            username = pwd.getpwuid(os.geteuid()).pw_name
            env = dict(os.environ, HOME=str(home), USER=username, LOGNAME=username,
                       SHELL="/bin/bash", TERM="xterm-256color", COLORTERM="truecolor")
            env["ARTEMIS_FOOTSWITCH_COLORS"] = " ".join(read_led_palette())
            if initial_command is not None:
                env["ARTEMIS_TERMINAL_COMMAND"] = str(initial_command)
            else:
                env.pop("ARTEMIS_TERMINAL_COMMAND", None)
            env.pop("COLUMNS", None)
            env.pop("LINES", None)
            self.process = subprocess.Popen(
                [sys.executable, str(Path(__file__).with_name("terminal_child.py")), *program],
                stdin=slave, stdout=slave, stderr=slave, cwd=home, env=env,
                start_new_session=True,
            )
            os.set_blocking(self.master, False)
        except BaseException:
            os.close(self.master)
            raise
        finally:
            os.close(slave)
        self.thread = threading.Thread(target=self._read, daemon=True, name="launchpad-terminal")
        self.thread.start()

    def resize(self, cols: int, rows: int) -> None:
        cols, rows = dimensions(cols, rows)
        with self.condition:
            if not self.ended:
                fcntl.ioctl(self.master, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))

    def _read(self) -> None:
        try:
            while True:
                with self.condition:
                    if self.stopping or time.monotonic() - self.last_seen > LEASE_SECONDS:
                        break
                    if len(self.buffer) >= BUFFER_LIMIT:
                        self.condition.wait(0.2)
                        continue
                ready, _, _ = select.select([self.master], [], [], 0.2)
                if not ready:
                    if self.process.poll() is not None:
                        break
                    continue
                try:
                    data = os.read(self.master, min(65536, BUFFER_LIMIT - len(self.buffer)))
                except OSError as exc:
                    if exc.errno == errno.EIO:
                        break  # Linux PTY EOF
                    if exc.errno == errno.EAGAIN:
                        continue
                    raise
                if not data:
                    break
                with self.condition:
                    self.buffer.extend(data)
                    self.condition.notify_all()
        finally:
            # The foreground job may have a different process group from bash.
            groups = {self.process.pid}
            try:
                groups.add(os.tcgetpgrp(self.master))
            except OSError:
                pass
            for group in groups:
                if group > 0:
                    try:
                        os.killpg(group, signal.SIGHUP)
                    except (ProcessLookupError, PermissionError):
                        pass
            try:
                self.process.wait(timeout=0.5)
            except subprocess.TimeoutExpired:
                self.process.kill()
            for group in groups:
                if group > 0:
                    try:
                        os.killpg(group, signal.SIGKILL)
                    except (ProcessLookupError, PermissionError):
                        pass
            self.process.wait()
            with self.input_lock, self.condition:
                os.close(self.master)
                self.ended = True
                self.condition.notify_all()
            self.on_finished()

    def poll(self, after: int) -> dict:
        with self.condition:
            self.last_seen = time.monotonic()
            if type(after) is not int or not self.offset <= after <= self.offset + len(self.buffer):
                raise ValueError("Invalid terminal output offset.")
            consumed = after - self.offset
            del self.buffer[:consumed]
            self.offset = after
            self.condition.notify_all()
            if not self.buffer and not self.ended:
                self.condition.wait(0.75)
            data = bytes(self.buffer[:65536])
            return {"ok": True, "data": base64.b64encode(data).decode("ascii"),
                    "next": self.offset + len(data), "exited": self.ended and len(data) == len(self.buffer),
                    "exitCode": self.process.returncode if self.ended else None}

    def write(self, data: str) -> None:
        if not isinstance(data, str) or len(data.encode("utf-8")) > 65536:
            raise ValueError("Terminal input is too large.")
        pending = memoryview(data.encode("utf-8"))
        with self.input_lock:
            deadline = time.monotonic() + 3
            while pending:
                with self.condition:
                    if self.ended or self.stopping:
                        raise ValueError("Terminal has exited.")
                    self.last_seen = time.monotonic()
                try:
                    pending = pending[os.write(self.master, pending):]
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise ValueError("Terminal input stalled.")
                    select.select([], [self.master], [], 0.05)

    def close(self) -> None:
        with self.condition:
            self.stopping = True
            self.condition.notify_all()
        self.thread.join(timeout=4)


class TerminalManager:
    def __init__(self):
        self.lock = threading.Lock()
        self.session: TerminalSession | None = None

    def start(self, cols: int, rows: int, *, on_finished=lambda: None, program: tuple[str, ...] = ()) -> str:
        if program and os.geteuid() == 0:
            raise PermissionError("AppMan requires an unprivileged Launchpad account.")
        if not program and not terminal_available():
            raise PermissionError("Terminal is available only when Launchpad runs as dev.")
        dimensions(cols, rows)
        with self.lock:
            if self.session and not self.session.ended:
                raise ValueError("A terminal is already running. Close it or wait for its disconnected session to expire.")
            self.session = TerminalSession(
                cols,
                rows,
                home=Path(pwd.getpwuid(os.geteuid()).pw_dir),
                on_finished=on_finished,
                initial_command=None if program else DEFAULT_COMMAND,
                program=program,
            )
            return self.session.session_id

    def get(self, session_id: str) -> TerminalSession:
        with self.lock:
            if not self.session or session_id != self.session.session_id:
                raise ValueError("Terminal session is no longer available.")
            return self.session

    def close(self) -> None:
        with self.lock:
            if self.session:
                self.session.close()
                self.session = None
