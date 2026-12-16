"""Boot-correlated startup timings; wall-clock corrections cannot distort spans."""
from contextlib import contextmanager
import os
from pathlib import Path
import time

from webkiosk.launchpad_logging import append_json_log

try:
    BOOT_ID = Path('/proc/sys/kernel/random/boot_id').read_text().strip()
except OSError:
    BOOT_ID = ''


def startup_event(stage: str, state: str, **fields) -> None:
    append_json_log('startup', 'startup_stage', stage=stage, state=state,
                    bootId=BOOT_ID, pid=os.getpid(),
                    bootElapsedMs=round(time.monotonic() * 1000, 3), **fields)


@contextmanager
def startup_span(stage: str):
    started = time.monotonic()
    startup_event(stage, 'started')
    try:
        yield
    except BaseException as exc:
        startup_event(stage, 'failed', durationMs=round((time.monotonic() - started) * 1000, 3), error=str(exc))
        raise
    else:
        startup_event(stage, 'finished', durationMs=round((time.monotonic() - started) * 1000, 3))
