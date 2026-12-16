#!/usr/bin/env python3
"""Validate the browser artifacts without Node, npm, or source timestamps."""

from html.parser import HTMLParser
from pathlib import Path
import sys
from urllib.parse import unquote, urlsplit


class AssetReferences(HTMLParser):
    def __init__(self):
        super().__init__()
        self.paths = []
        self.scripts = 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "script" and attrs.get("src"):
            self.scripts += 1
            self.paths.append(attrs["src"])
        if tag == "link" and set(attrs.get("rel", "").split()) & {
            "stylesheet", "modulepreload", "preload"
        } and attrs.get("href"):
            self.paths.append(attrs["href"])


def validate(dist: Path, extension: Path) -> None:
    def require_file(path):
        if not path.is_file() or path.stat().st_size == 0:
            raise ValueError(f"missing or empty browser asset: {path}")

    index = dist / "index.html"
    require_file(index)
    references = AssetReferences()
    references.feed(index.read_text(encoding="utf-8"))
    if not references.scripts:
        raise ValueError(f"no application script referenced by {index}")
    for reference in references.paths:
        url = urlsplit(reference)
        if url.scheme or url.netloc:
            raise ValueError(f"browser asset must be packaged locally: {reference}")
        path = (dist / unquote(url.path).lstrip("/")).resolve()
        if not path.is_relative_to(dist.resolve()):
            raise ValueError(f"browser asset escapes dist: {reference}")
        require_file(path)
    for path in dist.rglob("*"):
        if path.is_file():
            require_file(path)
    for name in ("onscreen-keyboard.js", "onscreen-keyboard.css"):
        require_file(extension / name)


if __name__ == "__main__":
    try:
        if len(sys.argv) != 3:
            raise ValueError("usage: validate_assets.py UI_DIST EXTENSION_DIRECTORY")
        validate(Path(sys.argv[1]), Path(sys.argv[2]))
    except (OSError, ValueError) as error:
        print(f"Launchpad asset validation failed: {error}", file=sys.stderr)
        sys.exit(1)
