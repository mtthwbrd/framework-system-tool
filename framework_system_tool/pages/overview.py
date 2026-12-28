"""Overview: the single screen worth leaving open."""

from __future__ import annotations

from tkinter import ttk

import psutil

from .. import history as H
from .. import sysinfo
from ..compat import IS_WINDOWS
from ..fwtool import Result
from ..parsers import parse_charge_limit, parse_power, parse_thermal, parse_versions
from ..widgets import Gauge, KeyValueGrid
from .base import Page


class OverviewPage(Page):
    title = "Overview"
    subtitle = "Live state of the machine at a glance"

    def build(self) -> None:
        self._cpu = sysinfo.CpuSampler()

        # Identity
        identity = self.stacked_card("Machine")
        self.identity_grid = KeyValueGrid(
            identity.content,
            ["Model", "Mainboard", "BIOS", "EC firmware", "Operating system", "Uptime"],
        )
        self.identity_grid.pack(fill="x")
        # SMBIOS identity costs a PowerShell start on Windows, so it fills in
        # from a background thread. --versions overwrites it with EC data later.
        self.app.run_background(sysinfo.firmware_identity, self._on_identity)

        # Load
        load = self.stacked_card("Load")
        self.cpu_gauge = Gauge(load.content, "CPU")
        self.cpu_gauge.pack(fill="x")
        self.mem_gauge = Gauge(load.content, "Memory")
        self.mem_gauge.pack(fill="x")
        self.disk_gauge = Gauge(load.content, "System disk")
        self.disk_gauge.pack(fill="x")

        # Battery
        battery = self.stacked_card("Battery")
        self.battery_gauge = Gauge(battery.content, "Charge")
        self.battery_gauge.pack(fill="x", pady=(0, 8))
        self.health_gauge = Gauge(battery.content, "Health")
        self.health_gauge.pack(fill="x", pady=(0, 10))
        self.battery_grid = KeyValueGrid(
            battery.content,
            ["State", "Time remaining", "Charge limit", "Cycle count", "Capacity", "Wear trend"],
        )
        self.battery_grid.pack(fill="x")

        # Profile
        profile_card = self.stacked_card("Active profile")
        self.profile_grid = KeyValueGrid(profile_card.content, ["Last applied"])
        self.profile_grid.pack(fill="x")

        # Thermals
        thermal = self.stacked_card("Thermal")
        self.thermal_grid = KeyValueGrid(thermal.content, ["Hottest sensor", "Fans", "Throttling"])
        self.thermal_grid.pack(fill="x")
        self.thermal_note = ttk.Label(thermal.content, text="", style="Muted.TLabel", wraplength=560)
        self.thermal_note.pack(anchor="w", pady=(8, 0))

    def _on_identity(self, identity: dict[str, str] | None) -> None:
        for key in ("Model", "Mainboard"):
            current = self.identity_grid._rows[key].cget("text")
            if identity and identity.get(key) and current in ("-", ""):
                self.identity_grid.set(key, identity[key])

    # -- fast telemetry

    def refresh_fast(self) -> None:
        self.cpu_gauge.set(self._cpu.overall())

        vm = psutil.virtual_memory()
        self.mem_gauge.set(
            vm.percent,
            f"{sysinfo.human_bytes(vm.used)} / {sysinfo.human_bytes(vm.total)}",
        )

        try:
            root = "C:\\" if IS_WINDOWS else "/"
            usage = psutil.disk_usage(root)
            self.disk_gauge.set(usage.percent, f"{sysinfo.human_bytes(usage.free)} free")
        except OSError:
            self.disk_gauge.set(None)

        snapshot = sysinfo.battery_snapshot()
        if snapshot.present:
            self.battery_gauge.set(
                snapshot.percent, f"{snapshot.percent:.0f}%", warn_at=101, danger_at=101
            )
            self.battery_grid.set("State", snapshot.state)
            self.battery_grid.set(
                "Time remaining",
                "On AC power" if snapshot.plugged else sysinfo.human_seconds(snapshot.seconds_left),
            )
        else:
            self.battery_gauge.set(None)
            self.battery_grid.set("State", "No battery detected")

        summary = sysinfo.system_summary()
        self.identity_grid.set("Operating system", summary.get("Operating system"))
        self.identity_grid.set("Uptime", summary.get("Uptime"))

        active = self.app.settings.get("active_profile")
        self.profile_grid.set(
            "Last applied",
            active or "None yet. Set one up on the Profiles page.",
            style="Value.TLabel" if active else "Muted.TLabel",
        )

        self._show_wear_trend()

    def _show_wear_trend(self) -> None:
        """Battery wear over the recorded window.

        This is the single number the CLI cannot give you, so it belongs on
        the first screen rather than buried behind a chart.
        """
        store = self.app.history
        if store is None:
            self.battery_grid.set("Wear trend", "Recording is off", style="Muted.TLabel")
            return
        series = store.series(H.M_BATTERY_HEALTH, hours=24 * 90, buckets=120)
        if len(series.points) < 2:
            self.battery_grid.set(
                "Wear trend", "Not enough history yet", style="Muted.TLabel"
            )
            return
        (first_t, first_v), (last_t, last_v) = series.points[0], series.points[-1]
        days = max((last_t - first_t) / 86400, 0.01)
        if days < 7:
            self.battery_grid.set(
                "Wear trend", f"{days:.1f} days recorded, needs a week", style="Muted.TLabel"
            )
            return
        delta = last_v - first_v
        self.battery_grid.set(
            "Wear trend",
            f"{delta:+.2f} points over {days:.0f} days",
            style="Warn.TLabel" if delta < -1 else "Value.TLabel",
        )

    # -- EC telemetry

    def refresh_slow(self) -> None:
        # Firmware versions do not change while the machine is running, and
        # --versions is the slowest query (up to 40 s). Read it once.
        if self.supports("versions") and self.app.last_versions is None and not self._versions_requested:
            self._versions_requested = True
            self.submit("overview:versions", ["--versions"], self._on_versions, timeout=40)
        if self.supports("power"):
            self.submit("overview:power", ["--power", "-vv"], self._on_power)
        if self.supports("charge-limit"):
            self.submit("overview:charge-limit", ["--charge-limit"], self._on_charge_limit)
        if self.supports("thermal"):
            self.submit("overview:thermal", ["--thermal"], self._on_thermal)

    _versions_requested = False

    def _on_versions(self, result: Result) -> None:
        self._versions_requested = result.ok
        if not result.ok:
            self.identity_grid.set("BIOS", "Unavailable", style="Muted.TLabel")
            return
        info = parse_versions(result.text)
        # Shared with the Report page, which shows BIOS and EC versions.
        self.app.last_versions = info
        if info.board_type:
            self.identity_grid.set("Model", info.board_type)
        if info.board_revision:
            self.identity_grid.set("Mainboard", info.board_revision)
        bios = " ".join(filter(None, [info.bios_version, f"({info.bios_date})" if info.bios_date else ""]))
        self.identity_grid.set("BIOS", bios or None)
        ec = info.ec_build or ""
        if info.ec_image:
            ec = f"{ec}  [{info.ec_image}]" if ec else info.ec_image
        self.identity_grid.set("EC firmware", ec or None)

    def _on_power(self, result: Result) -> None:
        if not result.ok:
            self.battery_grid.set("Capacity", "EC unavailable", style="Muted.TLabel")
            return
        info = parse_power(result.text)

        health = info.health_percent
        if health is not None:
            self.health_gauge.set(
                min(health, 100.0),
                f"{health:.0f}%",
                warn_at=101,
                danger_at=101,
            )
        if info.cycle_count is not None:
            self.battery_grid.set("Cycle count", str(info.cycle_count))
        if info.lfcc_mah and info.design_mah:
            self.battery_grid.set(
                "Capacity",
                f"{info.lfcc_mah:.0f} mAh full charge, {info.design_mah:.0f} mAh design",
            )

    def _on_charge_limit(self, result: Result) -> None:
        if not result.ok:
            self.battery_grid.set("Charge limit", "Unavailable", style="Muted.TLabel")
            return
        _minimum, maximum = parse_charge_limit(result.text)
        self.battery_grid.set("Charge limit", f"{maximum}%" if maximum is not None else "Not set")

    def _on_thermal(self, result: Result) -> None:
        if not result.ok:
            self.thermal_grid.set("Hottest sensor", "EC unavailable", style="Muted.TLabel")
            self.thermal_note.configure(
                text="Reading temperatures needs EC access. On Windows that means running as "
                "Administrator; on Linux it means root."
                if not self.app.ec_access
                else result.text.strip()[:200]
            )
            return

        info = parse_thermal(result.text)
        hottest = info.hottest
        if hottest:
            name, value = hottest
            style = "Danger.TLabel" if value >= 85 else "Warn.TLabel" if value >= 70 else "Value.TLabel"
            self.thermal_grid.set("Hottest sensor", f"{name}  {value:.0f} C", style=style)
        if info.fans:
            self.thermal_grid.set(
                "Fans", ", ".join(f"{name} {rpm} RPM" for name, rpm in info.fans)
            )
        else:
            self.thermal_grid.set("Fans", "None reported")

        if info.throttle_soft is None and info.throttle_hard is None:
            self.thermal_grid.set("Throttling", "Not reported")
        else:
            flags = []
            if info.throttle_soft:
                flags.append("soft")
            if info.throttle_hard:
                flags.append("hard")
            self.thermal_grid.set(
                "Throttling",
                ", ".join(flags) if flags else "None",
                style="Warn.TLabel" if flags else "Value.TLabel",
            )
        self.thermal_note.configure(
            text=f"{len(info.sensors)} sensors reported by the EC. Names come from the EC firmware."
        )
