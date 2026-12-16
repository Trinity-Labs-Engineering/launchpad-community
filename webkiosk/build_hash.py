from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
from pathlib import Path


MODULE_PATHS: tuple[tuple[str, Path], ...] = (
    ("artemis-fw", Path("src/artemis-fw")),
    ("houston", Path("src/houston")),
    ("meter", Path("src/houston/plugins/meter")),
    ("recorder8", Path("src/groovebox/plugins/recorder8")),
    ("launchpad", Path("src/launchpad")),
    ("onscreen-keyboard", Path("src/onscreen-keyboard")),
    ("waveforms", Path("src/waveforms")),
)
_COMMIT_PATTERN = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")
DEFAULT_COMMIT_MANIFEST = Path("/etc/artemis/build-commits.json")


def _default_repo_root() -> Path:
    # build_hash.py -> webkiosk -> launchpad -> src -> repository root
    return Path(__file__).resolve().parents[3]


def _commit_at_path(path: Path) -> str | None:
    if not path.is_dir():
        return None

    env = os.environ.copy()
    env["GIT_OPTIONAL_LOCKS"] = "0"
    try:
        result = subprocess.run(
            ["git", "-C", str(path), "rev-parse", "--show-toplevel", "HEAD^{commit}"],
            check=False,
            capture_output=True,
            text=True,
            timeout=2,
            env=env,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None

    output = result.stdout.strip().splitlines()
    if result.returncode != 0 or len(output) != 2:
        return None
    try:
        repository_root = Path(output[0]).resolve()
    except OSError:
        return None
    commit = output[1].strip().lower()
    if repository_root != path.resolve() or not _COMMIT_PATTERN.fullmatch(commit):
        return None
    return commit


def _manifest_commits(manifest_path: Path) -> dict[str, str]:
    try:
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return {}

    if not isinstance(payload, dict) or payload.get("format") != 1:
        return {}
    raw_commits = payload.get("commits")
    if not isinstance(raw_commits, dict):
        return {}

    commits: dict[str, str] = {}
    for name, value in raw_commits.items():
        if isinstance(name, str) and isinstance(value, str):
            commit = value.strip().lower()
            if _COMMIT_PATTERN.fullmatch(commit):
                commits[name] = commit
    return commits


def module_commits(
    repo_root: Path | None = None,
    manifest_path: Path | None = None,
) -> tuple[tuple[str, str], ...] | None:
    root = (repo_root or _default_repo_root()).resolve()
    configured_manifest = os.getenv("ARTEMIS_BUILD_COMMITS_FILE", "").strip()
    fallback = _manifest_commits(
        manifest_path
        or (Path(configured_manifest).expanduser() if configured_manifest else DEFAULT_COMMIT_MANIFEST)
    )
    commits: list[tuple[str, str]] = []
    for name, relative_path in MODULE_PATHS:
        # Development images retain Git metadata, so their current HEAD wins.
        # Release images use the commit manifest captured before metadata is
        # stripped from the copied source tree.
        commit = _commit_at_path(root / relative_path) or fallback.get(name)
        if commit is None:
            return None
        commits.append((name, commit))
    return tuple(commits)


def build_hash(repo_root: Path | None = None, manifest_path: Path | None = None) -> str | None:
    """Return the startup source fingerprint as four groups of four hex digits."""

    commits = module_commits(repo_root, manifest_path)
    if commits is None:
        return None

    source_graph = "".join(f"{name}={commit}\n" for name, commit in commits)
    compact = hashlib.sha256(source_graph.encode("ascii")).hexdigest()[:16]
    return "-".join(compact[index:index + 4] for index in range(0, 16, 4))
