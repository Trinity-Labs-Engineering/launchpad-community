"""Expose the bundled AppMan registry and its package-specific CLI commands."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess

from appman.bin.package_policy import DATA_PACKAGES, STANDARD_ONLY, system_allowed

APPMAN = Path(__file__).resolve().parents[1] / "appman" / "appman.sh"
DEFAULT_STATE_DIR = "/data/artemis/settings/appman"
DEFAULT_APPS_DIR = "/data/artemis/applications"
ACTIONS = {"install": "add", "update": "update", "remove": "remove", "launch": "run"}


def _package_paths() -> dict[str, str]:
    return {
        "APPMAN_STATE_DIR": os.environ.get("APPMAN_STATE_DIR") or DEFAULT_STATE_DIR,
        "APPMAN_APPS_DIR": os.environ.get("APPMAN_APPS_DIR") or DEFAULT_APPS_DIR,
    }


def _registry() -> dict:
    if not APPMAN.is_file():
        raise OSError("AppMan is unavailable on this image.")
    return json.loads(APPMAN.with_name("REGISTRY.json").read_text(encoding="utf-8"))


def package_catalog() -> list[dict]:
    catalog = []
    writable = system_allowed()
    env = dict(os.environ, APPMAN_DIR=str(APPMAN.parent), **_package_paths())
    for key, entry in _registry().items():
        installed = bool(entry.get("check")) and subprocess.run(
            ["/bin/bash", "-c", entry["check"]],
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5,
            check=False,
        ).returncode == 0
        restricted = (not writable and key not in DATA_PACKAGES
                      and any(entry.get(cmd) for cmd in ("add", "update", "remove")))
        catalog.append({
            "key": key,
            "title": entry.get("title", key),
            "description": entry.get("description", ""),
            "installed": installed,
            "actions": [action for action, command in ACTIONS.items()
                        if entry.get(command) and (not restricted or (installed and command == "run"))],
            "notes": [STANDARD_ONLY] if restricted else entry.get("notes", []),
        })
    return catalog


def requires_password(key, action) -> bool:
    # Called after package_command validates the key and action. Files installs
    # build tools inside its helper on writable systems.
    if action == "launch" or not system_allowed():
        return False
    steps = _registry().get(key, {}).get(ACTIONS.get(action), [])
    return ((key == "files" and action in ("install", "update"))
            or any("sudo" in step or ("flatpak-app.sh" in step and action in ("update", "remove")) for step in steps))


def package_command(key: object, action: object) -> tuple[str, ...]:
    if not isinstance(key, str) or not isinstance(action, str) or action not in ACTIONS:
        raise ValueError("Unknown package action.")
    command = ACTIONS[action]
    entry = _registry().get(key)
    if not entry or not entry.get(command) or key.startswith("-"):
        raise ValueError("That action is unavailable for this package.")
    if command != "run" and key not in DATA_PACKAGES and not system_allowed():
        raise ValueError(STANDARD_ONLY)
    path_settings = tuple(f"{name}={path}" for name, path in _package_paths().items())
    arguments = ("/usr/bin/env", *path_settings, "/bin/bash", str(APPMAN), command, key)
    # The React dialog confirms removal before opening the program.
    return (*arguments, "--yes") if action == "remove" else arguments
