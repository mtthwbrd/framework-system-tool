"""Run every test suite, each in its own interpreter, and report which failed.

    python tests/run_all.py               all suites (the GUI ones need a display;
                                          on Linux without one: xvfb-run -a ...)
    python tests/run_all.py --no-display  only the suites that need no display

New tests/test_*.py files are picked up automatically. A suite that opens a
Tk window must be listed in GUI below.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

TESTS = Path(__file__).resolve().parent
ROOT = TESTS.parent
GUI = {"smoke", "integration", "features", "real_output", "host"}


def suites(display: bool) -> list[str]:
    names = sorted(p.stem.removeprefix("test_") for p in TESTS.glob("test_*.py"))
    # Headless suites first: they are quick and fail for simpler reasons.
    return [n for n in names if n not in GUI] + ([n for n in names if n in GUI] if display else [])


def main(argv: list[str]) -> int:
    display = "--no-display" not in argv
    env = dict(os.environ, PYTHONPATH=str(ROOT))
    failed = []
    for name in suites(display):
        print(f"\n=== test_{name} ===", flush=True)
        if subprocess.call([sys.executable, str(TESTS / f"test_{name}.py")], cwd=ROOT, env=env):
            failed.append(name)
    print("\nALL SUITES PASSED" if not failed else f"\nFAILED: {', '.join(failed)}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
