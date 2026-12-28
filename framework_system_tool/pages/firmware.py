"""Firmware inventory and connected hardware."""

from __future__ import annotations

from tkinter import ttk

from ..fwtool import BOARD_ONLY_QUERIES, Result, query_applies
from ..parsers import parse_versions, summarise_error_output
from ..widgets import KeyValueGrid, OutlineView
from .base import Page


class FirmwarePage(Page):
    title = "Firmware"
    subtitle = "Versions reported by the mainboard and its subsystems"
    # Versions do not change while the app runs, and --versions can hold the
    # EC for 40 seconds. Read once; F5 reads again.
    slow_every = None

    def build(self) -> None:
        summary = self.stacked_card("Summary")
        self.summary_grid = KeyValueGrid(
            summary.content,
            ["Mainboard", "Revision", "BIOS", "BIOS released", "EC build", "EC image", "Tool version"],
            key_width=20,
        )
        self.summary_grid.pack(fill="x")

        detail = self.stacked_card(
            "Everything reported",
            "framework_tool --versions",
        )
        self.versions_view = OutlineView(detail.content, self.palette, height=18)
        self.versions_view.pack(fill="both", expand=True)
        self.track_table(self.versions_view)
        ttk.Label(
            detail.content,
            text=(
                "Retimer, touchpad, touchscreen, camera and expansion card entries appear here "
                "when the hardware is present. Reading some of them needs elevation."
            ),
            style="Muted.TLabel",
            wraplength=560,
            justify="left",
        ).pack(anchor="w", pady=(10, 0))

        if self.supports("esrt"):
            esrt = self.stacked_card(
                "UEFI ESRT",
                "Capsule update state. Not available on Windows.",
            )
            self.esrt_view = OutlineView(esrt.content, self.palette, height=12)
            self.esrt_view.pack(fill="both", expand=True)
            self.track_table(self.esrt_view)
        else:
            self.esrt_view = None

    def refresh_slow(self) -> None:
        self.summary_grid.set("Tool version", self.app.tool.version or "Unknown")
        self.submit("firmware:versions", ["--versions"], self._on_versions, timeout=45)
        if self.esrt_view is not None:
            self.submit("firmware:esrt", ["--esrt"], self._on_esrt)

    def _on_versions(self, result: Result) -> None:
        self.versions_view.set_text(result.text)
        if not result.ok:
            self._slow_at = None  # try again on the next slow tick
            self.summary_grid.set("BIOS", self.app.explain_failure(result), style="Muted.TLabel")
            return
        info = parse_versions(result.text)
        self.summary_grid.update_many(
            {
                key: value
                for key, value in {
                    "Mainboard": info.board_type,
                    "Revision": info.board_revision,
                    "BIOS": info.bios_version,
                    "BIOS released": info.bios_date,
                    "EC build": info.ec_build,
                    "EC image": info.ec_image,
                }.items()
                if value
            }
        )

    def _on_esrt(self, result: Result) -> None:
        if self.esrt_view is not None:
            self.esrt_view.set_text(
                result.text if result.ok else "ESRT is not readable on this platform."
            )


class PortsPage(Page):
    title = "Ports and modules"
    subtitle = "USB-C negotiation, expansion cards and the input deck"
    # Eight EC queries per refresh. Once a minute is plenty; F5 for now.
    slow_every = 60

    QUERIES = [
        ("USB-C ports", "pdports", ["--pdports"], "Negotiated contract per port"),
        ("PD controllers", "pd-info", ["--pd-info"], "Firmware state of the CCG controllers"),
        ("DisplayPort and HDMI cards", "dp-hdmi-info", ["--dp-hdmi-info"], ""),
        ("Audio card", "audio-card-info", ["--audio-card-info"], "Needs elevation"),
        ("Input deck", "inputdeck", ["--inputdeck"], "Touchpad and daughterboard presence"),
        ("Expansion bay", "expansion-bay", ["--expansion-bay"], "Laptop 16 only"),
        ("Stylus battery", "stylus-battery", ["--stylus-battery"], "USI 2.0 stylus, Laptop 12 only"),
        ("Intrusion switches", "intrusion", ["--intrusion"], "Chassis open detection"),
    ]

    # Read only when asked: with no stylus paired the EC can take the
    # wrapper's full 30 s to answer, holding up every other query.
    ON_DEMAND = {"stylus-battery"}

    def build(self) -> None:
        self._views: dict[str, OutlineView] = {}
        self._args: dict[str, list[str]] = {}
        self._card_for: dict = {}

        for title, flag, args, note in self.QUERIES:
            if not self.supports(flag):
                continue
            card = self.stacked_card(title, note)
            self._card_for[flag] = card
            if flag in self.ON_DEMAND:
                row = ttk.Frame(card.content, style="Card.TFrame")
                row.pack(fill="x", pady=(0, 8))
                ttk.Button(row, text="Read", command=lambda f=flag: self._read(f)).pack(side="left")
                ttk.Label(
                    row, text="Can take up to 30 seconds with no stylus paired.", style="Muted.TLabel"
                ).pack(side="left", padx=(10, 0))
            view = OutlineView(card.content, self.palette, height=9)
            view.pack(fill="both", expand=True)
            self.track_table(view)
            self._views[flag] = view
            self._args[flag] = args

        if not self._views:
            card = self.stacked_card("Nothing available")
            ttk.Label(
                card.content,
                text="This build of framework_tool does not offer any of the port or module queries.",
                style="Muted.TLabel",
                wraplength=560,
            ).pack(anchor="w")

    def _apply_board(self) -> None:
        size = self.app.board_size
        if size is None:
            return
        for flag in BOARD_ONLY_QUERIES:
            if flag in self._views and not query_applies(flag, size):
                view = self._views.pop(flag)
                if view in self._tables:
                    self._tables.remove(view)
                self.remove_card(self._card_for.pop(flag))

    def refresh_slow(self) -> None:
        self._apply_board()
        for flag in self._views:
            if flag not in self.ON_DEMAND:
                self._read(flag)

    def _read(self, flag: str) -> None:
        view = self._views.get(flag)
        if view is None:
            return
        self.submit(f"ports:{flag}", self._args[flag], lambda result, v=view: self._show(v, result))

    def _show(self, view: OutlineView, result: Result) -> None:
        # "[ERROR] No ... detected" or empty output mean nothing is plugged
        # in; InvalidCommand means this EC does not offer the query.
        summary = summarise_error_output(result.stdout) if result.returncode == 0 and not result.error else None
        if summary is not None:
            view.set_text(summary[0])
        elif result.ok:
            view.set_text(result.text)
        else:
            view.set_text(self.app.explain_failure(result))
