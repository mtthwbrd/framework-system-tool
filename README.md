# Framework System Tool

A desktop front end for Framework Computer's `framework_tool` CLI, with host
telemetry alongside it. Built for a Framework Laptop 13 (AMD Ryzen 7040), but
nothing is hardcoded to that board: every panel is gated on what the installed
`framework_tool` advertises in its own help output.

Windows and Linux. Python 3.10 or later.

## What it does

| Page | Source |
|------|--------|
| Overview | Model, BIOS and EC versions, load, battery health and wear trend, hottest sensor, fan speed |
| History | Recorded charts of battery health, charge, temperatures, fans and load |
| Profiles | Named setting bundles applied in one press |
| System | OS detail, board identity from SMBIOS, tool status |
| CPU and memory | Per-core load, clocks, RAM and swap |
| Storage | Mounted volumes, disk activity |
| Network | Interfaces, addresses, link speed, traffic |
| Graphics | Adapters, with live load and temperature on Linux |
| Battery and power | Pack detail, wear calculation, charge limit, charge rate and current limits |
| Thermal and fans | EC sensors, fan duty and RPM control, software fan curve, EC thresholds |
| Firmware | `--versions` in full, plus ESRT where available |
| Ports and modules | PD ports, PD controllers, expansion cards, input deck, intrusion |
| Controls | Keyboard backlight, power button LED, tablet mode, touchscreen, input deck power, privacy switches |
| EC console | Recent buffer and live follow |
| Report | Diagnostics bundle and framework_tool version check |
| Advanced | Arbitrary command runner, detected capabilities, activity log |
| Settings | Tool path, EC driver, refresh intervals, theme |

Battery health is calculated as last full charge capacity over design
capacity, both read from `--power -vv`.

## Recording

The app samples battery, temperature and fan figures into a SQLite database
every couple of minutes, whichever page is open. This is the one thing a
resident GUI can do that the CLI cannot.

It matters most for battery wear. A single health reading moves around with
temperature and with how recently the pack was calibrated, so it tells you
very little. The slope over weeks tells you whether the pack is actually
degrading. The History page shows that curve and projects forward once there
is a week of data behind it.

At the default two-minute interval this is roughly 15 MB a year. Retention
defaults to 180 days, and both are configurable. Recording can be switched off
entirely in Settings. Nothing leaves the machine.

## Fan curve

The Thermal page can drive fan duty from temperature. This is the only feature
that can leave the machine in a worse state than it found it: a manual duty
persists in the EC until something clears it, so if the app stops running with
the fans pinned at 20%, they stay there until a power cycle.

How it stays safe:

1. **Ownership is tracked.** From the moment the curve sends a duty until
   `--autofanctrl` is confirmed, the app knows it owns the fans. Every exit
   path checks that, not whether the curve is "running".
2. **Stale readings are ignored.** Each reading carries the run it belongs to.
   One that arrives after Stop is discarded, so it cannot send a last duty
   after the restore.
3. **Two watchdogs.** One trips if no temperature reading has *completed* for
   three intervals (a read stuck behind other work, a hung process, repeated
   failures). The other trips if the one-second fan timer itself stalls.
4. **Writes are believed only when accepted.** A refused duty is resent, and
   two refusals restore automatic control.
5. **The hottest sensor always counts.** Driving from a cool sensor cannot hold
   the fans low while anything reaches the top of the curve.
6. **One owner.** Manual duty, Return to automatic, and profile fan steps all
   go through the controller, which stops the curve first.
7. **Exit.** On close (including Windows logoff and shutdown, and SIGTERM on
   Linux) the command queue is stopped first, then `--autofanctrl` runs
   directly with the same path, driver and privilege helper as every other
   call. A restore that fails is retried and reported loudly.
8. **Exclusive with console follow**, which polls the EC outside the command
   lock.

Fan commands also run in a priority lane, so they never wait behind a slow
query such as `--versions`. `tests/test_fancurve.py` models the EC, the queue
and late-arriving results, and covers each of the above.

None of that survives a hard power loss. The EC's own over-temperature
protection does, and nothing here can disable it: it will still throttle and
still halt the machine regardless of the requested duty. That is the backstop
this cannot replace and does not try to.

## Requirements

**framework_tool.** Install it separately:

```
# Windows
winget install framework_tool

# Fedora, via the Terra repository
sudo dnf install framework-system

# Any distribution
cargo install --locked framework_tool
```

The app runs without it, but every EC panel will be empty. If it is installed
somewhere unusual, point at it from Settings.

**Elevation.** Reading the embedded controller needs Administrator on Windows
and root on Linux. Unelevated, the app runs and shows host telemetry, flags the
problem in the header, and offers to restart itself elevated on Windows.

On Linux, running the whole GUI as root is the wrong answer: it puts Tk, a
SQLite database and a network call in a privileged process and leaves
root-owned files in your config directory. Instead only the `framework_tool`
call is privileged, through pkexec and a fixed wrapper. See "Installing on
Linux" below.

On a Framework 13 AMD the Windows EC driver arrived with BIOS 3.16 and driver
bundle 2.05. Below that, `framework_tool` cannot reach the EC on Windows at
all regardless of elevation.

**Python packages.** `psutil` only. Tkinter ships with CPython on Windows; on
Fedora install `python3-tkinter`.

## Installing on Linux

From a terminal, in a checkout of this repository:

```
sudo dnf install python3-tkinter pipx     # Fedora; Debian/Ubuntu: python3-tk pipx
cargo install --locked framework_tool     # or: sudo dnf install framework-system (Terra)
packaging/linux/install.sh
```

The script checks everything it needs first, then asks for your password once
and does the root steps together:

- a polkit policy and the wrapper `/usr/libexec/framework-system-tool-ec`
- for a cargo build, a copy of `framework_tool` in `/usr/local/bin`. The
  wrapper will not run a binary from a user-writable folder as root, and it
  offers to refresh that copy whenever `~/.cargo/bin` has a different build.

It then installs the app with pipx, adds the menu entry and checks the result.
EC access then goes through pkexec automatically.

The policy lets your active desktop session run the wrapper without a
password, because an expiring prompt and a fan control loop do not mix. The
wrapper only passes the flags this app uses. The comment in the `.policy`
file explains how to require a password instead.

| Command | What it does |
|---|---|
| `install.sh` | Install, or update after `git pull` |
| `install.sh --check` | Check an existing install, including a read-only pkexec test |
| `install.sh --dry-run` | Show what would change, change nothing |
| `install.sh --uninstall` | Remove (settings and history are kept) |

**After a Fedora release upgrade, run `install.sh` again.** The pipx
environment is tied to the Python version it was made with, and the app will
not start once that Python is gone.

## Running from source

```
pip install psutil
python -m framework_system_tool
```

Or install it properly:

```
pip install -e .
framework-system-tool
```

Flags: `--verbose` to log every command and its timing, `--reset-config` to
start from defaults, `--self-test` to check a build (see below).

## Building

The version lives in `framework_system_tool/__init__.py` and nowhere else.
pyproject, the PyInstaller spec, the Windows version resource and the
installer all read it from there.

### Windows installer

Build on Windows. PyInstaller does not cross-compile. From the repo root in an
ordinary PowerShell:

```
powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1
```

It makes a private `.venv-build`, runs the parser, safety and fan curve tests,
builds with PyInstaller, runs the built exe's `--self-test`, then compiles the
installer with Inno Setup (offering to install Inno Setup 6 with WinGet if it
is missing). Output: `packaging\output\FrameworkSystemTool-Setup-<version>.exe`
and its SHA-256. Needs Python 3.12 or 3.13 from python.org with tcl/tk.

The installer offers to install `framework_tool` with WinGet
(`FrameworkComputer.framework_tool`) and tells you if that fails. To bundle the
tool instead, drop `framework_tool.exe` in `packaging/vendor/` first.

### Linux

```
pip install -e ".[build]"
pyinstaller packaging/framework_system_tool.spec --clean --noconfirm
dist/FrameworkSystemTool/FrameworkSystemTool --self-test
```

For an installed copy, `packaging/linux/install.sh` is the normal route.

### GitHub Actions

`.github/workflows/build.yml` builds and tests both platforms on every push.
It attaches the Windows installer and Linux build to a release when you push
a `v*` or `V*` tag, when you publish a release on GitHub, or when you run it by
hand with `release_tag` set:

```
gh workflow run build.yml -f release_tag=v2.3.0
```

The manual run is the way to add assets to a release whose tagged commit
predates the release trigger, because a release event runs the workflow file
from the tagged commit. The tag must match `__version__`, with or without the
leading v.

### Self-test

`--self-test` opens every page, refreshes it, closes, and exits non-zero on any
logged error. It only reads: it never writes to the hardware, saves settings
or records history. Run it on any fresh build before trusting it.

### Signing

The executable is unsigned, so SmartScreen will warn on first run, and the UAC
prompt will show an unknown publisher. Options, cheapest first: leave it
unsigned and accept the warning for personal use; use a self-signed
certificate installed into the local trust store, which removes the warning on
your own machines only; or use Azure Trusted Signing, which is inexpensive and
produces a genuinely trusted signature.

## Architecture

```
framework_system_tool/
  compat.py      Platform checks shared by the modules that start processes
  config.py      Settings persistence, application paths, logging
  fwtool.py      Tool discovery, capability probe, threaded command queue
  parsers.py     Defensive parsers for framework_tool output
  sysinfo.py     psutil wrappers, GPU detection, SMBIOS identity
  history.py     SQLite time-series store with a background writer
  fancurve.py    Fan curve controller and its failsafes
  profiles.py    Named setting bundles
  diagnostics.py Diagnostics bundle collection and serial redaction
  github.py      The only network code; refuses unless network use is allowed
  updates.py     framework_tool release check
  selfupdate.py  This application's own updates
  hidpi.py       DPI awareness and scaling
  theme.py       Palettes and ttk styling
  widgets.py     Cards, grids, tables, outline views, gauges, line chart
  app.py         Window, sidebar navigation, timers, shared services
  pages/         One module per group of screens
```

Decisions worth knowing about:

**Nothing assumes a stable CLI.** Framework state explicitly that
`framework_tool`'s command line offers no stable interface and is intended for
manual use. Output is parsed into a generic indentation tree, panels look up
keys by fuzzy match, and every panel keeps the raw output visible. A format
change makes a field go blank rather than breaking the app.

**Capabilities are probed, not assumed.** At startup the app reads
`framework_tool --help` and extracts the supported flags. Panels whose flags
are missing say so instead of failing when a button is pressed. This is what
makes the same build work across Laptop 12, 13, 16 and the Desktop.

**Tk is only ever touched from the main thread.** Commands run on a single
worker thread and results come back through a queue drained by the main loop.
Jobs are keyed, so a fast refresh timer cannot stack EC calls behind a slow
one. Background threads post callables to a UI queue rather than calling
`after()`, which is not thread-safe.

**Charts are drawn on a Canvas, not with matplotlib.** Pulling matplotlib in
for a handful of line plots would roughly quadruple the packaged size. The
chart widget does what is needed: multiple series, nice axis ticks, time or
numeric x, and a crosshair readout.

**DPI is handled explicitly.** Tk 8.6 does nothing about this on Windows, so
on a 2256x1504 panel the app is either blurry or unusably small. Awareness is
declared before any window exists, the scale factor is measured, and a
`Configure` watcher re-applies it when the window moves to a display with
different scaling.

## Deliberately excluded

Flashing (`--flash-ec`, `--flash-ro-ec`, `--flash-rw-ec`,
`--flash-gpu-descriptor`), EC flash dumps, PD controller resets, expansion card
firmware updates, EC RO/RW jumps and key remapping are blocked outright,
including from the Advanced command runner. A mistimed flash leaves the machine
unbootable, and that does not belong behind a button in a GUI. Use the CLI
directly, deliberately, if you need them.

`--thermalset` is readable but not writable from the app. There is no command
to restore default thresholds; they live in EC firmware and are only reapplied
when the EC itself restarts.

## Network use

The app only contacts GitHub, to check for new releases of framework_tool
and of the app itself, and to download an update you have asked for. Nothing
touches the network until you allow it on the Report page or in Settings, and
the choice is remembered. All of it goes through one module, `github.py`,
which refuses every request while network use is off. Recorded history and diagnostics
stay on the machine unless you export them yourself.

## Updating

Press **Check for updates** on the Report page, or tick **Check GitHub for a
new version of this application at start-up** in Settings for a check once a
day. A new version shows as a banner. Nothing is downloaded until you click.

- **Windows (installed):** **Install** downloads the installer from this
  repository's release into the install folder, where only administrators can
  write, and checks it against the release's `SHA256SUMS` file, deleting it
  if the hash or size is wrong. It is checked again just before it runs. The app then closes the normal way, so the
  fan curve hands back automatic control and settings and history are saved.
  The installer then runs silently and starts the app again.
- **Linux:** the app says what is new. Update with `git pull` in your
  checkout, then `packaging/linux/install.sh`.
- **From source:** `git pull`.

BIOS versions are not checked automatically. Framework publish those on
knowledge base pages with no machine-readable index, so the app shows what you
have and links to the page listing what is current, rather than guessing.

## Known limitations

- `--info` only works under UEFI, so board identity comes from SMBIOS via the
  OS instead. On Windows that means a PowerShell CIM query at startup, which
  adds about a second.
- Windows exposes no GPU load or temperature without a vendor library. Linux
  reads both from amdgpu sysfs.
- `AdapterRAM` from CIM is a 32-bit field, so it wraps above 4 GB and is
  meaningless on integrated graphics. It is labelled "reported" for that reason.
- The EC console is a ring buffer. "Read recent" returns whatever it still
  holds, which may be very little.
- Tk cannot re-lay-out cleanly for a DPI change mid-session. Moving between
  displays with different scaling re-applies fonts and spacing, but a restart
  gives a better result.
- Battery wear projection is a straight line through the recorded window.
  Real degradation is not linear, so treat it as a direction of travel rather
  than a forecast.

## Testing

```
python tests/run_all.py               # all seven suites
python tests/run_all.py --no-display  # only the four that need no display
```

The suites, which can also be run one at a time:

```
tests/test_parsers.py        parsers, against the published sample output
tests/test_fancurve.py       fan curve races and failsafes
tests/test_safety.py         destructive-flag blocking and the Linux wrapper
tests/test_update.py         self-update: versions, checksums, network opt-in
tests/test_smoke.py          builds every page, cycles all themes (display)
tests/test_integration.py    full GUI against the mock framework_tool (display)
tests/test_features.py       history, profiles, fan curve, updates (display)
```

On a headless Linux machine use `xvfb-run -a python tests/run_all.py`.

`tests/mock_framework_tool.py` emits the sample output published in Framework's
own `EXAMPLES.md`, so the parsers are tested against real formats rather than
invented ones. Linting is `ruff check .`.

## Licence

MIT.
