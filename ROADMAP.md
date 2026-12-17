# Roadmap

Read this at the start of each session. Tick items as they land on main.
Stop at the end of each phase for Matt to check.

Working rules: one branch per change; ruff and all six test suites before
pushing (GUI suites on the desktop); merge only with CI green on both
platforms. Real output that breaks a parser goes to `tests/real_output/`,
into the mock and a failing test, then gets fixed. No EC writes (anything
with a value) without asking. No change to `fancurve.py` without a failing
test first, and the fan curve never runs unattended.

## Phase 1: Releases

- [x] Workflow also runs on `release: published`, on `V*` as well as `v*`
      tags, and by hand with `release_tag`; uploads to the triggering
      release (PR #1)
- [x] Re-publish 2.2.0 so it gets its installer and Linux build (manual run
      with `release_tag=V2.2.0`, 17 Dec)
- [x] Windows test harness: GUI suites ran against the real `%APPDATA%`
      config and could not launch the `.py` mock; CI's Windows job now runs
      all six (PR #2). Found while doing the above.

## Phase 2: Windows bring-up

- [ ] Confirm framework_tool is installed (winget `FrameworkComputer.framework_tool`)
- [ ] Capture real output into `tests/real_output/windows/`: `--help`,
      `--version`, `--versions`, `--power -vv`, `--charge-limit`, `--thermal`,
      `--thermalget`, `--privacy`, `--kblight`, `--fp-brightness`,
      `--sensors`, `--pdports`, `--inputdeck`
- [ ] Compare each against parsers.py and the mock
- [ ] Compare the real `--help` flag list with the mock's
- [ ] Report differences, then fix test-first

## Phase 3: Windows install

- [ ] Install the release build and run it elevated
- [ ] Walk through each page with Matt
- [ ] Display scaling at 150%
- [ ] BIOS and driver dates read as yyyy-mm-dd

## Phase 4: Fedora

- [ ] Phase 2 captures under `tests/real_output/fedora/`
- [ ] Run `packaging/linux/install.sh`
- [ ] pkexec helper works without prompts

## Phase 5: Fan curve trial (Matt watching)

- [ ] Start with the Thermal page open; RPM follows temperature
- [ ] Stop; fans return to automatic
- [ ] Close the app mid-curve; fans return to automatic

## Phase 6

- [ ] Code signing options, Azure Trusted Signing first
- [ ] Work through Parked, below

## Parked

- `--stylus-battery` hung until the 25 s timeout on the 16 Dec real run
  (old log, 125% scaling). Look at it in phase 2: probably should not be
  polled, or needs a short timeout, on a machine with no stylus.
- `test_smoke.py` uses whichever framework_tool it discovers, so on a real
  machine it runs real read-only queries. Decide whether to pin it to a
  missing path or the mock.
- `build_windows.ps1` defaults to `py -3.12`; this laptop only has 3.13 and
  `python` on PATH resolves to Inkscape's bundled interpreter. Matters only
  for local Windows builds; CI is unaffected.
- The polluted Windows config from the test run is kept at
  `%APPDATA%\FrameworkSystemTool.test-pollution-2026-12-17`. Delete once
  phase 3 is done.
