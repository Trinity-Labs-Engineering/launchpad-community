# Launchpad licence and acknowledgements

[Community code licence and earlier grants](COMMUNITY.md)

## Existing Terms and Credits

SPDX-License-Identifier: GPL-2.0-or-later

Trinity Labs licenses its original code in this repository under the GNU General Public License as published by the Free Software Foundation, either version 2 or (at your option) any later version. It is distributed without warranty. File-specific notices apply to the material they identify. Third-party code, linked libraries, artwork, recordings, models and prebuilt components retain their respective terms. [Full GPL version 2](GPL-2.0.txt)

## Dependencies and credits

AppMan supplies the program registry and carries a BSD-licensed nnn fork. Software installed through the registry retains its publisher’s terms. Launchpad uses pySerial (Chris Liechti and contributors, BSD) for the firmware connection. The recovery terminal uses GTK, VTE and PyGObject from the operating system. The kiosk uses Chromium. Installed package versions and their copyright files are available on the device under `/usr/share/doc/`. [AppMan credits](../appman/COPYING/README.md) · [Python requirement](../requirements.txt) · [System dependencies](../bin/init.sh)

The checked-in `services/artemis-btmidi` is the opt-in Bluetooth MIDI service. Its build recipe includes CPython, Bleak and dbus-fast. The collected notices also identify the build tools. The precise build inputs for this prebuilt ELF still need confirmation. [Bluetooth MIDI notices](bluetooth-midi-notices.txt)

## Web interface

The UI uses React, Lucide icons and the shared Artemis on-screen keyboard. xterm.js and its fit addon provide the terminal. Creato Display Black is by Anugrah Pasau, with “Creato Display” reserved under the SIL Open Font License 1.1. Vite copies the font and runtime package notices into the production UI. The lockfile also identifies development tools. [UI notices](../ui/public/THIRD-PARTY-NOTICES.txt) · [Dependency versions](../ui/package-lock.json)

The TONE3000 and Ultimate Guitar marks in the interface identify their respective services. The project code grant covers Trinity’s software. Permission for third-party logos and artwork must come from their rights holders. [Interface assets](../ui/src/assets)
