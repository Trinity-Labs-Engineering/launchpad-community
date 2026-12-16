from __future__ import annotations

import json
import os
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from webkiosk.data_paths import launchpad_log_dir


ROOT_DIR = Path(__file__).resolve().parents[1]
REPO_LOG_DIR = ROOT_DIR / "logs"


def _timestamp() -> str:
    return datetime.now().astimezone().isoformat(timespec="microseconds")


def _clean_event(value: Any) -> str:
    cleaned = str(value or "").strip()
    return cleaned or "event"


def _log_dirs() -> tuple[Path, ...]:
    dirs: list[Path] = []
    for path in (launchpad_log_dir(), REPO_LOG_DIR):
        resolved = path.expanduser()
        if resolved not in dirs:
            dirs.append(resolved)
    return tuple(dirs)


def append_json_log(name: str, event: str, **fields: Any) -> None:
    record = {
        "timestamp": _timestamp(),
        "event": _clean_event(event),
        **fields,
    }
    line = json.dumps(record, sort_keys=True, default=str)
    filename = f"{_clean_event(name)}.jsonl"
    for log_dir in _log_dirs():
        try:
            log_dir.mkdir(parents=True, exist_ok=True)
            with open(log_dir / filename, "a", encoding="utf-8") as log:
                log.write(line + "\n")
        except OSError:
            continue


def append_text_log(name: str, message: str) -> None:
    line = f"[{time.strftime('%Y-%m-%d %H:%M:%S%z')}] {message}"
    filename = f"{_clean_event(name)}.log"
    for log_dir in _log_dirs():
        try:
            log_dir.mkdir(parents=True, exist_ok=True)
            with open(log_dir / filename, "a", encoding="utf-8") as log:
                log.write(line + "\n")
        except OSError:
            continue


def prune_logs(max_bytes: int | None = None) -> None:
    limit = max_bytes
    if limit is None:
        try:
            limit = int(os.getenv("LAUNCHPAD_LOG_MAX_BYTES", "10485760"))
        except (TypeError, ValueError):
            limit = 10485760
    if limit <= 0:
        return
    for log_dir in _log_dirs():
        if not log_dir.exists():
            continue
        for path in log_dir.glob("*"):
            try:
                if path.is_file() and path.stat().st_size > limit:
                    path.rename(path.with_suffix(path.suffix + ".old"))
            except OSError:
                continue
