from __future__ import annotations

import os
import pwd
import shutil
from dataclasses import dataclass
from pathlib import Path
from .release_document import read_document
from .release_notes import load_release_notes
from .terminal import terminal_available


ROOT_DIR = Path(__file__).resolve().parent.parent


def _catalog_release() -> dict:
    installed = load_release_notes() or {}
    if "launchpadVersion" in installed and "houstonVersion" in installed:
        return installed
    # A standalone development checkout has no image-embedded metadata.
    repo_root = Path(os.environ.get("ARTEMIS_REPO_ROOT") or ROOT_DIR.parent.parent)
    try:
        return read_document(repo_root / "RELEASE_NOTES.md")
    except (OSError, ValueError):
        return installed


IMAGE_RELEASE = _catalog_release()
VERSION = IMAGE_RELEASE.get("launchpadVersion", "unknown")
HOUSTON_VERSION = IMAGE_RELEASE.get("houstonVersion")


def _default_artemis_home() -> Path:
    configured = os.getenv("ARTEMIS_HOME", "").strip()
    if configured:
        return Path(configured).expanduser()

    home = Path.home()
    if home.name != "root":
        return home

    try:
        return Path(pwd.getpwnam("artemis").pw_dir).expanduser()
    except KeyError:
        return home


ARTEMIS_HOME = _default_artemis_home()
HOUSTON_DIR = Path(os.getenv("HOUSTON_DIR", str(ARTEMIS_HOME / "houston"))).expanduser()
MIXING_STATION_DIR = Path(os.getenv("MIXING_STATION_DIR", str(ARTEMIS_HOME / "ms"))).expanduser()
BOSCA_CEOIL_DIR = Path(os.getenv("BOSCA_CEOIL_DIR", str(ARTEMIS_HOME / "bosca-ceoil-blue"))).expanduser()


@dataclass(frozen=True)
class ApplicationSpec:
    app_id: str
    title: str
    description: str
    command_candidates: tuple[tuple[str, ...], ...]
    cwd: Path
    script_name: str
    icon_letter: str
    icon_primary: str
    icon_accent: str
    standard: bool = False
    install_note: str = ""
    uninstall_supported: bool = True
    native_keyboard: bool = False

    @property
    def script_path(self) -> Path:
        return ROOT_DIR / "lib" / self.script_name


APP_CATALOG: tuple[ApplicationSpec, ...] = (
    ApplicationSpec(
        app_id="houston",
        title="Houston",
        description="Artemis music workstation and live performance runtime.",
        command_candidates=(
            (str(HOUSTON_DIR / "main.sh"), "run"),
            (str(HOUSTON_DIR / "main.sh"), "-r"),
            (str(HOUSTON_DIR / "start_houston"),),
        ),
        cwd=HOUSTON_DIR,
        script_name="houston.sh",
        icon_letter="H",
        icon_primary="#242424",
        icon_accent="#ff9500",
        standard=True,
        install_note="Standard Artemis application. Public install script is a framework until the Houston repo is public.",
    ),
    ApplicationSpec(
        app_id="guitarix",
        title="Guitarix",
        description="Guitar amp and effects processing.",
        command_candidates=(
            (str(HOUSTON_DIR / "start_guitarix"),),
            (str(HOUSTON_DIR / "bin" / "start_guitarix"),),
            ("guitarix",),
        ),
        cwd=HOUSTON_DIR,
        script_name="guitarix.sh",
        icon_letter="G",
        icon_primary="#2f251f",
        icon_accent="#ffae42",
        install_note="Framework only here because Guitarix is already provisioned on this Artemis.",
        uninstall_supported=False,
        native_keyboard=True,
    ),
    ApplicationSpec(
        app_id="terminal",
        title="Terminal",
        description="Native development shell. Type exit to return to Launchpad.",
        command_candidates=(),
        cwd=Path("/home/dev"),
        script_name="",
        icon_letter=">_",
        icon_primary="#101820",
        icon_accent="#68e0a5",
        standard=True,
        install_note="Built into Launchpad for the dev account.",
    ),
    ApplicationSpec(
        app_id="mixing-station",
        title="Mixing Station",
        description="Digital mixer remote-control surface.",
        command_candidates=((str(MIXING_STATION_DIR / "start_mixingstation.sh"),),),
        cwd=MIXING_STATION_DIR,
        script_name="mixing_station.sh",
        icon_letter="M",
        icon_primary="#1f2d3a",
        icon_accent="#3bc9ff",
        install_note="Framework only here because Mixing Station is already provisioned on this Artemis.",
        uninstall_supported=False,
        native_keyboard=True,
    ),
    ApplicationSpec(
        app_id="bosca-ceoil",
        title="Bosca Ceoil Blue",
        description="Simple composition sketchpad for loops and ideas.",
        command_candidates=(
            (str(BOSCA_CEOIL_DIR / "run.sh"),),
            ("bosca-ceoil-blue",),
        ),
        cwd=BOSCA_CEOIL_DIR,
        script_name="bosca_ceoil.sh",
        icon_letter="B",
        icon_primary="#17324a",
        icon_accent="#7dd3fc",
        install_note="Framework for a future public fork.",
        uninstall_supported=False,
        native_keyboard=True,
    ),
)

APP_BY_ID = {app.app_id: app for app in APP_CATALOG}


def _environment_flag(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def application_launch_block_reason(app: ApplicationSpec) -> str:
    """Return why an application must not be launched in this boot profile."""
    if app.app_id == "terminal" and not terminal_available():
        return "Terminal is available only when Launchpad runs as dev."
    if app.app_id == "guitarix" and _environment_flag("ARTEMIS_GUITARIX_SERVICE_MANAGED"):
        return (
            "Guitarix is owned by the managed VL1/VL2 audio services in this profile; "
            "starting another engine is disabled."
        )
    return ""


def visible_app_catalog() -> tuple[ApplicationSpec, ...]:
    """Hide applications whose process ownership conflicts with the active profile."""
    return tuple(app for app in APP_CATALOG if not application_launch_block_reason(app))


def resolve_command(candidate: tuple[str, ...]) -> list[str] | None:
    if not candidate:
        return None

    program = candidate[0]
    resolved_program: str | None = None
    if os.path.isabs(program):
        if os.path.isfile(program) and os.access(program, os.X_OK):
            resolved_program = program
    else:
        resolved_program = shutil.which(program)

    if not resolved_program:
        return None
    return [resolved_program, *candidate[1:]]


def resolve_first_available_command(app: ApplicationSpec) -> list[str] | None:
    for candidate in app.command_candidates:
        resolved = resolve_command(candidate)
        if resolved is not None:
            return resolved
    return None


def installed_app_specs() -> list[ApplicationSpec]:
    installed: list[ApplicationSpec] = []
    for app in visible_app_catalog():
        if app.standard or resolve_first_available_command(app) is not None:
            installed.append(app)
    return installed
