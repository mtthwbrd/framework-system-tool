"""history.HistoryStore start-up, headless.

On a new database the writer thread switches it to WAL. Readers used to open
their own connections straight away and try the same switch; SQLite refuses
the loser at once instead of waiting, and when the loser was the writer,
history stayed off for the whole session ("History disabled: database is
locked", seen on the Windows CI runner and reproduced here on Linux).
"""
import os
import sys
import tempfile
import threading
from pathlib import Path

CFG = tempfile.mkdtemp(prefix="fwcfg-")
os.environ["APPDATA"] = CFG
os.environ["XDG_CONFIG_HOME"] = CFG
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import logging  # noqa: E402
import sqlite3  # noqa: E402

from framework_system_tool.history import HistoryStore  # noqa: E402

logging.disable(logging.WARNING)


def _fresh() -> Path:
    return Path(tempfile.mkdtemp(prefix="fwhist-", dir=CFG)) / "history.sqlite"


def test_readers_at_start_up_never_disable_history():
    # About one start in eight lost the race before the fix; 60 starts make a
    # pass by luck vanishingly unlikely.
    lost = 0
    for _ in range(60):
        go = threading.Event()
        box = {}

        def hammer(go=go, box=box):
            go.wait()
            for _ in range(20):
                box["s"].metrics()
                box["s"].stats()

        threads = [threading.Thread(target=hammer) for _ in range(4)]
        for t in threads:
            t.start()
        box["s"] = HistoryStore(_fresh())
        go.set()
        for t in threads:
            t.join()
        if not box["s"].available:
            lost += 1
        box["s"].shutdown()
    assert lost == 0, f"history disabled on {lost} of 60 starts"


def test_readers_do_not_wait_for_start_up():
    # Readers run on the Tk thread: before set-up they return nothing at once.
    import time

    import framework_system_tool.history as H

    real = H.HistoryStore._open_writer

    def slow(self):
        time.sleep(1.0)
        return real(self)

    H.HistoryStore._open_writer = slow
    try:
        s = HistoryStore(_fresh())
        t0 = time.monotonic()
        got = s.metrics(), s.series("battery.percent").points, s.stats()
        took = time.monotonic() - t0
        assert took < 0.5, f"readers blocked for {took:.2f}s"
        assert got[0] == [] and got[1] == [] and "starting" in got[2].get("Status", ""), got
        assert s.available
        s.shutdown()
    finally:
        H.HistoryStore._open_writer = real


def test_database_is_wal_and_readers_see_writes():
    path = _fresh()
    s = HistoryStore(path)
    assert s.available
    s.record("battery.percent", 80.0, ts=1_900_000_000)
    s.shutdown()  # flushes the pending batch
    conn = sqlite3.connect(str(path))
    try:
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    finally:
        conn.close()
    again = HistoryStore(path)
    try:
        assert again.available  # readers never wait; this does
        assert "battery.percent" in again.metrics(since_days=36500), again.metrics(since_days=36500)
    finally:
        again.shutdown()


def test_unusable_path_is_reported_not_raised():
    blocker = Path(CFG) / "a-file"
    blocker.write_text("")
    s = HistoryStore(blocker / "history.sqlite")  # parent is a file
    assert not s.available
    assert s.metrics() == [] and "Unavailable" in s.stats().get("Status", "Unavailable")
    s.shutdown()


if __name__ == "__main__":
    fails = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"  ok   {name}")
            except AssertionError as exc:
                fails += 1
                print(f"  FAIL {name}: {str(exc)[:600]}")
            except Exception as exc:  # noqa: BLE001
                fails += 1
                print(f"  ERROR {name}: {exc!r}")
    print("\nALL HISTORY TESTS PASSED" if not fails else f"\n{fails} FAILED")
    sys.exit(1 if fails else 0)
