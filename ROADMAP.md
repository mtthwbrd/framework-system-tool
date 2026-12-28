# Roadmap

Read this at the start of each session. Tick items as they land on main.
Stop at the end of each phase for Matt to check.

Working rules: one branch per change; ruff and all test suites
(`tests/run_all.py`) before pushing, on the desktop so the GUI suites run;
merge only with CI green on both platforms. Real output that breaks a
parser goes to `tests/real_output/`, into the mock and a failing test, then
gets fixed. No EC writes (anything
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

## Release 2.3.0: self-update, review, going public

Inserted ahead of phase 2 on 18 Dec. Three-pass review (code-review,
simplify, security-review) of the whole repo; IDs refer to that report.

- [x] Self-update from GitHub releases, modelled on Fiona's (PR #5)
- [x] Review fixes on the updater: S1 installer staged admin-only and
      re-hashed before launch, S2 no link following, B1 close from the UI
      pump, U1 to U6, https-only asset URLs (PR #5)
- [x] S3 Linux wrapper allow-list (PR #6; verify on Fedora in phase 4)
- [x] C1 remove dead code, not fancurve.py (PR #8)
- [x] C2 one source of truth: IS_WINDOWS, _no_window_kwargs, settings
      defaults, window title (PR #9)
- [x] C3 one GitHub client for updates.py and selfupdate.py, which also
      enforces the network opt-in (PR #10)
- [x] C4 shared run()/stream() preamble; move the .py mock case to
      discovery (PR #11)
- [x] C5 CI: no duplicate Windows tests, cancel superseded runs, pip cache,
      tests/run_all.py (PR #12)
- [x] C6 less EC traffic: --versions once on Firmware, ports every 60 s
      (PR #13)
- [x] C7 docs, and revise CLAUDE.md (PR #14)
- [x] Bump to 2.3.0 (PR #15)
- [x] P1 public repo from rewritten history (commit emails); Matt made it
      public and published v2.3.0 on 18 Dec. PRs #1 to #15 and V2.2.0 live in
      framework-system-tool-private

## Phase 2: Windows bring-up

- [ ] Confirm framework_tool is installed (winget `FrameworkComputer.framework_tool`)
- [ ] Capture real output into `tests/real_output/windows/`: `--help`,
      `--version`, `--versions`, `--power -vv`, `--charge-limit`, `--thermal`,
      `--thermalget`, `--privacy`, `--kblight`, `--fp-brightness`,
      `--sensors`, `--pdports`, `--inputdeck`
- [ ] Compare each against parsers.py and the mock
- [ ] Compare the real `--help` flag list with the mock's
- [ ] Report differences, then fix test-first
- [ ] Redact serial numbers in captures before committing (the repo is public)

## Phase 3: Windows install

- [ ] Install the release build and run it elevated
- [ ] Walk through each page with Matt
- [ ] Display scaling at 150%
- [ ] BIOS and driver dates read as yyyy-mm-dd

## Phase 4: Fedora

Done ahead of phases 2 and 3, on 25 to 28 Dec. PR numbers from here on are
this repo's.

- [x] Phase 2 captures under `tests/real_output/fedora/`; Result.ok treats
      `[ERROR]`-only output as a failure; destructive flags from the real
      `--help` blocked (PRs #2, #3)
- [x] Run `packaging/linux/install.sh`: rewritten with root steps first,
      `--check`, `--dry-run` and `--uninstall` (PR #6, landed by #7)
- [x] pkexec helper works without prompts; EC access shown as it is, and
      only the wrapper's own tool escalated (PR #5, landed by #7)
- [x] EC lock held until a timed-out pkexec call ends (PR #4, landed by #7)
- [x] Host pages: live GPU power and clock, CPU model, one row per volume,
      desktop scale from Xft.dpi, fingerprint LED percentage refusal (PR #8)

## Release 2.4.0: Fedora on real hardware

- [x] Ticked phase 4 (PR #9); Linux icons in menu, window and taskbar
      (PR #10); history start-up race (PR #11)
- [ ] Bump to 2.4.0 (this PR), then Matt publishes `v2.4.0`. Windows is
      still unverified on real hardware: phases 2 and 3 come next

## Phase 5: Fan curve trial (Matt watching)

- [ ] Start with the Thermal page open; RPM follows temperature
- [ ] Stop; fans return to automatic
- [ ] Close the app mid-curve; fans return to automatic

## Phase 6

- [ ] Code signing options, Azure Trusted Signing first
- [ ] Work through Parked, below

## Parked

- `build_windows.ps1` defaults to `py -3.12`; this laptop only has 3.13 and
  `python` on PATH resolves to Inkscape's bundled interpreter. Matters only
  for local Windows builds; CI is unaffected.
- The polluted Windows config from the test run is kept at
  `%APPDATA%\FrameworkSystemTool.test-pollution-2026-12-17`. Delete once
  phase 3 is done.
- From the review, to do after the phase 3 walk-through: shared settings-row
  and SliderRow widgets, Controls rows from a table, `Page.write()`, one
  platform module, one SQLite read connection per History reload, Table
  updates in place, shared `--power`/`--thermal` results between pages,
  history and the fan curve.
- S4: the elevated Windows app runs framework_tool.exe from user-writable
  places (PATH, WinGet links, configured path). Remember the hash of the
  accepted copy and warn when it changes.
- U7: verify the installer's Authenticode signature once it is signed.
