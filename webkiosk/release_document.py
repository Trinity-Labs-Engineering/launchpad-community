"""Read the Artemis OS release document used by image builds and source checkouts."""
import re
from pathlib import Path
from typing import Any

# The URL fragment gives the centre and size of the red ellipse, in percentages
# of the device screenshot. Without a fragment, show the screenshot as captured.
IMAGE_LINE = re.compile(r"!\[([^\]]+)\]\(([^\s)#]+)(?:#([\d.,]+))?\)")
IMAGE_FILE = re.compile(r"[A-Za-z0-9_-]+\.(?:png|jpg|webp)")


def _read_image(line: str, document: Path) -> dict[str, Any]:
    match = IMAGE_LINE.fullmatch(line)
    if not match:
        raise ValueError(f"{document}: expected a Markdown screenshot with alt text")
    alt, source, fragment = match.groups()
    file = Path(source).name
    if not IMAGE_FILE.fullmatch(file):
        raise ValueError(f"{document}: expected a PNG, JPG or WebP screenshot filename")
    image: dict[str, Any] = {"file": file, "alt": alt}
    if fragment:
        try:
            highlight = [float(value) for value in fragment.split(",")]
        except ValueError:
            highlight = []
        if (len(highlight) != 4 or not all(0 <= value <= 100 for value in highlight)
                or not all(highlight[2:])):
            raise ValueError(f"{document}: screenshot ellipse needs centre X, centre Y, width and height percentages")
        image["highlight"] = highlight
    return image


def read_document(path: Path) -> dict[str, Any]:
    """Parse the version header and the pages (or legacy flat list) under # Changes."""
    lines = path.read_text(encoding="utf-8").splitlines()
    lines = [line.rstrip() for line in lines if line.strip()]
    if len(lines) < 6 or lines[0] != "# Version Number" or lines[4] != "# Changes":
        raise ValueError(f"{path}: expected a version header followed by # Changes and a bullet list")
    versions = {}
    for product, line in zip(("Artemis-OS", "Houston", "Launchpad"), lines[1:4]):
        prefix = product + " "
        if not line.startswith(prefix):
            raise ValueError(f"{path}: expected a {product} version line")
        value = line[len(prefix):].strip()
        if not value or len(value) > 120:
            raise ValueError(f"{path}: expected a short {product} version")
        versions[product] = value
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]+){2}", versions["Artemis-OS"]):
        raise ValueError(f"{path}: expected an Artemis-OS version like 1.1.1")

    pages: list[dict[str, Any]] = []
    current: dict[str, Any] = {"changes": []}
    for line in lines[5:]:
        if line.startswith("<!--") and line.endswith("-->"):
            continue
        if line.startswith("## "):
            if current.get("title") and not current["changes"]:
                raise ValueError(f"{path}: {current['title']!r} needs at least one bullet")
            if current["changes"]:
                pages.append(current)
            current = {"title": line[3:].strip(), "changes": []}
        elif line.startswith("![") and current.get("title") and not current["changes"] and "image" not in current:
            current["image"] = _read_image(line, path)
        elif line.startswith(("- ", "* ")):
            current["changes"].append(line[2:].strip())
        elif line[0].isspace() and current["changes"]:
            current["changes"][-1] += " " + line.strip()
        else:
            raise ValueError(f"{path}: expected a page heading, screenshot or bullet, got {line!r}")
    if not current["changes"]:
        raise ValueError(f"{path}: each page needs at least one bullet")
    pages.append(current)

    document = {
        "osVersion": versions["Artemis-OS"],
        "houstonVersion": versions["Houston"],
        "launchpadVersion": versions["Launchpad"],
        "title": f"Artemis-OS {versions['Artemis-OS']}",
        "changes": [change for page in pages for change in page["changes"]],
    }
    if any("title" in page for page in pages):
        document["pages"] = pages
    return document
