# Launchpad

[Contributing](CONTRIBUTING.md) · [Software licence and exceptions](COPYING/COMMUNITY.md)

The Artemis OS release notes supply the versions shown on the Houston tile and the System page.

Launchpad is the Artemis program selector. Its service starts Houston by default after the device splash. On a direct boot, Houston initializes the firmware. The navbar above the Houston Home tiles offers Updates, Wi-Fi, and USB transfer. The physical Home button opens a shortcut to return to the Launchpad program selector. A saved choice to boot into Launchpad still takes effect, and Launchpad handles recovery if Houston cannot start.

If Launchpad cannot display at all (for example, its packaged React assets or
Chromium are unavailable), the boot supervisor opens `recovery/recovery_terminal.py`.
This is a React-independent GTK/VTE terminal which runs `run_recovery.sh` by
default. The terminal is a borderless Wayland layer surface; its corner menu
reveals an overlaid top bar without permanently consuming a terminal row. Its
matching native keyboard is a non-focus-stealing Wayland layer surface and
injects input through `wtype`; it starts hidden and exists only for the lifetime
of the recovery terminal. The recovery terminal defaults to the same approximate
text scale as the React terminal so the complete `artemis.sh` layout fits without
manual zooming. A single clean Launchpad exit retries the normal kiosk. Three
short exits or three boots of the same slot without a rendered kiosk interface open
the native recovery terminal. If the compositor or the native terminal
cannot start, systemd hands tty1 to the recovery login after repeated failures.

For an on-device smoke test, open Launchpad's development Terminal, expand
**More**, choose **Debug mode**, and confirm the dialog. This performs a
one-shot handoff to the same native recovery path used for hard kiosk startup
failures. Exiting the native terminal retries the normal React kiosk; the
choice is intentionally not persisted across boots.

Houston and Groovebox are supported as standard Artemis applications. Other applications are optional and are exposed only when they are present locally or installable through this repository's support scripts.

Graphical third-party apps launched on Artemis Wayland have a keyboard button
at the bottom right. Tap a text field, then tap the keyboard button to type.
Use **Hide** to dismiss the keyboard and reveal the app underneath.

System → System → Audio switches the shared JACK buffer between **32 frames
(default)** and **64 frames**. Launchpad resizes the running JACK server,
checks the live size, then saves it for future boots. JACK and the resident
Guitarix engines keep running.
To return to 32 frames, close the active app and select 32 in Audio.

The preference lives at `/data/artemis/config/jack-buffer-size` (overridden by
`ARTEMIS_JACK_BUFFER_FILE`). At boot, `artemis-audio-buffer.service` reads it
into `/run/artemis-audio/buffer.env` for audio service startup. Launchpad
reads the current size from JACK, including after a same-session change.

## Current Brief

- Provide a full-screen, touch-friendly selector for Artemis applications.
- Run Launchpad as a React application inside a single Chromium kiosk.
- Accept native application web links through the local-only `POST /api/kiosk/open` endpoint with a JSON `url`. HTTP(S) destinations open with the managed Webkiosk profile and touch controls; paths, queries, and fragments are preserved.
- Manage supported apps through a finite repository-owned catalog rather than a general-purpose app store.
- Install, run, update, and delete optional supported applications from the Apps carousel. Houston is run-only because its lifecycle is managed by Artemis.
- Launch curated websites or Google for general browsing from the same kiosk. A landscape browser toolbar with 88px touch targets and a 108px height provides Back, Forward, Reload, add-to-Websites, zoom, and audio controls. Scrolling into a page hides the toolbar; swiping down toward the top reveals it again, including on sites with nested scrolling panels. The top-centre chevron also reveals hidden controls, and the toolbar can be hidden manually. The website reserves space below the toolbar (or its 64px collapsed strip), including fixed and sticky site headers, so browser controls do not cover the page. Showing or hiding controls preserves the reading position. A persistent thin bottom-centre home bar returns to Launchpad with a tap or an upward swipe starting on the bar. Short, sideways, and cancelled drags do not exit. Browser controls retain their size when page zoom changes.
- Allow the current page to be saved into the Websites carousel, with favorites persisted in Launchpad state.
- Tap the address field to expand it and edit with the shared on-screen keyboard. Enter or Go opens the address; bare domains default to HTTPS, local hosts accept HTTP, and search terms open Google. Cancel or hiding the keyboard restores the current address. Address text stays case-sensitive and is not replaced by background refreshes while editing.
- Show a reserved download strip below the browser toolbar, including when the toolbar is collapsed. It reports actual downloaded bytes and percentage when the total is known, an indeterminate indicator otherwise, and paused, completed, cancelled, or interrupted states. Concurrent transfers share the progress indicator. Progress survives page navigation, and completion feedback stays visible for ten seconds or until dismissed. Existing download routing into Downloads and NAM/IR import staging is unchanged.
- Provide a centred, zoom-only website viewer settings dialog and a separate centred audio dialog with Mono/Stereo, volume, and mute controls. The Houston-style in-page keyboard remains available automatically for text fields.
- Bring up the Launchpad browser audio path by activating both firmware virtual loops, starting or reusing JACK, and mapping logical browser L/R to the crossed Artemis codec channels (JACK channel 2/VL1/left and channel 1/VL2/right). On Rev-E, the firmware route uses the legacy bypass markers and independently places V1 at A_PRE and V2 at B_PRE, with placement readback. Launchpad restores its volume and mute settings when reclaiming the route from an app. Mono selects MIX/MIX firmware outputs; Stereo selects Bus A/Bus B without restarting the browser stream.
- Route website NAM/IR downloads into the user-files `Imports/NAM` and `Imports/IR` staging areas; ZIP packs go to `Imports` and are safely expanded there. Houston imports these into its protected `data/NAM` and `data/IR` libraries. The sorter also supports completed files in user-files `Downloads` and Houston `data/Downloads`. Other downloaded files remain visible in Downloads.
- Preserve Tone3000 website provenance through the same staging/import flow. Supported downloads whose URL, redirect URL, blob origin, or referrer has the exact `tone3000.com` hostname or a subdomain first use `Downloads/tone3000-web`. Chromium rejects hidden directory names in suggested download paths, so this inbox must not start with a dot; the sorter still accepts the legacy `.tone3000-web` inbox. The sorter publishes an adjacent `<filename>.provenance.json` before each completed asset, including every NAM/IR in a ZIP, with `{ "version": 1, "source": "t3k", "origin": "webkiosk" }`. Houston carries these optional fields into its existing v1 collection manifests and selects Tone3000 NAM artwork. Other sites, USB files, and existing untagged assets keep generic artwork; filenames alone never identify Tone3000 content. A metadata write failure is logged and the asset still imports normally.
- Provide dedicated NAM and IR tabs, each opening two large cards: Import over USB and Manage library. The simplified library combines installed Houston assets with pending imports, offers search, rename and confirmed deletion, and shows known preset references before changes. Illustrated USB import guides cover: connect, enable USB, copy into the correct Imports folder, eject on the computer, and finish USB transfer. Completion requires a successful return to locally mounted storage. Houston finishes importing the assets when opened.
- Provide a Recordings tab for saved Houston loops and WAV/MP3/FLAC samples, with search, loop/sample filters, rename, confirmed deletion, and guided USB import/export. Keep loop sessions atomic and hide internal files and NAM/IR assets from the audio library.
- Provide a separate Storage summary and archive controls.
- Merge archived NAM models into the existing `NAM/Amps` and `NAM/Pedals` libraries, renaming individual files on collisions and updating imported preset and collection references. Older archived `Amps-import-*` and `Pedals-import-*` folders are merged back into those standard libraries. Existing models and presets are preserved, with rollback if the merge fails.
- Provide an Updates page with USB and Wi-Fi tabs. USB guides users through deleting selected old bundles, connecting, copying, ejecting, and installing a signed RAUC bundle. Wi-Fi checks the published release manifest, guides bundle cleanup, downloads with byte-based progress and verifies size/SHA-256 before offering installation. Required firmware flashing and restart remain part of the existing update status flow.
- Hand the user-files volume exclusively between Artemis and a USB host. The UI blocks file operations and application/website launches while the host owns the volume and requires the user to eject it on the host before returning it to Artemis.
- Provide website viewer audio mode, volume, and mute controls backed by the firmware route and mixer.
- Provide a Wi-Fi page backed by `nmcli`, with an inline password-visibility control and every discovered network listed below the connection fields.
- Provide a combined Power page with Launchpad version, IP address, and a restart-scoped 16-digit source fingerprint covering artemis-fw, Houston, meter, recorder8, Launchpad, the on-screen keyboard, and waveforms, plus confirmed controls to restart Launchpad, restart Artemis, or safely shut Artemis down without relying on Houston.
- Match Houston's React kiosk style: dark surfaces, orange emphasis, touch-first controls, and no Qt dependency.

## Project Layout

```text
launchpad/
  README.md
  start_launchpad.sh
  main.py
  ui/
    src/
    package.json
  webkiosk/
    app_catalog.py
    website_catalog.py
    process_runner.py
    audio_routing.py
    wifi_manager.py
    osk_manager.py
    file_manager.py
    usb_transfer.py
  assets/
    launchpad-icon.svg
  lib/
    houston.sh
    groovebox.sh
    guitarix.sh
    mixing_station.sh
    bosca_ceoil.sh
  pages/
    apps.py
    websites.py
    installer.py
    wifi.py
    about.py
    style.py
    components/
      navbar.py
      app_tile.py
```

## Supported Applications

The supported application list lives in `webkiosk/app_catalog.py`. Installer support is deliberately finite: an app must be added to the catalog and must have a matching script in `lib/`.

Each support script uses the same action format:

```bash
./lib/<app>.sh install
./lib/<app>.sh update
./lib/<app>.sh uninstall
./lib/<app>.sh status
```

The two standard applications appear next to each other at the start of the Apps carousel. Launching Groovebox reuses the managed JACK server, reapplies Launchpad's canonical UART virtual-loop route, hands off the footswitch UART, and starts `/home/dev/groovebox/main.sh run`. Logical Groovebox L/R is mapped to the Artemis codec's crossed channel order (`system:*_2`, then `system:*_1`).

## MIDI Navigation

The Artemis MIDI input can operate Launchpad through the same navigation flow as
the five physical footswitches. Program Changes use wire values **0–127**; a
controller displaying programs **1–128** needs one added to the numbers below.

| Footswitch | Press PC | Release PC | Launchpad action |
| --- | --- | --- | --- |
| FS1 | 6 | 11 | Scroll up, then previous page |
| FS2 | 7 | 12 | Scroll down, then next page |
| FS3 | 8 | 13 | Previous carousel item |
| FS4 | 9 | 14 | Activate selected item |
| FS5 | 10 | 15 | Next carousel item |

Launchpad stores its own receive map at `data/launchpad/midi/map.md` beneath the
Houston data directory (`LAUNCHPAD_STATE_DIR/midi/map.md` when overridden). On
first use it copies only the `FS1 Press` … `FS5 Release` Program Change rows from
Houston's `data/midi/map.md`, including customized addresses. If Houston has no
map yet, it uses the table above. Existing Launchpad maps are preserved; edit
`program: FS1 Press` style rows or remove a row to disable that action. Other
Houston commands, Control Changes, and note messages do not navigate Launchpad.
`GET /api/midi/map` reports the map and selected input channel/mode.

The input channel and receive/thru/off mode follow Houston's saved MIDI input
settings, defaulting to channel 1 and thru. Settings and mapping changes are
loaded when Launchpad acquires the UART, including after returning from Houston
or firmware recovery; restart Launchpad to apply manual edits immediately.
Disabling the Footswitch / MIDI UART control suspends both input sources.
MIDI press and release events share the physical footswitch stream and sequence;
Launchpad acts on presses, so release messages do not cause a second navigation.
The UART listener closes during app handoff and reconnects on return. This input
uses the firmware MIDI port.

On a direct Houston boot, the device reports readiness when the Houston interface renders and sends its heartbeat. When booting into Launchpad, readiness requires a loaded catalog and painted controls. The browser retries a failed readiness callback and identifies the current server instance, so an old page cannot validate a restarted server. `/api/ui-ready` exposes that in-memory readiness with the process ID, boot ID, instance ID and elapsed ready time for the RAUC boot-health gate. An HTTP listener or running kiosk supervisor alone is not a successful Launchpad boot. Readiness remains latched during a normal app handoff, but becomes false when the server shuts down or its browser exits.

Several catalog scripts are framework implementations because the corresponding public repositories or device constraints are not ready yet:

- `houston.sh`: framework until the public Houston repo goes live.
- `groovebox.sh`: run/status integration; install, update, and removal belong to the Artemis system image.
- `guitarix.sh`: framework because Guitarix is already installed on this Artemis.
- `mixing_station.sh`: framework because Mixing Station is already installed on this Artemis.
- `bosca_ceoil.sh`: framework for the future Bosca Ceoil Blue public fork.

## Running

### Development terminal

When Launchpad runs as the Linux `dev` account, **Apps → Terminal** opens a
fullscreen native Bash terminal in that account's home directory (`/home/dev`).
It uses a real controlling PTY and xterm.js, including shell history, job control,
ANSI colours, Unicode, scrollback, and interactive programs such as `nano`, `top`
and `btop`. It starts `appman/artemis.sh` as its initial program, then leaves an
interactive Bash shell available when that menu exits. Commands have the normal
permissions and environment of `dev`; `sudo` prompts work in the terminal.

Terminal starts with its touch controls, cursor decoration and onscreen keyboard
hidden. Touch the screen to reveal the controls and cursor; after three seconds
without touching, they hide again, including any open keyboard or toolbar.
Footswitches and physical typing do not reveal these overlays. Use **Keyboard**
in the terminal controls to open the onscreen keyboard. Text stays case-sensitive without
automatic capitalization; Enter sends a return and keeps the keyboard open.
The keyboard overlays the lower terminal rows. **HIDE** reveals those rows,
and **Keyboard** reopens text entry. The default
font is 28px. The top bar's scrollable symbol strip starts with `/`, `\`, `~`
and backtick, and includes all ASCII punctuation, digits and `£` without changing
keyboard layouts. **More** exposes font sizing, Alt, Home/End, paging, Insert,
and F1–F12; extra keys can be scrolled horizontally. **Ctrl** and **Alt**
apply to the next onscreen or symbol-strip character. Physical keyboards also work normally.

Type `exit` and press Enter to return to Launchpad, or use Ctrl-D at an empty
shell prompt. **Close** ends the session and its foreground job. The terminal
also closes on Launchpad shutdown; an abandoned browser session expires after
30 seconds. A terminal reserves local storage against USB export and system
updates while it is open.

Terminal is hidden and its API refuses access when Launchpad runs as another
account, including production's `artemis` user and root. Its POST API requires a
loopback client, matching local Host/Origin, JSON, and a session ID. Open it from
the Python-served built UI (`http://127.0.0.1:8764`); the separate Vite development
origin is intentionally not authorized for shell access.

After pulling the changes, run `./main.sh -l build` from artemis-os and restart
Launchpad. The build installs the added xterm dependencies if they are missing.

Terminal regression checks: `python3 -m unittest tests.test_terminal` from
`src/launchpad`. The dev-account API tests skip on other accounts; PTY tests use
temporary homes and do not alter the developer's shell configuration.

On a new Debian/Ubuntu installation, initialize the runtime and build the UI first:

```bash
./init.sh
```

This installs Chromium, Python, Node.js/npm, NetworkManager (`nmcli`), JACK tools, and the locked UI dependencies. It then builds `ui/dist`.

```bash
./start_launchpad.sh
```

The launcher builds `ui/dist` with npm if needed, then starts the local Python API/static server and opens Chromium at `http://127.0.0.1:8764/`.

The browser extension is staged in `LaunchpadExtension` beneath the Chromium
profile. Its worker filename and numeric manifest version are derived from the
packaged assets, while `version_name` retains the release label. This prevents
Chromium from restarting an obsolete cached download handler after an update.
The runtime extension path stays fixed, and browser cookies and sign-ins remain
in the existing profile.

Run `npm --prefix ui run test:browser-routing` for the real Chromium download
regression. It checks an existing-profile upgrade, worker wake, browser restart,
retained cookies/storage, and ZIP extraction into the IR library using an offline
Tone3000 fixture. It uses Houston's installed Playwright and `/usr/bin/chromium`;
`PLAYWRIGHT_MODULE` and `CHROMIUM_BIN` can override those locations.

The launcher looks for Python in this order:

1. `LAUNCHPAD_PYTHON_BIN`
2. `./.venv/bin/python`
3. `/home/artemis/houston/conv/.venv/bin/python`
4. `python3`

For browserless development or smoke testing:

```bash
python3 main.py --no-kiosk
npm --prefix ui run dev
```

## Desktop Entry

Example desktop entry for boot or desktop testing:

```ini
[Desktop Entry]
Type=Application
Version=1.0
Name=Launchpad
Comment=Launch Artemis apps
Exec=/home/artemis/launchpad/start_launchpad.sh
Path=/home/artemis/launchpad
Icon=/home/artemis/launchpad/assets/launchpad-icon.svg
Terminal=false
Categories=AudioVideo;Audio;
StartupNotify=true
```

## Notes

- Launchpad does not install arbitrary applications.
- The file manager never accepts an absolute path. Its Artemis Data root is confined to `HOUSTON_DATA_DIR`; it never exposes `/data/system` or paths outside that root. Recording and update actions remain constrained to their dedicated user-files roots.
- Production user files use exFAT, which has no symbolic links. Containment is still rechecked in the API; non-exFAT development overrides are intended only for a trusted local user who could already access those files directly.
- Valid recording session directories are atomic. Rename changes the name in `recording.json` (or legacy `session.json`) while preserving the directory/recording ID used by songs; delete removes the complete session. Track files and session metadata cannot be managed independently. Standalone WAV files are ordinary user files, so renaming one changes its filename.
- Software update installation is explicit, limited to canonical non-symlink `.raucb` files beneath `Updates`, and delegated to the root-owned USB-transfer helper. Launchpad keeps the RAUC job in the API server, so its update panel persists while navigating. The percentage and stage text come from RAUC's system D-Bus `Progress` property; Launchpad deliberately shows an indeterminate state rather than inventing a percentage before RAUC reports one. A failed job remains visible with its RAUC details and can reattempt the same verified bundle; a verified success exposes a guarded restart action. On a fresh Launchpad start it also checks RAUC's persistent A/B slot state, so an interrupted update appears as both a recovery popup and a persistent notice on the Updates tab when the known-good rootfs was retained.
- The update status flow completes required STM32 flashing (and retries failed flashes) through the fixed `artemis-fw` tool and the image under `stm32cube/artemis-fw/images`. Flashing temporarily reserves the UART and blocks app/website handoff. A successful RAUC install writes a persistent requirement on `/data`; after rebooting into the new A/B slot, its now-current firmware image must be flashed before the release announcement can be dismissed or another software bundle can be installed.
- The top-level Storage page reports aggregate space only: the user transfer volume is grouped by recordings, downloads, updates, imports, and other user files; the data partition is grouped by transfer-drive reservation, Artemis application data, logs, settings/system data, and other protected data. The NAM, IR, and Recordings tabs replace general-purpose file navigation in the UI. The confined file API remains available for existing storage and update operations.
- The USB-visible filesystem is a host-readable transfer image stored on `ARTEMIS-DATA`; the live ext4 `ARTEMIS-DATA` filesystem itself is intentionally never exported. See [`../../build/USB_DATA_TRANSFER.md`](../../build/USB_DATA_TRANSFER.md).
- Launchpad keeps process launches non-blocking so the UI remains responsive.
- Houston and Groovebox launch through their current `$ARTEMIS_HOME/<app>/main.sh run` paths.
- Website audio routing is best-effort until browser audio ports exist; the monitor is armed before navigation and again from the website viewer extension when pages load.

## USB imports and recordings

Open **NAM** or **IR**, choose **Import over USB**, connect the USB data cable,
and tap **Enable USB**. Choose **Manage library** instead to browse, search, rename
or delete that asset type. Installed Houston assets and pending USB imports are
combined, with pending files labelled **Awaiting import**. File extensions and
folders are preserved when renaming. Known preset references require an explicit
acknowledgement before rename or deletion; presets are not rewritten.

`GET /api/files/asset-library?kind=nam` (or `ir`) lists only supported asset files
from Houston’s NAM/IR directory and the matching Imports directory. It omits hidden
files and symlinks, and requires local storage ownership. Built-in read-only
Guitarix IRs are not part of this user-managed library.

On the computer, open the **ARTEMIS** drive and copy unpacked `.nam` captures
into `Imports/NAM` or impulse response `.wav` files into `Imports/IR`.
After copying, proceed to Eject, eject the drive in the computer's operating
system, acknowledge ejection, and tap **Finish USB transfer**. Host connection
status is not proof of ejection; the wizard requires the user's acknowledgement
and only shows completion once the USB helper confirms a local mount. Reopening
a media tab while USB owns the drive resumes the transfer guide.

Open Houston after the transfer. It imports IRs into its library and may ask
whether unclassified NAM captures belong to amps or pedals.

**Recordings → USB transfer** explains how to export complete loop folders from
`Recordings` and import WAV, MP3, or FLAC samples into `Imports`, outside its NAM
and IR folders. `GET /api/files/audio-library` combines current `recording.json`
and legacy `session.json` loops with audio samples; it requires local volume
ownership and the same local-origin checks as the file API. Nested sample
folders are flattened for browsing, hidden paths and symlinks are omitted, and
session tracks remain protected inside their complete loop. Nested loose samples
in Recordings can be managed via USB; the on-device API retains its top-level
recording mutation restriction. Play and edit audio in Houston.

## Guided USB updates

Use the USB icon on the **Updates** tile. If a saved `.raucb` bundle is present,
the wizard keeps the most recently modified bundle, clears the older bundles,
and opens **Install**. Choose **Copy a new bundle** to replace the saved update.
The wizard includes bundles in nested folders and leaves other files in place.

In **Connect**, attach a USB data cable and enable USB. In **Copy**, place
the new `.raucb` in `ARTEMIS/Updates`. Eject the drive on the computer, acknowledge
that in **Eject**, and finish USB. After the volume mounts locally, the wizard
prefers the newly copied bundle and clears the older bundles. Confirm installation
in **Install**.
The existing RAUC status dialog reports verification/progress, errors and retry,
and the verified restart action. After restart, complete the matching firmware
update when prompted. An active update or pending required restart/firmware step
blocks new transfers, cleanup and installation; **Update status** reopens the
existing status dialog after navigation.

Houston requests a manifest check after its initial scene is ready. Houston Home,
Settings and Launchpad display the result on the Updates button. Open **Updates**
and tap **Review Space**, **Download Update** and **Install Update** to install
a newer release. After an offline boot, **Check Again** retries the check.
The check reads
`https://d36dq8nl4w1wca.cloudfront.net/manifest/manifest.json`, resolves
`bundle.url` against that CloudFront root, and consumes the schema emitted by
`build/scripts/generate_release_manifest.py`. The S3 origin hostname is not a path
prefix: that prefixed URL returns HTTP 403. Absolute URLs for the known S3 origin
are also mapped to CloudFront. Other hosts and non-HTTPS redirects are refused.

The server compares the numeric release components in the manifest and the
running image's `/usr/share/artemis/release-notes.json`. It accepts standard
bundle labels such as `artemis_os_standard_V1.10.0` and plain version numbers.
For older, unnumbered labels it uses build ID equality. The manifest must
always supply a valid `build_id`.
Compatibility must match `/etc/rauc/system.conf`.

For example, `"build_id": "2026-10-01T18:50:46Z"` is accepted. Use a unique ID per
image (1–160 letters, digits, `.`, `_`, `:`, `+` or `-`, starting with a letter or
digit). The image builder generates a UUID by default or accepts `ARTEMIS_BUILD_ID`,
then writes the same value into the image and generated release manifest. Adding
an ID only to an existing manifest does not retrofit the ID into its bundle.

Online actions use protected `/api/updates/online` (status) and POST endpoints
`/api/updates/online/boot-check`, `/check`, `/download`, and `/cancel`. The boot check reuses the current result when Houston reopens. Checks and downloads run
in background threads. Download status survives UI navigation; the `update:download`
storage lease prevents USB export, file mutation, app launch, installation or
power actions while writing. Free space is checked against the manifest size plus
a 16 MiB reserve; larger releases require a sufficiently large transfer volume.

Downloads stream into hidden `.wifi-update-*.part` files. The manifest's exact size
and SHA-256 must match before an atomic rename publishes a unique `.raucb` under
Updates. Failure/cancellation removes the fragment and releases storage; fragments
left by process or power loss are removed on the next download attempt. Downloads
restart from zero after interruption, while completed bundles remain available
through the USB wizard's saved-bundle option after a server restart. No existing
bundle is overwritten. Installation requires explicit confirmation and still uses
RAUC signature/compatibility validation, verified restart and required firmware
completion. The check never installs automatically.

### LED calibration

Open **System → Calibrate LEDs** and tap a numbered switch to change its preset colour.
The five switches follow Houston’s Jam layout. **White balance** previews white on all
switches. For a factory colour, **Calibrate hardware mix** adjusts its LED output while
keeping its on-screen colour. Sliders and +/− buttons preview adjustments live.

Under **Configurations**, choose **Standard**, **All white**, or a saved configuration.
The built-in choices change the five colours and keep the current calibration.
Enter a name to save the colours, white balance and hardware mixes together.
**Save & apply** saves the device default. Houston loads it for navigation LEDs and preset
colour choices at startup. **Cancel** restores the previously applied configuration.

Calibration is stored atomically in
`HOUSTON_DATA_DIR/state/device/led-calibration.json` (override with
`HOUSTON_LED_CALIBRATION_STATE_FILE`). Launchpad reapplies it when restoring
its LEDs, and Houston uses it instead of browser white-balance values. The five
colour corrections follow exact palette RGB values regardless of switch order;
other colours, white and off are unchanged. Existing white-balance-only files
remain supported. Missing
or invalid calibration falls back to the bundled Artemis calibration (white
balance R46/G32/B32 and the five tuned colour mixes). Reset controls restore
these defaults. The image also ships the same defaults at
`/usr/share/artemis/led-calibration-defaults.json`. UART must be
enabled and available; calibration is blocked during updates and power actions.

## Startup timing

`startup.jsonl` in the Launchpad log directory records boot ID, PID, monotonic
boot elapsed time and initialization-stage durations. `launchpad.log` includes
the shell's Python selection, asset validation and display preparation timings.
The UI-ready endpoint includes `readyAtMonotonicSeconds` for exact comparison
with systemd milestones. Initial audio work runs independently of browser
launch; its managed-JACK wait is bounded by `LAUNCHPAD_JACK_STARTUP_WAIT_SECONDS`
(default 10 seconds, maximum 30).

## Licence and acknowledgements

[Licence, credits and third-party terms](COPYING/README.md)
