"""Pages backed by the OS rather than the EC."""

from __future__ import annotations

from tkinter import ttk

import psutil

from .. import sysinfo
from ..widgets import Gauge, KeyValueGrid, Table
from .base import Page


class SystemPage(Page):
    title = "System"
    subtitle = "Operating system and board identity"

    def build(self) -> None:
        os_card = self.stacked_card("Operating system")
        self.os_grid = KeyValueGrid(os_card.content, key_width=22)
        self.os_grid.pack(fill="x")

        board_card = self.stacked_card(
            "Board identity",
            "Read from SMBIOS via the OS, since framework_tool --info only works under UEFI",
        )
        self.board_grid = KeyValueGrid(board_card.content, key_width=22)
        self.board_grid.pack(fill="x")
        self.board_grid.set("Status", "Reading...", style="Muted.TLabel")
        self.app.run_background(sysinfo.firmware_identity, self._on_identity)

        tool_card = self.stacked_card("framework_tool")
        self.tool_grid = KeyValueGrid(
            tool_card.content, ["Executable", "Version", "Capabilities", "EC access"], key_width=22
        )
        self.tool_grid.pack(fill="x")

    def _on_identity(self, identity: dict[str, str] | None) -> None:
        if identity:
            self.board_grid.set("Status", "Read from SMBIOS")
            self.board_grid.update_many(identity)
        else:
            self.board_grid.set("Status", "No SMBIOS data available", style="Muted.TLabel")

    def refresh_fast(self) -> None:
        self.os_grid.update_many(sysinfo.system_summary())

        tool = self.app.tool
        self.tool_grid.set("Executable", str(tool.path) if tool.path else "Not found")
        self.tool_grid.set("Version", tool.version or "Unknown")
        self.tool_grid.set(
            "Capabilities",
            f"{len(tool.flags)} flags detected" if tool.flags else "Could not read --help",
        )
        self.tool_grid.set(
            "EC access",
            "Available" if self.app.ec_access else "None, EC reads will fail",
            style="Ok.TLabel" if self.app.ec_access else "Warn.TLabel",
        )


class CpuMemoryPage(Page):
    title = "CPU and memory"
    subtitle = "Live processor load and memory usage"

    def build(self) -> None:
        self._sampler = sysinfo.CpuSampler()

        summary = self.stacked_card("Processor")
        self.cpu_grid = KeyValueGrid(
            summary.content,
            ["Model", "Physical cores", "Logical threads", "Current clock", "Maximum clock", "Context switches"],
            key_width=20,
        )
        self.cpu_grid.pack(fill="x")
        self.cpu_grid.set("Model", sysinfo.system_summary().get("Processor"))
        self.cpu_grid.set("Physical cores", str(psutil.cpu_count(logical=False) or "Unknown"))
        self.cpu_grid.set("Logical threads", str(psutil.cpu_count(logical=True) or "Unknown"))

        cores_card = self.stacked_card("Per-core load")
        self._core_gauges: list[Gauge] = []
        count = psutil.cpu_count(logical=True) or 0
        columns = 2 if count > 8 else 1
        grid = ttk.Frame(cores_card.content, style="Card.TFrame")
        grid.pack(fill="x")
        for column in range(columns):
            grid.columnconfigure(column, weight=1, uniform="cores")
        for index in range(count):
            gauge = Gauge(grid, f"Core {index}", width=8)
            gauge.grid(
                row=index // columns,
                column=index % columns,
                sticky="ew",
                padx=(0, 16 if index % columns == 0 and columns > 1 else 0),
            )
            self._core_gauges.append(gauge)

        memory_card = self.stacked_card("Memory")
        self.mem_gauge = Gauge(memory_card.content, "RAM")
        self.mem_gauge.pack(fill="x")
        self.swap_gauge = Gauge(memory_card.content, "Swap")
        self.swap_gauge.pack(fill="x", pady=(0, 10))
        self.mem_grid = KeyValueGrid(memory_card.content, key_width=20)
        self.mem_grid.pack(fill="x")

    def refresh_fast(self) -> None:
        current, maximum = self._sampler.frequency()
        self.cpu_grid.set("Current clock", f"{current:,.0f} MHz" if current else "Not reported")
        self.cpu_grid.set("Maximum clock", f"{maximum:,.0f} MHz" if maximum else "Not reported")
        try:
            stats = psutil.cpu_stats()
            self.cpu_grid.set("Context switches", f"{stats.ctx_switches:,}")
        except (AttributeError, OSError):
            pass

        # strict=False on purpose: psutil can report a different core count
        # after a CPU hotplug event, and a mismatch should not raise.
        for gauge, value in zip(self._core_gauges, self._sampler.per_core(), strict=False):
            gauge.set(value)

        vm = psutil.virtual_memory()
        sm = psutil.swap_memory()
        self.mem_gauge.set(vm.percent, f"{sysinfo.human_bytes(vm.used)} / {sysinfo.human_bytes(vm.total)}")
        if sm.total:
            self.swap_gauge.set(sm.percent, f"{sysinfo.human_bytes(sm.used)} / {sysinfo.human_bytes(sm.total)}")
        else:
            self.swap_gauge.set(0, "None configured")
        self.mem_grid.update_many(sysinfo.memory_summary())


class StoragePage(Page):
    title = "Storage"
    subtitle = "Mounted volumes and disk activity"

    def build(self) -> None:
        volumes = self.stacked_card("Volumes")
        self.table = Table(
            volumes.content,
            self.palette,
            ["Device", "Mount", "Type", "Total", "Used", "Free", "Usage"],
            [150, 120, 80, 90, 90, 90, 70],
            height=9,
        )
        self.table.pack(fill="both", expand=True)
        self.track_table(self.table)

        activity = self.stacked_card("Activity since boot")
        self.io_grid = KeyValueGrid(activity.content, key_width=22)
        self.io_grid.pack(fill="x")

    def refresh_fast(self) -> None:
        self.table.set_rows(sysinfo.disk_rows())
        try:
            io = psutil.disk_io_counters()
        except (AttributeError, OSError):
            io = None
        if io:
            self.io_grid.update_many(
                {
                    "Read": f"{sysinfo.human_bytes(io.read_bytes)} in {io.read_count:,} operations",
                    "Written": f"{sysinfo.human_bytes(io.write_bytes)} in {io.write_count:,} operations",
                }
            )


class NetworkPage(Page):
    title = "Network"
    subtitle = "Interfaces, addresses and traffic"

    def build(self) -> None:
        interfaces = self.stacked_card("Interfaces")
        self.table = Table(
            interfaces.content,
            self.palette,
            ["Interface", "State", "IPv4", "Netmask", "IPv6", "MAC", "Link", "Sent / received"],
            [140, 60, 110, 110, 150, 130, 80, 150],
            height=10,
        )
        self.table.pack(fill="both", expand=True)
        self.track_table(self.table)

        totals = self.stacked_card("Totals since boot")
        self.totals_grid = KeyValueGrid(totals.content, key_width=22)
        self.totals_grid.pack(fill="x")

    def refresh_fast(self) -> None:
        self.table.set_rows(sysinfo.network_rows())
        try:
            io = psutil.net_io_counters()
        except (AttributeError, OSError):
            return
        self.totals_grid.update_many(
            {
                "Sent": f"{sysinfo.human_bytes(io.bytes_sent)} in {io.packets_sent:,} packets",
                "Received": f"{sysinfo.human_bytes(io.bytes_recv)} in {io.packets_recv:,} packets",
                "Errors": f"{io.errin:,} in, {io.errout:,} out",
                "Dropped": f"{io.dropin:,} in, {io.dropout:,} out",
            }
        )


class GraphicsPage(Page):
    title = "Graphics"
    subtitle = "Adapters reported by the OS"

    def build(self) -> None:
        self._grids: list[KeyValueGrid] = []
        self._loading = self.stacked_card("Reading adapters")
        ttk.Label(self._loading.content, text="Querying the OS...", style="Muted.TLabel").pack(anchor="w")
        self.app.run_background(sysinfo.gpu_info, self._on_gpus)

    def _on_gpus(self, gpus) -> None:
        self.remove_card(self._loading)
        gpus = gpus or []
        if not gpus:
            card = self.stacked_card("No adapter data")
            ttk.Label(
                card.content,
                text=(
                    "No graphics adapters were reported. On Windows this needs PowerShell; "
                    "on Linux it reads /sys/class/drm."
                ),
                style="Muted.TLabel",
                wraplength=560,
            ).pack(anchor="w")
            return

        for gpu in gpus:
            card = self.stacked_card(gpu.name)
            grid = KeyValueGrid(card.content, key_width=20)
            grid.pack(fill="x")
            if gpu.driver:
                grid.set("Driver", gpu.driver)
            for label, value in gpu.extra.items():
                grid.set(label, value)
            self._grids.append(grid)

        note = self.stacked_card("Note")
        ttk.Label(
            note.content,
            text=(
                "Integrated Radeon graphics share system memory, so any reported VRAM figure is "
                "the carve-out rather than dedicated memory. Live load and temperature are "
                "available on Linux through amdgpu sysfs; Windows exposes neither without a "
                "vendor library."
            ),
            style="Muted.TLabel",
            wraplength=560,
            justify="left",
        ).pack(anchor="w")

    def refresh_fast(self) -> None:
        # Windows has no live GPU fields, and re-querying costs a PowerShell
        # start, so only Linux refreshes.
        if not self._grids or not sysinfo.gpu_has_live_data():
            return
        # strict=False on purpose: an eGPU can appear or disappear between polls.
        for grid, gpu in zip(self._grids, sysinfo.gpu_info(), strict=False):
            if gpu.load:
                grid.set("Load", gpu.load)
            if gpu.temperature:
                grid.set("Temperature", gpu.temperature)
            if gpu.vram_total:
                grid.set("VRAM total", gpu.vram_total)
            if gpu.vram_used:
                grid.set("VRAM used", gpu.vram_used)
            # Power draw and core clock live in extra and were set only once.
            for key, value in gpu.extra.items():
                grid.set(key, value)
