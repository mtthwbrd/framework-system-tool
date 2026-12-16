"""Battery, charger and charge limiting."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from .. import sysinfo
from ..fwtool import Result
from ..parsers import parse_charge_limit, parse_power
from ..widgets import Gauge, KeyValueGrid, OutlineView
from .base import Page

PRESETS = [("60%", 60), ("80%", 80), ("90%", 90), ("100%", 100)]


class PowerPage(Page):
    title = "Battery and power"
    subtitle = "Charge state, pack health and charging limits"
    requires = ("power", "charge-limit")

    def build(self) -> None:
        # Live state
        state = self.stacked_card("State")
        self.charge_gauge = Gauge(state.content, "Charge")
        self.charge_gauge.pack(fill="x", pady=(0, 4))
        self.health_gauge = Gauge(state.content, "Health")
        self.health_gauge.pack(fill="x", pady=(0, 10))
        self.state_grid = KeyValueGrid(
            state.content,
            ["Status", "Time remaining", "AC adapter", "Present voltage", "Present rate"],
            key_width=20,
        )
        self.state_grid.pack(fill="x")

        # Pack detail
        pack = self.stacked_card("Battery pack")
        self.pack_grid = KeyValueGrid(
            pack.content,
            [
                "Manufacturer",
                "Model",
                "Serial number",
                "Chemistry",
                "Last full charge",
                "Design capacity",
                "Current capacity",
                "Cycle count",
            ],
            key_width=20,
        )
        self.pack_grid.pack(fill="x")

        # Charge limit
        limit = self.stacked_card(
            "Charge limit",
            "Holding a lithium pack below full slows calendar ageing",
        )
        self.limit_readout = ttk.Label(limit.content, text="Reading limit", style="Big.TLabel")
        self.limit_readout.pack(anchor="w")
        self.limit_detail = ttk.Label(
            limit.content,
            text="Applied by the EC, so it survives reboots and applies before the OS loads.",
            style="Muted.TLabel",
            wraplength=560,
        )
        self.limit_detail.pack(anchor="w", pady=(0, 12))

        controls = ttk.Frame(limit.content, style="Card.TFrame")
        controls.pack(fill="x")

        self._slider_active = False
        self.limit_var = tk.IntVar(value=int(self.app.settings.get("last_charge_limit", 80)))
        self.slider = ttk.Scale(
            controls, from_=20, to=100, orient="horizontal", variable=self.limit_var,
            command=self._on_slider,
        )
        self.slider.pack(side="left", fill="x", expand=True)
        self.slider.bind("<ButtonPress-1>", lambda _e: setattr(self, "_slider_active", True))
        self.slider.bind("<ButtonRelease-1>", lambda _e: setattr(self, "_slider_active", False))
        self.slider_label = ttk.Label(controls, text="80%", style="Value.TLabel", width=6, anchor="e")
        self.slider_label.pack(side="left", padx=10)
        self.apply_button = ttk.Button(
            controls, text="Apply limit", style="Accent.TButton", command=self._apply_limit
        )
        self.apply_button.pack(side="left")

        presets = ttk.Frame(limit.content, style="Card.TFrame")
        presets.pack(fill="x", pady=(10, 0))
        for label, value in PRESETS:
            ttk.Button(presets, text=label, command=lambda v=value: self._apply_limit(v)).pack(
                side="left", padx=(0, 8)
            )

        self.limit_status = ttk.Label(limit.content, text="", style="Muted.TLabel", wraplength=560)
        self.limit_status.pack(anchor="w", pady=(10, 0))

        # Charge rate
        if self.supports("charge-current-limit") or self.supports("charge-rate-limit"):
            rate = self.stacked_card(
                "Charging rate",
                "Slower charging runs the pack cooler",
            )
            ttk.Label(
                rate.content,
                text=(
                    "Rate is expressed in C, where 1C charges the pack in an hour. "
                    "Current is in milliamps. Both accept an optional threshold, so the limit "
                    "only applies above a given state of charge."
                ),
                style="Muted.TLabel",
                wraplength=560,
                justify="left",
            ).pack(anchor="w", pady=(0, 12))

            rate_row = ttk.Frame(rate.content, style="Card.TFrame")
            rate_row.pack(fill="x", pady=(0, 8))
            ttk.Label(rate_row, text="Rate limit (C)", style="Key.TLabel", width=18, anchor="w").pack(side="left")
            self.rate_entry = ttk.Entry(rate_row, width=8)
            self.rate_entry.insert(0, "1")
            self.rate_entry.pack(side="left")
            ttk.Label(rate_row, text="above", style="Key.TLabel").pack(side="left", padx=8)
            self.rate_threshold = ttk.Entry(rate_row, width=6)
            self.rate_threshold.pack(side="left")
            ttk.Label(rate_row, text="%", style="Key.TLabel").pack(side="left", padx=(4, 12))
            ttk.Button(rate_row, text="Apply rate", command=self._apply_rate).pack(side="left")

            current_row = ttk.Frame(rate.content, style="Card.TFrame")
            current_row.pack(fill="x")
            ttk.Label(current_row, text="Current limit (mA)", style="Key.TLabel", width=18, anchor="w").pack(side="left")
            self.current_entry = ttk.Entry(current_row, width=8)
            self.current_entry.pack(side="left")
            ttk.Label(current_row, text="above", style="Key.TLabel").pack(side="left", padx=8)
            self.current_threshold = ttk.Entry(current_row, width=6)
            self.current_threshold.pack(side="left")
            ttk.Label(current_row, text="%", style="Key.TLabel").pack(side="left", padx=(4, 12))
            ttk.Button(current_row, text="Apply current", command=self._apply_current).pack(side="left")

            self.rate_status = ttk.Label(rate.content, text="", style="Muted.TLabel", wraplength=560)
            self.rate_status.pack(anchor="w", pady=(10, 0))
        else:
            self.rate_status = None

        raw = self.stacked_card("Raw output", "framework_tool --power -vv")
        self.raw_view = OutlineView(raw.content, self.palette, height=12)
        self.raw_view.pack(fill="both", expand=True)
        self.track_table(self.raw_view)

        self._on_slider(self.limit_var.get())

    # -- reads

    def refresh_fast(self) -> None:
        snapshot = sysinfo.battery_snapshot()
        if not snapshot.present:
            self.charge_gauge.set(None, "No battery")
            return
        self.charge_gauge.set(snapshot.percent, f"{snapshot.percent:.0f}%", warn_at=101, danger_at=101)
        self.state_grid.set("Status", snapshot.state)
        self.state_grid.set(
            "Time remaining",
            "On AC power" if snapshot.plugged else sysinfo.human_seconds(snapshot.seconds_left),
        )

    def refresh_slow(self) -> None:
        if self.supports("power"):
            self.submit("power:power", ["--power", "-vv"], self._on_power)
        if self.supports("charge-limit"):
            self.submit("power:limit", ["--charge-limit"], self._on_limit)

    def _on_power(self, result: Result) -> None:
        self.raw_view.set_text(result.text)
        if not result.ok:
            self.state_grid.set("AC adapter", "EC unavailable", style="Warn.TLabel")
            return

        info = parse_power(result.text)
        if info.ac_connected is not None:
            detail = "Connected" if info.ac_connected else "Not connected"
            if info.charger_voltage_mv and info.ac_connected:
                detail += f", {info.charger_voltage_mv / 1000:.1f} V at {info.charger_current_ma or 0:.0f} mA"
            self.state_grid.set("AC adapter", detail)
        if info.voltage_v:
            self.state_grid.set("Present voltage", f"{info.voltage_v:.3f} V")
        if info.rate_ma:
            self.state_grid.set("Present rate", f"{info.rate_ma:.0f} mA")

        health = info.health_percent
        if health is not None:
            style_hint = "Danger" if health < 70 else "Warn" if health < 85 else "Accent"
            self.health_gauge.set(min(health, 100.0), f"{health:.1f}%", warn_at=101, danger_at=101)
            self.health_gauge.bar.configure(style=f"{style_hint}.Horizontal.TProgressbar")

        self.pack_grid.update_many(
            {
                key: value
                for key, value in {
                    "Manufacturer": info.manufacturer,
                    "Model": info.model,
                    "Serial number": info.serial,
                    "Chemistry": info.chemistry,
                    "Last full charge": f"{info.lfcc_mah:.0f} mAh" if info.lfcc_mah else None,
                    "Design capacity": (
                        f"{info.design_mah:.0f} mAh"
                        + (f" / {info.design_wh:.1f} Wh" if info.design_wh else "")
                        if info.design_mah
                        else None
                    ),
                    "Current capacity": (
                        f"{info.capacity_mah:.0f} mAh"
                        + (f" / {info.capacity_wh:.1f} Wh" if info.capacity_wh else "")
                        if info.capacity_mah
                        else None
                    ),
                    "Cycle count": str(info.cycle_count) if info.cycle_count is not None else None,
                }.items()
                if value
            }
        )

    def _on_limit(self, result: Result) -> None:
        if not result.ok:
            self.limit_readout.configure(text="Unavailable")
            self.limit_detail.configure(text=self.app.explain_failure(result))
            return
        minimum, maximum = parse_charge_limit(result.text)
        if maximum is None:
            self.limit_readout.configure(text="Not reported")
            self.limit_detail.configure(text=result.text.strip()[:200])
            return
        self.limit_readout.configure(text=f"{maximum}%")
        minimum_note = f"Minimum {minimum}%. " if minimum is not None else ""
        self.limit_detail.configure(
            text=f"{minimum_note}Applied by the EC, so it survives reboots and applies "
            "before the OS loads."
        )
        # Do not drag the slider out from under someone mid-adjustment.
        if not self._slider_active:
            self.limit_var.set(maximum)
            self._on_slider(maximum)

    # -- writes

    def _on_slider(self, value) -> None:
        rounded = int(float(value))
        self.slider_label.configure(text=f"{rounded}%")

    def _apply_limit(self, value: int | None = None) -> None:
        target = int(value if value is not None else self.limit_var.get())
        if not 20 <= target <= 100:
            self.limit_status.configure(text="Enter a limit between 20 and 100.")
            return
        if not self.app.confirm_write(f"Set the battery charge limit to {target}%?"):
            return

        self.limit_var.set(target)
        self._on_slider(target)
        self.app.settings.set("last_charge_limit", target)
        self.limit_status.configure(text=f"Setting limit to {target}%...")
        self.apply_button.state(["disabled"])

        def done(result: Result) -> None:
            self.apply_button.state(["!disabled"])
            if result.ok:
                self.limit_status.configure(text=f"Limit set to {target}%.")
                self.submit("power:limit", ["--charge-limit"], self._on_limit)
            else:
                self.limit_status.configure(text=self.app.explain_failure(result))

        self.submit(f"power:set-limit:{target}", ["--charge-limit", str(target)], done)

    def _apply_rate(self) -> None:
        rate = self.rate_entry.get().strip()
        if not rate:
            return
        args = ["--charge-rate-limit", rate]
        threshold = self.rate_threshold.get().strip()
        if threshold:
            args.append(threshold)
        if not self.app.confirm_write(f"Set the charge rate limit to {rate}C?"):
            return
        self.rate_status.configure(text="Applying rate limit...")
        self.submit("power:rate", args, self._on_rate_result)

    def _apply_current(self) -> None:
        current = self.current_entry.get().strip()
        if not current:
            return
        args = ["--charge-current-limit", current]
        threshold = self.current_threshold.get().strip()
        if threshold:
            args.append(threshold)
        if not self.app.confirm_write(f"Limit charge current to {current} mA?"):
            return
        self.rate_status.configure(text="Applying current limit...")
        self.submit("power:current", args, self._on_rate_result)

    def _on_rate_result(self, result: Result) -> None:
        if self.rate_status is None:
            return
        self.rate_status.configure(
            text="Applied." if result.ok else self.app.explain_failure(result)
        )
        self.submit("power:power", ["--power", "-vv"], self._on_power)
