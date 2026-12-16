"""History: the recorded view of the machine over time."""

from __future__ import annotations

import time
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from .. import history as hist
from ..widgets import KeyValueGrid, LineChart, series_colours
from .base import Page

RANGES = [
    ("6 hours", 6),
    ("24 hours", 24),
    ("7 days", 24 * 7),
    ("30 days", 24 * 30),
    ("6 months", 24 * 182),
]


class HistoryPage(Page):
    title = "History"
    subtitle = "What the machine has been doing since recording started"

    def build(self) -> None:
        self._hours = 24.0

        controls = self.stacked_card("Range")
        row = ttk.Frame(controls.content, style="Card.TFrame")
        row.pack(fill="x")
        self._range_buttons: dict[str, ttk.Button] = {}
        for label, hours in RANGES:
            button = ttk.Button(
                row, text=label, command=lambda h=hours, label=label: self._set_range(h, label)
            )
            button.pack(side="left", padx=(0, 8))
            self._range_buttons[label] = button
        ttk.Button(row, text="Refresh", style="Accent.TButton", command=lambda: self._reload(force=True)).pack(side="right")

        self.range_note = ttk.Label(controls.content, text="", style="Muted.TLabel")
        self.range_note.pack(anchor="w", pady=(10, 0))

        # Battery health first: it is the reason this page exists.
        health = self.stacked_card(
            "Battery health",
            "Last full charge capacity as a share of design capacity",
        )
        self.health_chart = LineChart(health.content, self.palette, height=200, y_label="%")
        self.health_chart.pack(fill="x")
        self.track_table(self.health_chart)
        self.health_summary = KeyValueGrid(
            health.content, ["Now", "Change over range", "Projected"], key_width=20
        )
        self.health_summary.pack(fill="x", pady=(12, 0))
        ttk.Label(
            health.content,
            text=(
                "A single reading moves around with temperature and how recently the pack was "
                "calibrated. The slope over weeks is the number that means something."
            ),
            style="Muted.TLabel",
            wraplength=560,
            justify="left",
        ).pack(anchor="w", pady=(10, 0))

        charge = self.stacked_card("Charge level")
        self.charge_chart = LineChart(charge.content, self.palette, height=170, y_label="%", y_min=0, y_max=100)
        self.charge_chart.pack(fill="x")
        self.track_table(self.charge_chart)

        temps = self.stacked_card("Temperatures", "Every sensor the EC reports")
        self.temp_chart = LineChart(temps.content, self.palette, height=220, y_label="C")
        self.temp_chart.pack(fill="x")
        self.track_table(self.temp_chart)

        fans = self.stacked_card("Fan speed")
        self.fan_chart = LineChart(fans.content, self.palette, height=170, y_label="RPM", y_min=0)
        self.fan_chart.pack(fill="x")
        self.track_table(self.fan_chart)

        load = self.stacked_card("System load")
        self.load_chart = LineChart(load.content, self.palette, height=170, y_label="%", y_min=0, y_max=100)
        self.load_chart.pack(fill="x")
        self.track_table(self.load_chart)

        store = self.stacked_card("Recording")
        self.stats_grid = KeyValueGrid(store.content, key_width=20)
        self.stats_grid.pack(fill="x")
        buttons = ttk.Frame(store.content, style="Card.TFrame")
        buttons.pack(fill="x", pady=(14, 0))
        ttk.Button(buttons, text="Export CSV", command=self._export).pack(side="left", padx=(0, 8))
        ttk.Button(buttons, text="Clear history", style="Danger.TButton", command=self._clear).pack(side="left")

        self._set_range(24, "24 hours")

    def _set_range(self, hours: float, label: str) -> None:
        self._hours = hours
        for name, button in self._range_buttons.items():
            button.configure(style="Accent.TButton" if name == label else "TButton")
        self._reload(force=True)

    def refresh_slow(self) -> None:
        # History changes every couple of minutes at most, and six months of
        # it takes most of a second to aggregate, so reload at most once a
        # minute rather than on every 10 s page tick.
        self._reload(force=False)

    _loaded_at = 0.0
    _loading = False
    BUCKETS = 300

    def _reload(self, force: bool) -> None:
        store = self.app.history
        if store is None:
            self.range_note.configure(text="Recording is switched off. Turn it on in Settings.")
            return
        if self._loading or (not force and time.monotonic() - self._loaded_at < 60):
            return
        self._loading = True
        self.range_note.configure(text="Loading...")
        hours, buckets = self._hours, self.BUCKETS

        def query() -> dict:
            # Runs on a background thread. HistoryStore opens a fresh read
            # connection per call, so this is safe alongside the writer.
            metrics = store.metrics()
            return {
                "hours": hours,
                "health": store.series(hist.M_BATTERY_HEALTH, hours, buckets),
                "charge": store.series(hist.M_BATTERY_PERCENT, hours, buckets),
                "temps": [
                    (m[len(hist.TEMP_PREFIX):], store.series(m, hours, buckets))
                    for m in metrics
                    if m.startswith(hist.TEMP_PREFIX)
                ],
                "fans": [
                    (m[len(hist.FAN_PREFIX):], store.series(m, hours, buckets))
                    for m in metrics
                    if m.startswith(hist.FAN_PREFIX)
                ],
                "cpu": store.series(hist.M_CPU_PERCENT, hours, buckets),
                "memory": store.series(hist.M_MEMORY_PERCENT, hours, buckets),
                "stats": store.stats(),
            }

        self.app.run_background(query, self._apply)

    def _apply(self, data: dict | None) -> None:
        self._loading = False
        self._loaded_at = time.monotonic()
        if not data:
            self.range_note.configure(text="Could not read the history database. See the log.")
            return
        if data["hours"] != self._hours:
            # The range changed while loading; fetch the new one.
            self._reload(force=True)
            return

        colours = series_colours(self.palette)
        health = data["health"]
        self.health_chart.set_series(
            [("Health", colours[0], health.points)],
            empty_message="No battery health recorded yet. Readings appear once the EC has been polled.",
        )
        self._summarise_health(health)
        self.charge_chart.set_series([("Charge", colours[0], data["charge"].points)])

        def named(rows):
            return [
                (name, colours[i % len(colours)], series.points)
                for i, (name, series) in enumerate(rows)
                if series.points
            ]

        self.temp_chart.set_series(named(data["temps"]), empty_message="No temperatures recorded yet.")
        self.fan_chart.set_series(named(data["fans"]), empty_message="No fan speeds recorded yet.")
        self.load_chart.set_series(
            [("CPU", colours[0], data["cpu"].points), ("Memory", colours[1], data["memory"].points)]
        )
        self.stats_grid.update_many(data["stats"])
        self.range_note.configure(
            text=f"Showing the last {self._hours:.0f} hours, averaged into {self.BUCKETS} buckets."
        )

    def _summarise_health(self, series) -> None:
        if not series.points or len(series.points) < 2:
            self.health_summary.set("Now", "Not enough data yet", style="Muted.TLabel")
            self.health_summary.set("Change over range", "-")
            self.health_summary.set("Projected", "-")
            return

        first_t, first_v = series.points[0]
        last_t, last_v = series.points[-1]
        self.health_summary.set("Now", f"{last_v:.1f}%")

        delta = last_v - first_v
        days = max((last_t - first_t) / 86400, 0.01)
        self.health_summary.set(
            "Change over range",
            f"{delta:+.2f} points over {days:.1f} days",
            style="Warn.TLabel" if delta < -1 else "Value.TLabel",
        )

        # Only project from a window long enough for the slope to mean anything.
        if days < 7:
            self.health_summary.set(
                "Projected", "Needs at least a week of data", style="Muted.TLabel"
            )
            return
        per_year = delta / days * 365
        if per_year >= -0.1:
            self.health_summary.set("Projected", "No measurable decline")
            return
        years_to_80 = (last_v - 80) / abs(per_year) if last_v > 80 else 0
        self.health_summary.set(
            "Projected",
            f"{per_year:.1f} points a year at this rate"
            + (f", 80% in about {years_to_80:.1f} years" if years_to_80 else ""),
        )

    def _export(self) -> None:
        path = filedialog.asksaveasfilename(
            parent=self,
            title="Export history",
            defaultextension=".csv",
            filetypes=[("CSV", "*.csv"), ("All files", "*.*")],
            initialfile=f"framework-history-{time.strftime('%Y%m%d')}.csv",
        )
        if not path:
            return
        try:
            rows = self.app.history.export_csv(Path(path), hours=self._hours)
            messagebox.showinfo("Framework System Tool", f"Wrote {rows:,} rows.", parent=self)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("Framework System Tool", f"Export failed: {exc}", parent=self)

    def _clear(self) -> None:
        if not messagebox.askokcancel(
            "Framework System Tool",
            "Delete all recorded history? Battery wear tracking starts again from nothing.",
            parent=self,
        ):
            return
        self.range_note.configure(text="Clearing...")
        self.app.run_background(self.app.history.clear, lambda _r: self._reload(force=True))
