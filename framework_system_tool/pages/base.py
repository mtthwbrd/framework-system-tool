"""Base class for every navigation page."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable, Iterable
from tkinter import ttk
from typing import TYPE_CHECKING

from ..fwtool import Result
from ..theme import Palette
from ..widgets import Card, ScrollFrame

if TYPE_CHECKING:  # pragma: no cover
    from ..app import Application


class Page(ttk.Frame):
    """One screen in the sidebar.

    `requires` names framework_tool flags the page needs. If the installed
    tool does not advertise them, the page is still reachable but says so
    rather than failing when a button is pressed.
    """

    title: str = "Page"
    subtitle: str = ""
    requires: tuple[str, ...] = ()
    needs_elevation: bool = False

    def __init__(self, parent: tk.Misc, app: Application) -> None:
        super().__init__(parent, style="Window.TFrame")
        self.app = app
        self.palette: Palette = app.palette
        self._cards: list[Card] = []
        self._tables: list = []
        self._built = False
        self._visible = False

        self.scroller = ScrollFrame(self, app.palette)
        self.scroller.pack(fill="both", expand=True)
        self.body = self.scroller.body

        header = ttk.Frame(self.body, style="Window.TFrame")
        header.pack(fill="x", padx=20, pady=(18, 4))
        ttk.Label(header, text=self.title, style="WindowHeading.TLabel").pack(anchor="w")
        if self.subtitle:
            ttk.Label(header, text=self.subtitle, style="WindowMuted.TLabel").pack(anchor="w", pady=(2, 0))
        self._header = header

        self.content = ttk.Frame(self.body, style="Window.TFrame")
        self.content.pack(fill="both", expand=True, padx=20, pady=(8, 24))

    # -- construction

    def ensure_built(self) -> None:
        if not self._built:
            self.build()
            self._built = True

    def build(self) -> None:  # pragma: no cover - overridden
        raise NotImplementedError

    def card(self, title: str = "", subtitle: str = "", parent: tk.Misc | None = None) -> Card:
        card = Card(parent or self.content, self.palette, title, subtitle)
        self._cards.append(card)
        return card

    def stacked_card(self, title: str = "", subtitle: str = "") -> Card:
        card = self.card(title, subtitle)
        card.pack_outer(fill="x", pady=(0, 14))
        return card

    def remove_card(self, card: Card) -> None:
        """Destroy a card and stop re-theming it."""
        if card in self._cards:
            self._cards.remove(card)
        card.destroy_outer()

    def track_table(self, table) -> None:
        self._tables.append(table)

    # -- lifecycle

    def on_show(self) -> None:
        self._visible = True
        self.refresh_fast()
        self.refresh_slow()

    def on_hide(self) -> None:
        self._visible = False

    @property
    def visible(self) -> bool:
        return self._visible

    def refresh_fast(self) -> None:
        """Cheap in-process telemetry. Runs on the fast timer while visible."""

    def refresh_slow(self) -> None:
        """framework_tool calls. Runs on the slow timer while visible."""

    def retheme(self, palette: Palette) -> None:
        self.palette = palette
        self.scroller.retheme(palette)
        for card in self._cards:
            card.retheme(palette)
        for table in self._tables:
            if hasattr(table, "retheme"):
                table.retheme(palette)

    # -- convenience

    def submit(
        self,
        key: str,
        args: Iterable[str],
        callback: Callable[[Result], None],
        timeout: float = 25.0,
        priority: int | None = None,
    ) -> bool:
        return self.app.submit(key, args, callback, timeout, priority)

    def supports(self, *flags: str) -> bool:
        return self.app.tool.supports(*flags)

    def unavailable_note(self, parent: tk.Misc, flags: Iterable[str]) -> ttk.Label:
        names = ", ".join(f"--{f}" for f in flags)
        return ttk.Label(
            parent,
            text=f"This installation of framework_tool does not offer {names}.",
            style="Muted.TLabel",
            wraplength=560,
        )
