# Framework System Tool

Desktop GUI (Python, Tkinter) wrapping Framework Computer's `framework_tool` CLI,
plus host telemetry, history recording, profiles, a fan curve, diagnostics and
self-update. The version is defined only in `framework_system_tool/__init__.py`.

Target machine: Framework Laptop 13 (AMD Ryzen 7040), dual boot Windows 11 and
Fedora. Both platforms matter equally. Assume either unless told which, and ask
if the answer depends on it.

## Start here

Read `ROADMAP.md` at the start of every session. It is the progress record
between sessions: tick items as they land on main, and stop at the end of each
phase for the owner to check before starting the next.

## Status

CI builds and tests both platforms, including the Windows installer, and
attaches them to releases. Fedora has run on real hardware (25 Dec 2026);
Windows has not. `tests/mock_framework_tool.py` emits the sample output from
Framework's EXAMPLES.md, or with `FWTOOL_MOCK_REAL` set, output captured on
real hardware from `tests/real_output/<os>/`. `test_real_output.py` drives the
GUI against the Fedora captures. Treat "Unverified" below as the likely source
of bugs.

framework_tool reports many EC refusals as `[ERROR] ...` and still exits 0.
`Result.ok` treats output that is only an error as a failure.

## Commands

```
pip install -e .                       # editable install (needs a Python with Tk)
python -m framework_system_tool        # run elevated, or the EC pages stay empty
python -m framework_system_tool --verbose --reset-config

ruff check .                           # must stay clean (ruff format is not enforced)
python tests/run_all.py                # every suite; the GUI ones need a display
python tests/run_all.py --no-display   # headless suites only
xvfb-run -a python tests/run_all.py    # Linux without a display
python tests/test_safety.py            # one suite on its own

packaging\build_windows.ps1            # Windows: tests, PyInstaller, self-test, installer
pyinstaller packaging/framework_system_tool.spec --clean --noconfirm   # Linux build
dist/FrameworkSystemTool/FrameworkSystemTool --self-test
packaging/linux/install.sh             # Linux install incl. polkit policy and wrapper
packaging/linux/install.sh --check     # verify an install (read-only); --dry-run changes nothing
```

Tests are plain scripts with a `__main__` runner, not pytest. Keep it that way.
`run_all.py` picks up any new `tests/test_*.py`; a suite that opens a Tk
window must be added to its `GUI` set. On Fedora, install `python3-tkinter`.

Every test sets both `APPDATA` and `XDG_CONFIG_HOME` to a temp folder before
importing the package. A new test must do the same, or it writes to the real
user config.

## Workflow

- One branch per change, one PR each. Before pushing: `ruff check .` and
  `python tests/run_all.py` on a desktop, so the GUI suites run too.
- Merge only with CI green on both platforms. The owner merges and publishes
  releases.
- Release tags are lowercase `vX.Y.Z` and must match `__version__`; CI refuses
  a mismatch.
- If real output breaks a parser: save it under `tests/real_output/<os>/`,
  add it to the mock and a failing test in `test_parsers.py`, then fix.
- Say what is about to happen before anything hard to undo.

## Layout

```
framework_system_tool/
  __init__.py     __version__ and __app_name__ (use these, never the literals)
  compat.py       IS_WINDOWS, no_window_kwargs()
  config.py       settings JSON (DEFAULTS is the only place defaults live), paths, log
  fwtool.py       tool discovery, --help probe, _prepare() safety path, command queue
  parsers.py      defensive parsers: indentation tree plus fuzzy key lookup
  sysinfo.py      psutil, GPU (CIM on Windows, amdgpu sysfs on Linux), SMBIOS
  history.py      SQLite long/narrow time series, background writer thread
  fancurve.py     fan curve controller and its four failsafes
  profiles.py     named setting bundles
  diagnostics.py  read-only query bundle with serial redaction
  github.py       the only network code; refuses unless allow_network is on
  updates.py      framework_tool's latest release (via github.py)
  selfupdate.py   this app's own updates: check, verified download, install
  hidpi.py        DPI awareness and px() scaling
  theme.py        three palettes, ttk styling
  widgets.py      Card, KeyValueGrid, Table, OutlineView, Gauge, LineChart
  app.py          window, sidebar, timers, UI queue, run_background, teardown
  pages/          one module per screen group, all subclass pages/base.Page
packaging/        PyInstaller spec, Inno Setup script, Linux polkit policy and wrapper
packaging/launch.py  PyInstaller entry point (never point the spec at __main__.py)
.github/workflows/build.yml  CI; attaches assets and SHA256SUMS to releases
tests/            eleven suites, run_all.py, mock_framework_tool.py, real_output/
```

## Rules that must not be broken

**No EC writes without asking.** Never run a framework_tool command that
writes to the EC (charge limit, fan duty, backlight, anything with a value)
on real hardware without the owner's say-so. Read-only queries are fine.

**Tk is only touched from the main thread.** Workers call
`app.post_to_ui(callable)`; slow non-tool work goes through
`app.run_background(func, on_done)`. Never call `after()` or a widget method
from a worker. Every framework_tool call goes through
`app.submit(key, args, callback)`: one worker, callback on the Tk thread, keys
deduplicate in-flight jobs. How often a page's `refresh_slow` runs is set by
`Page.slow_every` (Firmware reads once, Ports once a minute, F5 forces).

**Never parse framework_tool output with a fixed schema.** The CLI has no
stable interface. Use `parse_outline`, `flatten` and `find` from parsers.py,
and keep raw output visible so a format change blanks a field instead of
crashing.

**Gate features on probed capabilities.** `app.tool.supports("flag")` reads
from `--help`. Never assume a flag exists.

**Destructive flags stay blocked.** `FORBIDDEN_FLAGS` in fwtool.py (flashing,
EC dumps, PD resets, EC reboot, key remap, thermalset) is checked by
`forbidden_flag()` in `FrameworkTool._prepare()`, which both `run()` and
`stream()` go through, and on the Advanced page. Compare the flag *name*
(`--flash-ec=fw.bin` must be caught). The Linux root wrapper
(`packaging/linux/framework-system-tool-ec`) has its own allow-list between
`allowed-flags-begin`/`-end`: a new flag the app sends must be added there,
and `test_safety.py` fails until it is. Never remove or bypass either list,
including for testing.

**The fan curve fails safe.** A manual duty persists in the EC until cleared,
so a bug can leave the fans pinned until a power cycle.
- Never change `fancurve.py` without a failing test first.
- Never leave the fan curve running unattended; real-fan trials happen with
  the owner watching.
- Read fancurve.py's docstring before touching it. Every fan command goes
  through the controller (`manual()`, `user_restore_auto()`), never straight to
  submit. Callbacks check the generation. Exit restores via `shutdown()` after
  the queue stops, never through the queue.
- `test_fancurve.py` delivers results late on purpose: instant callbacks hid
  every race the old version had.

**Writes ask first** through `app.confirm_write()`, unless turned off in
Settings.

**Network is opt-in and lives in github.py.** `github.allowed()` is checked
before every request and follows the `allow_network` setting. The daily
start-up check is a separate opt-in (`check_app_updates`, off by default).
Don't add any other network use without asking.

**Self-update stays verified.** The installer is only taken from this repo's
release downloads over https, must be listed in the release's `SHA256SUMS`
with a matching hash and size, is staged in the admin-only install folder
(the app runs elevated), and is re-hashed just before it runs. Installing
closes through `_on_close` first so the fan curve restores automatic control.
Linux and source installs are told to `git pull` instead.

## Unverified on real hardware

Check these first. Each is based on documentation, not observation.

- Real `framework_tool --help`: capture it and compare the flag set with the mock's.
- Output wording on Windows of `--charge-limit`, `--privacy`, `--kblight`,
  `--fp-brightness` and `--sensors` (checked on Fedora).
- Whether `--driver` should be blank, `windows`, `cros-ec` or `portio` on each OS.
- The PowerShell CIM queries in sysinfo.py; BIOS and driver dates should show
  as yyyy-mm-dd.
- The installer on a real machine: `uac_admin=True` elevation, the WinGet step,
  and the silent self-update relaunch.
- DPI at 150% and 200%: sidebar text and table rows should not clip.
- The fan curve against real fans.

**Tests never reach the real EC.** On the owner's laptop the wrapper is
installed and polkit lets it run without a password, so an escalated test
call writes to the real hardware. GUI suites set `privilege_helper` to
`none` and point at the mock; keep it that way in any new suite. When in
doubt, run the suites with a stub `pkexec` first on PATH.

Diagnostics and captures contain serial numbers. Redact them before anything
is committed.

## Conventions

- Full working files, not fragments, unless a single function is asked for.
- Comment the non-obvious, skip the obvious.
- If a library does the job properly, say so before writing something custom.
- Explain software design decisions briefly; don't explain hardware basics.
- Prose, docs and UI text: plain British English, no em dashes, no filler.
- Commit with `git commit -F <file>` on Windows: PowerShell mangles multi-line
  `-m` messages.

## Deliberately not done

- No move off Tkinter. It packages cleanly with nothing beyond psutil.
- No matplotlib. Charts are drawn on a Canvas in widgets.py to keep the build small.
- No privileged helper service. pkexec on Linux and UAC on Windows are enough
  for a single-user tool.
- No automatic BIOS version check. Framework publish no machine-readable index.
- No self-install on Linux: install.sh uses pipx from a checkout, so there is
  no single file to swap.
