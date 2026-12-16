"""Reusable UI building blocks."""

from __future__ import annotations

import math
import time
import tkinter as tk
from collections.abc import Iterable, Sequence
from tkinter import ttk

from . import hidpi
from .parsers import Node, parse_outline
from .theme import Palette


class ScrollFrame(ttk.Frame):
    """A vertically scrolling container.

    Tk has no native scrolling frame, so this is the usual canvas-plus-window
    arrangement with mousewheel binding scoped to the widget rather than the
    whole application.
    """

    def __init__(self, parent: tk.Misc, palette: Palette, **kwargs) -> None:
        super().__init__(parent, style="Window.TFrame", **kwargs)
        self.palette = palette

        self.canvas = tk.Canvas(
            self, bg=palette.bg, highlightthickness=0, borderwidth=0, takefocus=False
        )
        self.scrollbar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.body = ttk.Frame(self.canvas, style="Window.TFrame")

        self._window = self.canvas.create_window((0, 0), window=self.body, anchor="nw")
        self.canvas.configure(yscrollcommand=self.scrollbar.set)

        self.canvas.pack(side="left", fill="both", expand=True)
        self.scrollbar.pack(side="right", fill="y")

        self.body.bind("<Configure>", self._on_body_configure)
        self.canvas.bind("<Configure>", self._on_canvas_configure)
        self.canvas.bind("<Enter>", lambda _e: self._bind_wheel())
        self.canvas.bind("<Leave>", lambda _e: self._unbind_wheel())

    def _on_body_configure(self, _event) -> None:
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _on_canvas_configure(self, event) -> None:
        self.canvas.itemconfigure(self._window, width=event.width)

    def _bind_wheel(self) -> None:
        self.canvas.bind_all("<MouseWheel>", self._on_wheel)
        self.canvas.bind_all("<Button-4>", self._on_wheel)
        self.canvas.bind_all("<Button-5>", self._on_wheel)

    def _unbind_wheel(self) -> None:
        self.canvas.unbind_all("<MouseWheel>")
        self.canvas.unbind_all("<Button-4>")
        self.canvas.unbind_all("<Button-5>")

    def _on_wheel(self, event) -> None:
        if event.num == 4:
            delta = -1
        elif event.num == 5:
            delta = 1
        else:
            delta = -1 if event.delta > 0 else 1
        self.canvas.yview_scroll(delta, "units")

    def retheme(self, palette: Palette) -> None:
        self.palette = palette
        self.canvas.configure(bg=palette.bg)


class Card(ttk.Frame):
    """A titled panel. The border is a 1px frame behind an inset content area."""

    def __init__(self, parent: tk.Misc, palette: Palette, title: str = "", subtitle: str = "") -> None:
        self._outer = tk.Frame(parent, bg=palette.border, bd=0, highlightthickness=0)
        super().__init__(self._outer, style="Card.TFrame", padding=16)
        super().pack(fill="both", expand=True, padx=1, pady=1)
        self.palette = palette

        if title:
            header = ttk.Frame(self, style="Card.TFrame")
            header.pack(fill="x", pady=(0, 12))
            ttk.Label(header, text=title, style="CardTitle.TLabel").pack(side="left")
            if subtitle:
                ttk.Label(header, text=subtitle, style="Muted.TLabel").pack(side="right")

        self.content = ttk.Frame(self, style="Card.TFrame")
        self.content.pack(fill="both", expand=True)

    def grid_outer(self, **kwargs) -> None:
        self._outer.grid(**kwargs)

    def pack_outer(self, **kwargs) -> None:
        self._outer.pack(**kwargs)

    def destroy_outer(self) -> None:
        self._outer.destroy()

    def retheme(self, palette: Palette) -> None:
        self.palette = palette
        self._outer.configure(bg=palette.border)


class KeyValueGrid(ttk.Frame):
    """Two-column label grid with stable row identity so values can update in place."""

    def __init__(self, parent: tk.Misc, keys: Sequence[str] = (), key_width: int = 20) -> None:
        super().__init__(parent, style="Card.TFrame")
        self.columnconfigure(1, weight=1)
        self._rows: dict[str, ttk.Label] = {}
        self._key_width = key_width
        for key in keys:
            self.add(key)

    def add(self, key: str, value: str = "-") -> ttk.Label:
        if key in self._rows:
            return self._rows[key]
        row = len(self._rows)
        ttk.Label(self, text=key, style="Key.TLabel", width=self._key_width, anchor="w").grid(
            row=row, column=0, sticky="w", pady=3, padx=(0, 12)
        )
        label = ttk.Label(self, text=value, style="Value.TLabel", anchor="w", wraplength=520)
        label.grid(row=row, column=1, sticky="ew", pady=3)
        self._rows[key] = label
        return label

    def set(self, key: str, value: str | None, style: str = "Value.TLabel") -> None:
        label = self._rows.get(key) or self.add(key)
        label.configure(text=value if value not in (None, "") else "-", style=style)

    def update_many(self, values: dict[str, str]) -> None:
        for key, value in values.items():
            self.set(key, value)

    def clear(self) -> None:
        for label in self._rows.values():
            label.configure(text="-")

    def keys(self) -> Iterable[str]:
        return self._rows.keys()


class Table(ttk.Frame):
    """Treeview with a scrollbar and zebra striping."""

    def __init__(
        self,
        parent: tk.Misc,
        palette: Palette,
        columns: Sequence[str],
        widths: Sequence[int] | None = None,
        height: int = 8,
        stretch_last: bool = True,
    ) -> None:
        super().__init__(parent, style="Card.TFrame")
        self.columns = list(columns)

        self.tree = ttk.Treeview(self, columns=self.columns, show="headings", height=height)
        # Pad rather than zip-truncate: a short widths list previously meant
        # the trailing columns were never given a heading at all.
        widths = list(widths or [])
        widths += [120] * (len(self.columns) - len(widths))
        for index, (column, width) in enumerate(zip(self.columns, widths, strict=False)):
            self.tree.heading(column, text=column)
            last = index == len(self.columns) - 1
            self.tree.column(column, width=width, anchor="w", stretch=stretch_last and last)

        scrollbar = ttk.Scrollbar(self, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scrollbar.set)
        self.tree.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        self.retheme(palette)

    def retheme(self, palette: Palette) -> None:
        self.tree.tag_configure("odd", background=palette.surface_alt)
        self.tree.tag_configure("even", background=palette.surface)

    def set_rows(self, rows: Iterable[Sequence[str]]) -> None:
        selection = self.tree.selection()
        first_selected = self.tree.item(selection[0])["values"] if selection else None

        self.tree.delete(*self.tree.get_children())
        for index, row in enumerate(rows):
            item = self.tree.insert(
                "", "end", values=tuple(row), tags=("odd" if index % 2 else "even",)
            )
            if first_selected and list(row) == list(first_selected):
                self.tree.selection_set(item)


class OutlineView(ttk.Frame):
    """Renders any framework_tool output as a key/value tree.

    This is the fallback that makes the app resilient: whatever a given
    firmware or tool version prints, the structure is preserved and shown,
    even when no panel knows what the keys mean.
    """

    def __init__(self, parent: tk.Misc, palette: Palette, height: int = 14) -> None:
        super().__init__(parent, style="Card.TFrame")
        self.tree = ttk.Treeview(self, columns=("value",), show="tree headings", height=height)
        self.tree.heading("#0", text="Item")
        self.tree.heading("value", text="Value")
        self.tree.column("#0", width=320, stretch=False)
        self.tree.column("value", width=340, stretch=True)

        scrollbar = ttk.Scrollbar(self, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scrollbar.set)
        self.tree.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        self.retheme(palette)

    def retheme(self, palette: Palette) -> None:
        self.tree.tag_configure("section", foreground=palette.accent)

    def set_text(self, text: str) -> None:
        self.tree.delete(*self.tree.get_children())
        if not text.strip():
            self.tree.insert("", "end", text="No output", values=("",))
            return
        for node in parse_outline(text):
            self._insert(node, "")
        for child in self.tree.get_children():
            self.tree.item(child, open=True)

    def _insert(self, node: Node, parent: str) -> None:
        tags = ("section",) if node.children and not node.value else ()
        item = self.tree.insert(parent, "end", text=node.key, values=(node.value,), tags=tags)
        for child in node.children:
            self._insert(child, item)


class ConsoleText(ttk.Frame):
    """Read-only monospaced output pane with a bounded scrollback."""

    def __init__(self, parent: tk.Misc, palette: Palette, height: int = 14, max_lines: int = 4000) -> None:
        super().__init__(parent, style="Card.TFrame")
        self.max_lines = max_lines
        self.text = tk.Text(
            self,
            height=height,
            wrap="none",
            font=(palette.mono, 9),
            bg=palette.surface_alt,
            fg=palette.text,
            insertbackground=palette.text,
            borderwidth=0,
            highlightthickness=0,
            padx=10,
            pady=8,
        )
        yscroll = ttk.Scrollbar(self, orient="vertical", command=self.text.yview)
        xscroll = ttk.Scrollbar(self, orient="horizontal", command=self.text.xview)
        self.text.configure(yscrollcommand=yscroll.set, xscrollcommand=xscroll.set, state="disabled")

        self.text.grid(row=0, column=0, sticky="nsew")
        yscroll.grid(row=0, column=1, sticky="ns")
        xscroll.grid(row=1, column=0, sticky="ew")
        self.rowconfigure(0, weight=1)
        self.columnconfigure(0, weight=1)

    def retheme(self, palette: Palette) -> None:
        self.text.configure(
            bg=palette.surface_alt, fg=palette.text, font=(palette.mono, 9), insertbackground=palette.text
        )

    def set_text(self, content: str) -> None:
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.text.insert("1.0", content)
        self.text.configure(state="disabled")

    def append(self, content: str, autoscroll: bool = True) -> None:
        self.text.configure(state="normal")
        self.text.insert("end", content if content.endswith("\n") else content + "\n")
        line_count = int(self.text.index("end-1c").split(".")[0])
        if line_count > self.max_lines:
            self.text.delete("1.0", f"{line_count - self.max_lines}.0")
        self.text.configure(state="disabled")
        if autoscroll:
            self.text.see("end")

    def clear(self) -> None:
        self.set_text("")

    def get_text(self) -> str:
        return self.text.get("1.0", "end-1c")


class Gauge(ttk.Frame):
    """A labelled bar with a value readout, used for CPU, memory and battery."""

    def __init__(self, parent: tk.Misc, label: str, width: int = 12) -> None:
        super().__init__(parent, style="Card.TFrame")
        self.columnconfigure(1, weight=1)
        ttk.Label(self, text=label, style="Key.TLabel", width=width, anchor="w").grid(
            row=0, column=0, sticky="w", padx=(0, 10)
        )
        self.bar = ttk.Progressbar(self, maximum=100, style="Accent.Horizontal.TProgressbar")
        self.bar.grid(row=0, column=1, sticky="ew", pady=4)
        self.readout = ttk.Label(self, text="-", style="Value.TLabel", width=8, anchor="e")
        self.readout.grid(row=0, column=2, sticky="e", padx=(10, 0))

    def set(self, value: float | None, text: str | None = None, warn_at: float = 80, danger_at: float = 92) -> None:
        if value is None:
            self.bar.configure(value=0)
            self.readout.configure(text=text or "-")
            return
        value = max(0.0, min(100.0, float(value)))
        if value >= danger_at:
            style = "Danger.Horizontal.TProgressbar"
        elif value >= warn_at:
            style = "Warn.Horizontal.TProgressbar"
        else:
            style = "Accent.Horizontal.TProgressbar"
        self.bar.configure(value=value, style=style)
        self.readout.configure(text=text if text is not None else f"{value:.0f}%")


def hsep(parent: tk.Misc, pady: int = 12) -> ttk.Separator:
    sep = ttk.Separator(parent, orient="horizontal")
    sep.pack(fill="x", pady=pady)
    return sep


class LineChart(tk.Canvas):
    """Time-series line chart on a Canvas.

    Tk has no charting, and pulling in matplotlib for this would roughly
    quadruple the packaged size for a handful of line plots. This draws what
    is needed: multiple series, nice y-axis ticks, time-aware x labels and a
    crosshair readout.

    Series are (label, colour, points) where points are (unix seconds, value).
    """

    PAD_LEFT = 58
    PAD_RIGHT = 14
    PAD_TOP = 14
    PAD_BOTTOM = 30
    LEGEND_HEIGHT = 22

    def __init__(
        self,
        parent: tk.Misc,
        palette: Palette,
        height: int = 220,
        y_label: str = "",
        y_min: float | None = None,
        y_max: float | None = None,
        x_mode: str = "time",
        x_label: str = "",
    ) -> None:
        super().__init__(
            parent,
            height=hidpi.px(height),
            highlightthickness=0,
            borderwidth=0,
            bg=palette.surface,
        )
        self.palette = palette
        self.y_label = y_label
        self.forced_min = y_min
        self.forced_max = y_max
        # "time" formats the x axis as clock or calendar values; "numeric" is
        # for plots where x is a quantity, such as a fan curve against
        # temperature.
        self.x_mode = x_mode
        self.x_label = x_label
        self._series: list[tuple[str, str, list[tuple[float, float]]]] = []
        self._plot_box = (0, 0, 0, 0)
        self._range = (0.0, 1.0, 0.0, 1.0)  # t0, t1, v0, v1
        self._empty_message = "No data recorded yet"

        self.bind("<Configure>", lambda _e: self.redraw())
        self.bind("<Motion>", self._on_motion)
        self.bind("<Leave>", lambda _e: self.delete("crosshair"))

    def retheme(self, palette: Palette) -> None:
        self.palette = palette
        self.configure(bg=palette.surface)
        self.redraw()

    def set_series(
        self,
        series: list[tuple[str, str, list[tuple[float, float]]]],
        empty_message: str | None = None,
    ) -> None:
        self._series = series
        if empty_message:
            self._empty_message = empty_message
        self.redraw()

    # -- drawing

    def redraw(self) -> None:
        self.delete("all")
        width = self.winfo_width()
        height = self.winfo_height()
        if width < 50 or height < 50:
            return

        populated = [s for s in self._series if s[2]]
        if not populated:
            self.create_text(
                width // 2,
                height // 2,
                text=self._empty_message,
                fill=self.palette.text_muted,
                font=(self.palette.font, 9),
            )
            return

        left = hidpi.px(self.PAD_LEFT)
        right = width - hidpi.px(self.PAD_RIGHT)
        top = hidpi.px(self.PAD_TOP)
        legend = hidpi.px(self.LEGEND_HEIGHT) if len(populated) > 1 else 0
        bottom = height - hidpi.px(self.PAD_BOTTOM) - legend
        if right <= left or bottom <= top:
            return
        self._plot_box = (left, top, right, bottom)

        times = [t for _l, _c, pts in populated for t, _v in pts]
        values = [v for _l, _c, pts in populated for _t, v in pts]
        t0, t1 = min(times), max(times)
        if t1 - t0 < 1:
            t1 = t0 + 1

        v0 = self.forced_min if self.forced_min is not None else min(values)
        v1 = self.forced_max if self.forced_max is not None else max(values)
        if self.forced_min is None and self.forced_max is None:
            # A flat line at the top of the box reads as an error. Pad it out.
            span = v1 - v0
            headroom = span * 0.12 if span > 0 else max(abs(v1) * 0.05, 1.0)
            v0, v1 = v0 - headroom, v1 + headroom
        if v1 - v0 < 1e-9:
            v0, v1 = v0 - 1, v1 + 1
        self._range = (t0, t1, v0, v1)

        self._draw_grid(left, top, right, bottom, v0, v1, t0, t1)

        for _label, colour, points in populated:
            self._draw_series(points, colour)

        if legend:
            self._draw_legend(left, bottom + hidpi.px(self.PAD_BOTTOM), populated)

    def _nice_ticks(self, low: float, high: float, target: int = 5) -> list[float]:
        """Axis ticks on 1, 2, 2.5 or 5 times a power of ten."""
        span = high - low
        if span <= 0:
            return [low]
        raw = span / target
        magnitude = 10 ** math.floor(math.log10(raw))
        for multiple in (1, 2, 2.5, 5, 10):
            step = magnitude * multiple
            if raw <= step:
                break
        first = math.ceil(low / step) * step
        ticks = []
        value = first
        while value <= high + step * 0.001:
            ticks.append(round(value, 10))
            value += step
        return ticks

    def _y_to_pixel(self, value: float) -> float:
        _t0, _t1, v0, v1 = self._range
        _left, top, _right, bottom = self._plot_box
        return bottom - (value - v0) / (v1 - v0) * (bottom - top)

    def _t_to_pixel(self, when: float) -> float:
        t0, t1, _v0, _v1 = self._range
        left, _top, right, _bottom = self._plot_box
        return left + (when - t0) / (t1 - t0) * (right - left)

    def _draw_grid(self, left, top, right, bottom, v0, v1, t0, t1) -> None:
        font = (self.palette.font, 8)
        ticks = self._nice_ticks(v0, v1)
        # Decimal places must follow the gap between ticks, not the magnitude
        # of the values. Battery health spans a fraction of a percent, so
        # rounding to whole numbers printed the same label three times over.
        step = abs(ticks[1] - ticks[0]) if len(ticks) > 1 else abs(v1 - v0)
        if step >= 10:
            decimals = 0
        elif step >= 1:
            decimals = 0 if float(step).is_integer() else 1
        elif step >= 0.1:
            decimals = 1
        elif step >= 0.01:
            decimals = 2
        else:
            decimals = 3

        for tick in ticks:
            y = self._y_to_pixel(tick)
            if not top - 1 <= y <= bottom + 1:
                continue
            self.create_line(left, y, right, y, fill=self.palette.border, width=1)
            text = f"{tick:,.{decimals}f}"
            self.create_text(
                left - hidpi.px(6), y, text=text, anchor="e",
                fill=self.palette.text_muted, font=font,
            )

        if self.y_label:
            self.create_text(
                left - hidpi.px(6), top - hidpi.px(4), text=self.y_label, anchor="se",
                fill=self.palette.text_muted, font=(self.palette.font, 8),
            )

        fmt = "%H:%M" if (t1 - t0) / 3600 <= 36 else "%d %b"
        for index in range(5):
            when = t0 + (t1 - t0) * index / 4
            x = self._t_to_pixel(when)
            self.create_line(x, top, x, bottom, fill=self.palette.border, width=1)
            anchor = "w" if index == 0 else "e" if index == 4 else "center"
            label = (
                time.strftime(fmt, time.localtime(when))
                if self.x_mode == "time"
                else f"{when:,.0f}"
            )
            self.create_text(
                x, bottom + hidpi.px(12), text=label,
                anchor=anchor, fill=self.palette.text_muted, font=font,
            )

        if self.x_label:
            self.create_text(
                right, bottom + hidpi.px(12), text=self.x_label, anchor="e",
                fill=self.palette.text_muted, font=font,
            )

        self.create_line(left, bottom, right, bottom, fill=self.palette.text_muted, width=1)

    def _draw_series(self, points: list[tuple[float, float]], colour: str) -> None:
        coords: list[float] = []
        for when, value in points:
            coords.extend((self._t_to_pixel(when), self._y_to_pixel(value)))
        if len(coords) >= 4:
            self.create_line(*coords, fill=colour, width=hidpi.px(2), smooth=False, capstyle="round")
        elif len(coords) == 2:
            self.create_oval(
                coords[0] - 2, coords[1] - 2, coords[0] + 2, coords[1] + 2,
                fill=colour, outline=colour,
            )

    def _draw_legend(self, left: int, y: int, series) -> None:
        x = left
        for label, colour, _points in series:
            self.create_line(x, y, x + hidpi.px(16), y, fill=colour, width=hidpi.px(2))
            text = self.create_text(
                x + hidpi.px(21), y, text=label, anchor="w",
                fill=self.palette.text_muted, font=(self.palette.font, 8),
            )
            x = self.bbox(text)[2] + hidpi.px(16)

    # -- crosshair

    def _on_motion(self, event) -> None:
        self.delete("crosshair")
        left, top, right, bottom = self._plot_box
        if not (left <= event.x <= right and top <= event.y <= bottom):
            return
        populated = [s for s in self._series if s[2]]
        if not populated:
            return

        t0, t1, _v0, _v1 = self._range
        when = t0 + (event.x - left) / (right - left) * (t1 - t0)

        self.create_line(
            event.x, top, event.x, bottom, fill=self.palette.text_muted,
            width=1, dash=(2, 3), tags="crosshair",
        )

        if self.x_mode == "time":
            lines = [time.strftime("%d %b %H:%M", time.localtime(when))]
        else:
            lines = [f"{when:,.0f}{(' ' + self.x_label) if self.x_label else ''}"]
        for label, _colour, points in populated:
            # Nearest sample rather than interpolated: these are discrete
            # readings and inventing a value between them would be a lie.
            nearest = min(points, key=lambda p: abs(p[0] - when))
            value = nearest[1]
            span = self._range[3] - self._range[2]
            places = 0 if span >= 50 else 1 if span >= 5 else 2
            text = f"{value:,.{places}f}"
            lines.append(f"{label}: {text}" if len(populated) > 1 else text)

        label_text = "\n".join(lines)
        anchor_x = event.x + hidpi.px(10)
        anchor = "nw"
        item = self.create_text(
            anchor_x, top + hidpi.px(4), text=label_text, anchor=anchor,
            fill=self.palette.text, font=(self.palette.mono, 8), tags="crosshair",
        )
        box = self.bbox(item)
        if box and box[2] > right:
            self.coords(item, event.x - hidpi.px(10), top + hidpi.px(4))
            self.itemconfigure(item, anchor="ne")
            box = self.bbox(item)
        if box:
            pad = hidpi.px(4)
            backdrop = self.create_rectangle(
                box[0] - pad, box[1] - pad, box[2] + pad, box[3] + pad,
                fill=self.palette.surface, outline=self.palette.border, tags="crosshair",
            )
            self.tag_lower(backdrop, item)


def series_colours(palette: Palette) -> list[str]:
    """Distinguishable series colours that still sit inside the palette."""
    return [
        palette.accent,
        palette.ok,
        palette.warn,
        palette.danger,
        palette.text_muted,
        "#6C8EBF",
        "#9673A6",
        "#B5739D",
    ]
