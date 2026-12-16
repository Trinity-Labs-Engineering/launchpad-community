from __future__ import annotations

import subprocess

try:
    from webkiosk.website_catalog import ALLOWED_DOMAINS, build_kiosk_command, resolve_chromium
except ModuleNotFoundError:
    from website_catalog import ALLOWED_DOMAINS, build_kiosk_command, resolve_chromium


def repl() -> None:
    chromium_bin = resolve_chromium()
    if chromium_bin is None:
        print("Error: missing executable (chromium, chromium-browser, or google-chrome).")
        return

    while True:
        print("0: Exit")
        for index, site in enumerate(ALLOWED_DOMAINS, start=1):
            print(f"{index}: {site}")

        try:
            site_index = input("Enter Site index: ")
        except EOFError:
            break
        try:
            if site_index == "0":
                break
            site = ALLOWED_DOMAINS[int(site_index)-1]
            subprocess.run(build_kiosk_command(chromium_bin, site), check=False)
        except Exception as exc:
            print(f"Error: {exc!r}")


if __name__ == "__main__":
    repl()
