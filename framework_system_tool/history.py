"""Time-series recording.

The one thing a resident GUI can do that the CLI cannot is remember. Battery
wear is the case that matters: last-full-charge over design capacity is a
single number today, but the curve over six months is the difference between
"the pack is degrading" and "you happened to read it after a deep discharge".
The same applies to fan noise and thermals.

Storage is a long, narrow table rather than a column per metric, because EC
sensor names differ per board and per firmware and are not known in advance.

Threading: one writer thread owns the write connection and drains a queue.
Readers open their own short-lived connection. SQLite objects cannot be shared
across threads, and this avoids the question entirely.

Only the writer sets the journal mode. WAL is a property of the database
file, so readers inherit it; switching it needs an exclusive lock, and when
two connections try at once SQLite refuses one immediately rather than
waiting. Readers also wait for the writer's set-up, so a fresh database is
never contended while it is being created.
"""

from __future__ import annotations

import logging
import queue
import sqlite3
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)

SCHEMA_VERSION = 1
# Start-up attempts when the file is locked by something else (another
# instance, or a scanner on Windows), with a growing pause between them.
OPEN_ATTEMPTS = 5

# Metric naming: dotted namespace, stable prefixes so charts can group by them.
# EC sensor names are appended verbatim after their prefix.
M_BATTERY_PERCENT = "battery.percent"
M_BATTERY_HEALTH = "battery.health_percent"
M_BATTERY_LFCC = "battery.lfcc_mah"
M_BATTERY_DESIGN = "battery.design_mah"
M_BATTERY_CYCLES = "battery.cycles"
M_BATTERY_RATE = "battery.rate_ma"
M_BATTERY_VOLTAGE = "battery.voltage_v"
M_CPU_PERCENT = "cpu.percent"
M_MEMORY_PERCENT = "memory.percent"
TEMP_PREFIX = "temp."
FAN_PREFIX = "fan."


@dataclass(frozen=True)
class Series:
    metric: str
    points: list[tuple[float, float]]  # (unix seconds, value)

    @property
    def values(self) -> list[float]:
        return [v for _t, v in self.points]

    @property
    def latest(self) -> float | None:
        return self.points[-1][1] if self.points else None

    @property
    def minimum(self) -> float | None:
        return min(self.values) if self.points else None

    @property
    def maximum(self) -> float | None:
        return max(self.values) if self.points else None


class HistoryStore:
    def __init__(self, path: Path, retention_days: int = 180) -> None:
        self.path = path
        self.retention_days = retention_days
        self._queue: queue.Queue = queue.Queue(maxsize=100_000)
        self._dropped = 0
        self._stop = threading.Event()
        self._ready = threading.Event()
        self._error: str | None = None
        self._writer = threading.Thread(target=self._run, name="history-writer", daemon=True)
        self._writer.start()

    # -- connections

    def _connect(self, read_only: bool = False) -> sqlite3.Connection:
        if read_only:
            # The writer created the file and set WAL; see the module docstring.
            conn = sqlite3.connect(str(self.path), timeout=5.0)
            conn.execute("PRAGMA query_only=ON")
            return conn
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.path), timeout=5.0)
        try:
            # WAL lets a reader work while the writer thread is mid-transaction,
            # which is the whole point of splitting them.
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
        except sqlite3.Error:
            conn.close()
            raise
        return conn

    @contextmanager
    def _reader(self) -> Iterator[sqlite3.Connection]:
        """A read-only connection, once the writer has set the database up.

        Never waits: readers run on the Tk thread, so before set-up finishes
        this raises sqlite3.Error like any other failed read, and each
        caller's existing error path returns nothing yet.
        """
        if not self._ready.is_set():
            raise sqlite3.OperationalError("history is starting")
        if self._error is not None:
            raise sqlite3.OperationalError(self._error)
        conn = self._connect(read_only=True)
        try:
            yield conn
        finally:
            conn.close()

    def _open_writer(self) -> sqlite3.Connection:
        for attempt in range(1, OPEN_ATTEMPTS + 1):
            conn = None
            try:
                conn = self._connect()
                self._migrate(conn)
                return conn
            except sqlite3.OperationalError as exc:
                if conn is not None:
                    conn.close()
                if "locked" not in str(exc) or attempt == OPEN_ATTEMPTS:
                    raise
                log.info("History database locked, retrying (%d of %d)", attempt, OPEN_ATTEMPTS)
                time.sleep(0.2 * attempt)
        raise AssertionError("unreachable")

    def _migrate(self, conn: sqlite3.Connection) -> None:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS samples (
                ts     INTEGER NOT NULL,
                metric TEXT    NOT NULL,
                value  REAL    NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_samples_metric_ts ON samples(metric, ts);
            CREATE TABLE IF NOT EXISTS meta (
                key   TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            """
        )
        conn.execute(
            "INSERT OR REPLACE INTO meta(key, value) VALUES('schema_version', ?)",
            (str(SCHEMA_VERSION),),
        )
        conn.commit()

    # -- writer thread

    def _run(self) -> None:
        try:
            conn = self._open_writer()
            self._prune(conn)
        except (sqlite3.Error, OSError) as exc:
            # OSError too: an uncreatable folder used to kill this thread
            # without an error, and available then reported True.
            self._error = str(exc)
            log.warning("History disabled: %s", exc)
            self._ready.set()
            return

        self._ready.set()
        pending: list[tuple[int, str, float]] = []
        last_flush = time.monotonic()
        last_prune = time.monotonic()

        while not self._stop.is_set():
            try:
                item = self._queue.get(timeout=0.5)
                if item is not None:
                    pending.append(item)
            except queue.Empty:
                pass

            # Drain greedily rather than one per loop, so a burst (a backfill,
            # or a long stall) cannot outrun the writer and overflow the queue.
            while len(pending) < 5000:
                try:
                    item = self._queue.get_nowait()
                except queue.Empty:
                    break
                if item is not None:
                    pending.append(item)

            now = time.monotonic()
            # Batch writes: a sample set is a dozen rows and committing each
            # one separately would hammer the disk for no reason.
            if pending and (len(pending) >= 200 or now - last_flush > 2.0):
                try:
                    conn.executemany(
                        "INSERT INTO samples(ts, metric, value) VALUES(?, ?, ?)", pending
                    )
                    conn.commit()
                    pending.clear()
                except sqlite3.Error as exc:
                    # Usually a transient lock (a reader, or clear() running
                    # VACUUM). Keep the batch and try again next flush rather
                    # than throwing it away; cap it so a dead database cannot
                    # grow memory without limit.
                    log.warning("History write failed, will retry: %s", exc)
                    try:
                        conn.rollback()
                    except sqlite3.Error:
                        pass
                    if len(pending) > 50_000:
                        self._dropped += len(pending) - 50_000
                        del pending[:-50_000]
                last_flush = now

            if now - last_prune > 3600:
                self._prune(conn)
                last_prune = now

        if pending:
            try:
                conn.executemany("INSERT INTO samples(ts, metric, value) VALUES(?, ?, ?)", pending)
                conn.commit()
            except sqlite3.Error:
                pass
        conn.close()

    def _prune(self, conn: sqlite3.Connection) -> None:
        cutoff = int(time.time()) - self.retention_days * 86400
        try:
            conn.execute("DELETE FROM samples WHERE ts < ?", (cutoff,))
            conn.commit()
        except sqlite3.Error as exc:
            log.debug("Prune failed: %s", exc)

    # -- writing

    @property
    def available(self) -> bool:
        self._ready.wait(timeout=5.0)
        return self._error is None

    def record(self, metric: str, value: float, ts: int | None = None) -> None:
        if value is None:
            return
        try:
            self._queue.put_nowait((ts or int(time.time()), metric, float(value)))
        except queue.Full:
            # Dropping a sample beats blocking the UI thread, but count it so
            # the Settings page can show that it happened rather than hiding it.
            self._dropped += 1
        except (TypeError, ValueError):
            pass

    def record_many(self, values: dict[str, float | None], ts: int | None = None) -> None:
        stamp = ts or int(time.time())
        for metric, value in values.items():
            if value is not None:
                self.record(metric, value, stamp)

    # -- reading

    def metrics(self, since_days: int = 365) -> list[str]:
        cutoff = int(time.time()) - since_days * 86400
        try:
            with self._reader() as conn:
                rows = conn.execute(
                    "SELECT DISTINCT metric FROM samples WHERE ts >= ? ORDER BY metric", (cutoff,)
                ).fetchall()
            return [r[0] for r in rows]
        except sqlite3.Error:
            return []

    def series(
        self,
        metric: str,
        hours: float = 24.0,
        buckets: int = 400,
        aggregate: str = "avg",
    ) -> Series:
        """Fetch one metric, averaged into time buckets.

        Six months of two-minute samples is well over a hundred thousand rows.
        Bucketing in SQL keeps the chart to a few hundred points regardless of
        the window, so drawing cost does not grow with history.
        """
        end = int(time.time())
        start = end - int(hours * 3600)
        width = max(1, (end - start) // max(1, buckets))
        func = {"avg": "AVG", "min": "MIN", "max": "MAX"}.get(aggregate, "AVG")

        try:
            with self._reader() as conn:
                rows = conn.execute(
                    f"""
                    SELECT (ts / ?) * ? AS bucket, {func}(value)
                    FROM samples
                    WHERE metric = ? AND ts >= ? AND ts <= ?
                    GROUP BY bucket
                    ORDER BY bucket
                    """,
                    (width, width, metric, start, end),
                ).fetchall()
            return Series(metric, [(float(t), float(v)) for t, v in rows])
        except sqlite3.Error as exc:
            log.debug("History read failed: %s", exc)
            return Series(metric, [])

    def stats(self) -> dict[str, str]:
        try:
            with self._reader() as conn:
                count = conn.execute("SELECT COUNT(*) FROM samples").fetchone()[0]
                span = conn.execute("SELECT MIN(ts), MAX(ts) FROM samples").fetchone()
                metrics = conn.execute("SELECT COUNT(DISTINCT metric) FROM samples").fetchone()[0]
        except sqlite3.Error as exc:
            return {"Status": f"Unavailable: {exc}"}

        info = {
            "Samples": f"{count:,}",
            "Dropped": f"{self._dropped:,}" if self._dropped else "None",
            "Metrics": str(metrics),
            "Retention": f"{self.retention_days} days",
        }
        try:
            info["Database size"] = f"{self.path.stat().st_size / 1_048_576:.1f} MB"
        except OSError:
            pass
        if span and span[0]:
            first = time.strftime("%d %b %Y", time.localtime(span[0]))
            days = (span[1] - span[0]) / 86400
            info["Recording since"] = f"{first} ({days:.1f} days)"
        else:
            info["Recording since"] = "Nothing recorded yet"
        return info

    def export_csv(self, destination: Path, hours: float = 24 * 30) -> int:
        """Write the raw samples to CSV. Returns the row count."""
        import csv

        end = int(time.time())
        start = end - int(hours * 3600)
        written = 0
        with self._reader() as conn:
            rows = conn.execute(
                "SELECT ts, metric, value FROM samples WHERE ts >= ? ORDER BY ts", (start,)
            )
            with destination.open("w", newline="", encoding="utf-8") as fh:
                writer = csv.writer(fh)
                writer.writerow(["timestamp_utc", "unix_seconds", "metric", "value"])
                for ts, metric, value in rows:
                    writer.writerow(
                        [time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts)), ts, metric, value]
                    )
                    written += 1
        return written

    def clear(self) -> None:
        conn = self._connect()
        try:
            conn.execute("DELETE FROM samples")
            conn.commit()
            conn.execute("VACUUM")
        except sqlite3.Error as exc:
            log.warning("Could not clear history: %s", exc)
        finally:
            conn.close()

    def shutdown(self) -> None:
        self._stop.set()
        try:
            self._queue.put_nowait(None)  # wake the writer now, not at its next poll
        except queue.Full:
            pass
        self._writer.join(timeout=3.0)
