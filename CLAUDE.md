# Framework System Tool

Desktop GUI (Python, Tkinter) wrapping Framework Computer's `framework_tool` CLI,
plus host telemetry, history recording, profiles, a fan curve and diagnostics.
Version 2.2.0 (defined only in `framework_system_tool/__init__.py`). Owner: Matt Bird.

Target machine: Framework Laptop 13 (AMD Ryzen 7040), dual boot Windows 11 and
Fedora. Both platforms matter equally. Assume either unless told which, and ask
if the answer depends on it.

## Status

Built and tested in a Linux sandbox against a mock `framework_tool` that emits
the sample output from Framework's EXAMPLES.md. The Linux PyInstaller build has
been produced and passes `--self-test`. **The Windows build has not yet been
produced, and nothing has run on real hardware.** Treat everything under
"Unverified" as a likely source of bugs.

2.2.0 came out of an independent review. Its fixes include: the frozen exe
crashing on every launch (relative imports; fixed by packaging/launch.py), the
destructive-flag block being bypassable with `--flag=value`, and several fan
curve races that could leave fans pinned after Stop or close. Don't reintroduce
those: the tests for each are in test_fancurve.py, test_safety.py and the last
section of test_features.py.

## Commands

```
pip install -e .                       # editable install
python -m framework_system_tool        # run (elevate first, or EC pages stay empty)
python -m framework_system_tool --verbose --reset-config

ruff check .                           # lint, must stay clean

python tests/test_parsers.py           # no display needed
python tests/test_fancurve.py          # no display needed
python tests/test_safety.py            # no display needed
python tests/test_smoke.py             # needs a display
python tests/test_integration.py       # needs a display, uses tests/mock_framework_tool.py
python tests/test_features.py          # needs a display

packaging\build_windows.ps1           # Windows: tests, PyInstaller, self-test, installer
pip install -e ".[build]"              # Linux build:
pyinstaller packaging/framework_system_tool.spec --clean --noconfirm
dist/FrameworkSystemTool/FrameworkSystemTool --self-test
packaging/linux/install.sh             # Linux install incl. polkit policy
```

Tests are plain scripts with a `__main__` runner, not pytest. Keep it that way
unless asked. On Fedora, `python3-tkinter` must be installed for the GUI tests.

## Layout

```
framework_system_tool/
  config.py       settings JSON, app paths, rotating log
  fwtool.py       tool discovery, --help capability probe, single-worker command queue
  parsers.py      defensive parsers: indentation tree plus fuzzy key lookup
  sysinfo.py      psutil, GPU (CIM on Windows, amdgpu sysfs on Linux), SMBIOS
  history.py      SQLite long/narrow time series, background writer thread
  fancurve.py     fan curve controller and its four failsafes
  profiles.py     named setting bundles
  diagnostics.py  read-only query bundle with serial redaction
  updates.py      GitHub release check (the only network call)
  hidpi.py        DPI awareness and px() scaling
  theme.py        three palettes, ttk styling
  widgets.py      Card, KeyValueGrid, Table, OutlineView, Gauge, LineChart
  app.py          window, sidebar, timers, UI queue, teardown
  pages/          one module per screen group, all subclass pages/base.Page
packaging/        PyInstaller spec, Inno Setup script, Linux polkit policy and wrapper
packaging/launch.py  PyInstaller entry point (never point the spec at __main__.py)
.github/workflows/build.yml  CI for both platforms; attaches release assets on
                  v*/V* tags, release published, or manual run with release_tag
tests/            six test scripts plus the mock framework_tool
```

## Rules that must not be broken

**Tk is only touched from the main thread.** Background threads call
`app.post_to_ui(callable)`. Never call `after()` or any widget method from a
worker thread. Every framework_tool call goes through
`app.submit(key, args, callback)`, which runs on the single worker and delivers
the callback on the Tk thread. Keys deduplicate in-flight jobs.

**Never parse framework_tool output with a fixed schema.** Framework state the
CLI has no stable interface. Use `parse_outline`, `flatten` and `find` from
parsers.py, and keep raw output visible somewhere in the UI so a format change
degrades to a blank field rather than a crash.

**Gate features on probed capabilities.** `app.tool.supports("flag")` reads
from `--help`. Never assume a flag exists.

**Destructive flags stay blocked.** `FORBIDDEN_FLAGS` in fwtool.py (flashing,
EC dumps, PD resets, EC reboot, key remap, thermalset) is enforced through
`forbidden_flag()` in the runner, `stream()` and the Advanced page, and again in
the Linux privileged wrapper. Always compare the flag *name*
(`--flash-ec=fw.bin` must be caught). Do not remove or bypass it, including for
testing.

**The fan curve fails safe.** A manual duty persists in the EC until cleared,
so a bug can leave the fans pinned until a power cycle. Read fancurve.py's
docstring before touching it. Every fan command goes through the controller
(`manual()`, `user_restore_auto()`), never straight to submit. Callbacks must
check the generation. Exit restores via `shutdown()` after the queue is
stopped, never through the queue. Keep `tests/test_fancurve.py` passing; its
harness delivers results late on purpose, because instant callbacks hid every
race the old version had. Write a failing test for any new failure path first.

**Writes ask first** through `app.confirm_write()`, unless the user has turned
that off in Settings.

**Network is opt-in.** The update check is the only outbound request and asks
before its first use. Don't add others without asking.

## Unverified on real hardware

Check these first. Each is based on documentation, not observation.

- Exact output wording of `--charge-limit`, `--privacy`, `--kblight`,
  `--fp-brightness` and `--sensors`. The parsers are tolerant but untested
  against the real tool.
- Whether `--driver` should be blank, `windows`, `cros-ec` or `portio` on each OS.
- The PowerShell CIM queries in sysinfo.py (now cached and run off the Tk
  thread; check BIOS and driver dates show as yyyy-mm-dd).
- The Windows PyInstaller build and Inno Setup installer have never been run.
  Run packaging\build_windows.ps1 and fix whatever it reports first.
- `uac_admin=True` elevation at launch, and the WinGet step in the installer.
- System-aware DPI mode at 150% and 200%: sidebar text and table rows should
  not clip.
- The Linux polkit policy (allow_active=yes, see its comment) and pkexec
  wrapper. Check the execute bit on `packaging/linux/install.sh` and
  `packaging/linux/framework-system-tool-ec` after copying the repo.
- The real `framework_tool --help` output has not been captured. Save it to
  tests/real_output/ and compare the flag set against the mock's.
- The fan curve against real fans. Watch RPM respond before trusting it
  unattended.

When something fails on real hardware, capture the real output and add it to
`tests/mock_framework_tool.py` and `tests/test_parsers.py` before fixing the
parser, so the fix is pinned by a test.

## How Matt wants work delivered

- Full working files, not fragments, unless a single function is asked for.
- Comment the non-obvious, skip the obvious.
- If a library does the job properly, say so before writing something custom.
- Strong on hardware, CAD and PCB work; weaker on software depth. Explain
  software design decisions briefly; don't explain hardware basics.
- If the approach or tool is wrong, say so directly.
- Practical over theoretical. Favour what can actually be built with what's here.
- Prose and docs: plain British English, no em dashes, no filler.

## Deliberately not done

- No move off Tkinter. It packages cleanly with nothing beyond psutil.
- No matplotlib. Charts are drawn on a Canvas in widgets.py to keep the build small.
- No privileged helper service. pkexec on Linux and UAC on Windows are enough
  for a single-user tool.
- No automatic BIOS version check. Framework publish no machine-readable index.
