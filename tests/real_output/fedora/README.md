# Real output: Fedora

Captured on 25 December 2026 from a Framework Laptop 13 (AMD Ryzen 7040),
BIOS 03.20, Fedora 44, framework_tool 0.6.7 built with cargo. Every query ran
through the pkexec wrapper, as the app runs it, and exited 0, including the
ones that print `[ERROR]`.

File names are the arguments without dashes or `--driver`, which is what
`FWTOOL_MOCK_REAL` in `tests/mock_framework_tool.py` looks up:
`--power -vv` is `power_vv.txt`.

- Read-only queries only. `--autofanctrl`, `--test` and anything taking a value
  were not run.
- `--stylus-battery` is absent: on this board it hangs until the wrapper's
  30 s limit (exit 124) and prints nothing.
- `--pdports` and `--expansion-bay` print `[ERROR] ... InvalidCommand`. The
  Laptop 13 has no expansion bay, and this EC does not offer the pdports
  host command.
- `fp-brightness_55.txt` is the one write: on 26 December this EC answered
  `--fp-brightness 55` with `InvalidVersion`. It only takes `--fp-led-level`.
- The battery serial number in `power_vv.txt` is replaced with `REDACTED`.
  The ESRT GUIDs are firmware class IDs, the same on every unit.
