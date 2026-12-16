"""Temperatures, fans and thermal thresholds."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from .. import sysinfo
from ..fancurve import DEFAULT_CURVE, interpolate, validate
from ..fwtool import Result
from ..parsers import parse_thermal
from ..widgets import ConsoleText, KeyValueGrid, LineChart, Table, series_colours
from .base import Page


class ThermalPage(Page):
    title = "Thermal and fans"
    subtitle = "EC sensor readings and manual fan control"
    requires = ("thermal",)

    def build(self) -> None:
        sensors = self.stacked_card("Sensors", "Names are supplied by the EC firmware")
        self.sensor_table = Table(
            sensors.content, self.palette, ["Sensor", "Temperature"], [340, 120], height=7
        )
        self.sensor_table.pack(fill="both", expand=True)
        self.track_table(self.sensor_table)

        self.throttle_grid = KeyValueGrid(sensors.content, ["Throttling"], key_width=18)
        self.throttle_grid.pack(fill="x", pady=(12, 0))

        fans = self.stacked_card("Fans")
        self.fan_table = Table(fans.content, self.palette, ["Fan", "Speed"], [340, 120], height=3)
        self.fan_table.pack(fill="x")
        self.track_table(self.fan_table)

        if self.supports("fansetduty") or self.supports("fansetrpm"):
            control = ttk.Frame(fans.content, style="Card.TFrame")
            control.pack(fill="x", pady=(14, 0))

            duty_row = ttk.Frame(control, style="Card.TFrame")
            duty_row.pack(fill="x", pady=(0, 8))
            ttk.Label(duty_row, text="Duty cycle", style="Key.TLabel", width=14, anchor="w").pack(side="left")
            self.duty_var = tk.IntVar(value=40)
            ttk.Scale(
                duty_row, from_=0, to=100, orient="horizontal", variable=self.duty_var,
                command=lambda v: self.duty_label.configure(text=f"{int(float(v))}%"),
            ).pack(side="left", fill="x", expand=True)
            self.duty_label = ttk.Label(duty_row, text="40%", style="Value.TLabel", width=6, anchor="e")
            self.duty_label.pack(side="left", padx=10)
            ttk.Button(duty_row, text="Set duty", command=self._set_duty).pack(side="left")

            rpm_row = ttk.Frame(control, style="Card.TFrame")
            rpm_row.pack(fill="x", pady=(0, 8))
            ttk.Label(rpm_row, text="Target RPM", style="Key.TLabel", width=14, anchor="w").pack(side="left")
            self.rpm_entry = ttk.Entry(rpm_row, width=10)
            self.rpm_entry.pack(side="left", padx=(0, 10))
            ttk.Button(rpm_row, text="Set RPM", command=self._set_rpm).pack(side="left")
            ttk.Button(
                rpm_row, text="Return to automatic", style="Accent.TButton", command=self._auto_fan
            ).pack(side="left", padx=10)

            self.fan_status = ttk.Label(
                control,
                text=(
                    "A manual fan setting overrides the EC curve until you return to automatic "
                    "or the machine power cycles. The EC will still shut down on an over-temperature."
                ),
                style="Muted.TLabel",
                wraplength=560,
                justify="left",
            )
            self.fan_status.pack(anchor="w", pady=(6, 0))
        else:
            self.fan_status = None

        if self.supports("fansetduty") and self.supports("thermal"):
            self._build_curve_card()

        if self.supports("thermalget"):
            thresholds = self.stacked_card(
                "Thresholds",
                "Temperatures at which the EC warns, throttles or halts",
            )
            self.threshold_view = ConsoleText(thresholds.content, self.palette, height=9)
            self.threshold_view.pack(fill="both", expand=True)
            self.track_table(self.threshold_view)
            ttk.Label(
                thresholds.content,
                text=(
                    "There is no command to restore defaults. They live in the EC firmware and are "
                    "only reapplied when the EC itself restarts, so note the current values before "
                    "changing anything. Editing is deliberately left to the Advanced page."
                ),
                style="Muted.TLabel",
                wraplength=560,
                justify="left",
            ).pack(anchor="w", pady=(10, 0))
        else:
            self.threshold_view = None

        host = self.stacked_card("Host sensors", "Reported by the operating system")
        self.host_table = Table(host.content, self.palette, ["Sensor", "Temperature"], [340, 120], height=6)
        self.host_table.pack(fill="x")
        self.track_table(self.host_table)

    def _build_curve_card(self) -> None:
        curve = self.stacked_card(
            "Fan curve",
            "Software fan control, with automatic restore if anything goes wrong",
        )
        ttk.Label(
            curve.content,
            text=(
                "The EC keeps its own thermal protection regardless of what is set here: it "
                "will still throttle and still halt the machine on an over-temperature. What "
                "this changes is the fan response below those limits.\n\n"
                "A manual duty persists in the EC until something clears it. If this app stops "
                "running with the fans pinned, automatic control is restored on exit, on a "
                "failed temperature read, and by a watchdog if the control loop stalls. A hard "
                "power loss is the one case none of that covers."
            ),
            style="Muted.TLabel",
            wraplength=580,
            justify="left",
        ).pack(anchor="w", pady=(0, 14))

        # x is temperature here, not time.
        self.curve_chart = LineChart(
            curve.content, self.palette, height=190, y_label="Duty %",
            y_min=0, y_max=105, x_mode="numeric", x_label="C",
        )
        self.curve_chart.pack(fill="x")
        self.track_table(self.curve_chart)

        points_row = ttk.Frame(curve.content, style="Card.TFrame")
        points_row.pack(fill="x", pady=(12, 0))
        ttk.Label(points_row, text="Points", style="Key.TLabel", width=14, anchor="w").pack(side="left")
        self.curve_entry = ttk.Entry(points_row)
        self.curve_entry.insert(0, self._format_curve(DEFAULT_CURVE))
        self.curve_entry.pack(side="left", fill="x", expand=True, padx=(0, 8))
        ttk.Button(points_row, text="Preview", command=self._preview_curve).pack(side="left")
        ttk.Label(
            curve.content,
            text="Temperature:duty pairs, comma separated. For example 45:0, 60:30, 75:70, 85:100",
            style="Muted.TLabel",
        ).pack(anchor="w", pady=(6, 0))

        sensor_row = ttk.Frame(curve.content, style="Card.TFrame")
        sensor_row.pack(fill="x", pady=(12, 0))
        ttk.Label(sensor_row, text="Drive from", style="Key.TLabel", width=14, anchor="w").pack(side="left")
        self.curve_sensor = ttk.Combobox(sensor_row, values=["hottest sensor"], state="readonly", width=26)
        self.curve_sensor.set("hottest sensor")
        self.curve_sensor.pack(side="left", padx=(0, 12))
        ttk.Label(sensor_row, text="Interval", style="Key.TLabel").pack(side="left")
        self.curve_interval = ttk.Combobox(
            sensor_row, values=["3", "5", "10", "15"], state="readonly", width=5
        )
        self.curve_interval.set("5")
        self.curve_interval.pack(side="left", padx=(8, 4))
        ttk.Label(sensor_row, text="seconds", style="Key.TLabel").pack(side="left")

        run_row = ttk.Frame(curve.content, style="Card.TFrame")
        run_row.pack(fill="x", pady=(14, 0))
        self.curve_button = ttk.Button(
            run_row, text="Start fan curve", style="Accent.TButton", command=self._toggle_curve
        )
        self.curve_button.pack(side="left")
        ttk.Button(
            run_row, text="Restore automatic now", command=self._auto_fan
        ).pack(side="left", padx=8)

        self.curve_status = ttk.Label(curve.content, text="Stopped", style="Muted.TLabel", wraplength=580)
        self.curve_status.pack(anchor="w", pady=(12, 0))

        self.app.fan_curve.on_state_change = self._on_curve_status
        self._preview_curve()
        self._sync_curve_button()

    def _format_curve(self, points) -> str:
        return ", ".join(f"{int(t)}:{int(d)}" for t, d in points)

    def _parse_curve(self) -> list[tuple[float, float]] | None:
        raw = self.curve_entry.get().strip()
        points = []
        for chunk in raw.split(","):
            chunk = chunk.strip()
            if not chunk:
                continue
            if ":" not in chunk:
                self.curve_status.configure(text=f"Could not read '{chunk}'. Use temperature:duty.")
                return None
            temp, _, duty = chunk.partition(":")
            try:
                points.append((float(temp), float(duty)))
            except ValueError:
                self.curve_status.configure(text=f"Could not read '{chunk}'. Both values must be numbers.")
                return None
        return points

    def _preview_curve(self) -> None:
        points = self._parse_curve()
        if points is None:
            return
        ok, message = validate(points)
        colours = series_colours(self.palette)
        # Plot the interpolated response, not just the corner points, so the
        # shape between them is visible.
        low = min(p[0] for p in points) - 5 if points else 30
        high = max(p[0] for p in points) + 5 if points else 90
        curve_line = [(t, interpolate(points, t)) for t in range(int(low), int(high) + 1)]
        self.curve_chart.set_series([("Duty", colours[0], curve_line)])
        self.curve_status.configure(
            text=message if not ok else f"Curve looks valid. {len(points)} points."
        )

    def _sync_curve_button(self) -> None:
        running = self.app.fan_curve.running
        self.curve_button.configure(text="Stop fan curve" if running else "Start fan curve")

    def _toggle_curve(self) -> None:
        controller = self.app.fan_curve
        if controller.running:
            controller.stop("Stopped by you")
            self._sync_curve_button()
            return

        if getattr(self.app, "console_following", False):
            self.curve_status.configure(
                text="Stop following the EC console before starting the fan curve.", style="Danger.TLabel"
            )
            return
        points = self._parse_curve()
        if points is None:
            return
        ok, message = validate(points)
        if not ok:
            self.curve_status.configure(text=message, style="Danger.TLabel")
            return
        if not self.app.confirm_write(
            "Start software fan control?\n\n"
            "This overrides the EC fan curve until you stop it. Automatic control is "
            "restored when you stop, when the app closes, or if the control loop fails."
        ):
            return

        controller.curve = points
        controller.interval = float(self.curve_interval.get())
        chosen = self.curve_sensor.get()
        controller.sensor = "" if chosen == "hottest sensor" else chosen
        started, error = controller.start()
        if not started:
            self.curve_status.configure(text=error, style="Danger.TLabel")
            return
        self._sync_curve_button()

    def _on_curve_status(self, message: str) -> None:
        # Called from the command queue callback, already on the Tk thread.
        if not hasattr(self, "curve_status"):
            return
        style = "Danger.TLabel" if "failed" in message.lower() else "Muted.TLabel"
        self.curve_status.configure(text=message, style=style)
        self._sync_curve_button()

    def refresh_fast(self) -> None:
        readings = sysinfo.host_temperatures()
        if readings:
            self.host_table.set_rows([(name, f"{value:.0f} C") for name, value in readings])
        else:
            self.host_table.set_rows([("None exposed by this platform", "")])

    def refresh_slow(self) -> None:
        if self.supports("thermal"):
            self.submit("thermal:read", ["--thermal"], self._on_thermal)
        if self.threshold_view is not None:
            self.submit("thermal:thresholds", ["--thermalget"], self._on_thresholds)

    def _on_thermal(self, result: Result) -> None:
        if not result.ok:
            self.sensor_table.set_rows([(self.app.explain_failure(result), "")])
            return
        info = parse_thermal(result.text)
        self.sensor_table.set_rows([(name, f"{value:.0f} C") for name, value in info.sensors])

        if hasattr(self, "curve_sensor") and info.sensors:
            names = ["hottest sensor"] + [name for name, _v in info.sensors]
            if list(self.curve_sensor.cget("values")) != names:
                current = self.curve_sensor.get()
                self.curve_sensor.configure(values=names)
                self.curve_sensor.set(current if current in names else "hottest sensor")
        self.fan_table.set_rows([(name, f"{rpm} RPM") for name, rpm in info.fans] or [("None reported", "")])

        flags = []
        if info.throttle_soft:
            flags.append("soft")
        if info.throttle_hard:
            flags.append("hard")
        self.throttle_grid.set(
            "Throttling",
            ", ".join(flags) if flags else "None",
            style="Warn.TLabel" if flags else "Value.TLabel",
        )

    def _on_thresholds(self, result: Result) -> None:
        if self.threshold_view is not None:
            self.threshold_view.set_text(result.text.strip() or "No threshold data returned.")

    # -- fan writes

    def _set_duty(self) -> None:
        value = int(self.duty_var.get())
        if not self.app.confirm_write(f"Run the fans at {value}% duty and stop automatic control?"):
            return
        self._fan_command(["--fansetduty", str(value)], f"Fan duty set to {value}%.")

    def _set_rpm(self) -> None:
        raw = self.rpm_entry.get().strip()
        if not raw.isdigit():
            self.fan_status.configure(text="Enter a whole number of RPM.")
            return
        if not self.app.confirm_write(f"Run the fans at {raw} RPM and stop automatic control?"):
            return
        self._fan_command(["--fansetrpm", raw], f"Fan target set to {raw} RPM.")

    def _auto_fan(self) -> None:
        # Through the controller, which stops a running curve first. Sending
        # --autofanctrl directly left the curve running, and it pinned the
        # fans again on the next temperature change.
        self.app.fan_curve.user_restore_auto()
        if self.fan_status is not None:
            self.fan_status.configure(text="Returning to automatic...")
        self._sync_curve_button_safe()

    def _fan_command(self, args: list[str], success: str) -> None:
        """Manual duty or RPM. Goes through the controller so it stops the curve."""
        if self.fan_status is not None:
            self.fan_status.configure(text="Applying...")

        def done(result: Result) -> None:
            if self.fan_status is not None:
                self.fan_status.configure(
                    text=success if result.ok else self.app.explain_failure(result)
                )
            self._sync_curve_button_safe()
            self.submit("thermal:read", ["--thermal"], self._on_thermal)

        self.app.fan_curve.manual(args, done)
        self._sync_curve_button_safe()

    def _sync_curve_button_safe(self) -> None:
        if hasattr(self, "curve_button"):
            self._sync_curve_button()
