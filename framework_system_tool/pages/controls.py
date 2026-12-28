"""Everything that changes hardware behaviour, other than power and fans."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from ..fwtool import Result
from ..parsers import find, flatten, parse_outline, parse_privacy, percent, privacy_engaged
from ..widgets import KeyValueGrid
from .base import Page

FP_LEVELS = ["auto", "high", "medium", "low", "ultra-low"]
TABLET_MODES = ["auto", "tablet", "laptop"]
INPUTDECK_MODES = ["auto", "on", "off", "reset"]


class ControlsPage(Page):
    title = "Controls"
    subtitle = "Backlight, indicators and input hardware"

    def build(self) -> None:
        self._status_labels: dict[str, ttk.Label] = {}

        # Privacy switches, read only.
        if self.supports("privacy"):
            privacy = self.stacked_card(
                "Privacy switches",
                "Physical cutoffs, not software mutes",
            )
            self.privacy_grid = KeyValueGrid(privacy.content, ["Camera", "Microphone"], key_width=16)
            self.privacy_grid.pack(fill="x")
            ttk.Label(
                privacy.content,
                text="These are hardware switches on the top bezel. Nothing in software can override them.",
                style="Muted.TLabel",
                wraplength=560,
            ).pack(anchor="w", pady=(10, 0))
        else:
            self.privacy_grid = None

        # Keyboard backlight
        if self.supports("kblight"):
            kb = self.stacked_card("Keyboard backlight")
            row = ttk.Frame(kb.content, style="Card.TFrame")
            row.pack(fill="x")
            self.kb_var = tk.IntVar(value=0)
            ttk.Scale(
                row, from_=0, to=100, orient="horizontal", variable=self.kb_var,
                command=lambda v: self.kb_label.configure(text=f"{int(float(v))}%"),
            ).pack(side="left", fill="x", expand=True)
            self.kb_label = ttk.Label(row, text="0%", style="Value.TLabel", width=6, anchor="e")
            self.kb_label.pack(side="left", padx=10)
            ttk.Button(row, text="Apply", style="Accent.TButton", command=self._set_kblight).pack(side="left")

            presets = ttk.Frame(kb.content, style="Card.TFrame")
            presets.pack(fill="x", pady=(10, 0))
            for label, value in (("Off", 0), ("Low", 20), ("Medium", 50), ("Full", 100)):
                ttk.Button(presets, text=label, command=lambda v=value: self._set_kblight(v)).pack(
                    side="left", padx=(0, 8)
                )
            self._status_labels["kblight"] = self._status(kb.content)
        else:
            self.kb_var = None

        # Fingerprint / power button LED
        if self.supports("fp-brightness") or self.supports("fp-led-level"):
            fp = self.stacked_card(
                "Power button LED",
                "The fingerprint reader ring",
            )
            # "Requested" is added only if the EC reports it; 0.6.7 on a 13 does not.
            self.fp_grid = KeyValueGrid(fp.content, ["Brightness"], key_width=16)
            self.fp_grid.pack(fill="x", pady=(0, 12))

            if self.supports("fp-led-level"):
                level_row = ttk.Frame(fp.content, style="Card.TFrame")
                level_row.pack(fill="x", pady=(0, 10))
                ttk.Label(level_row, text="Level", style="Key.TLabel", width=14, anchor="w").pack(side="left")
                self.fp_level = ttk.Combobox(
                    level_row, values=FP_LEVELS, state="readonly", width=12
                )
                self.fp_level.set("auto")
                self.fp_level.pack(side="left", padx=(0, 10))
                ttk.Button(level_row, text="Set level", command=self._set_fp_level).pack(side="left")

            if self.supports("fp-brightness"):
                pct_row = ttk.Frame(fp.content, style="Card.TFrame")
                pct_row.pack(fill="x")
                self.fp_pct_row = pct_row
                # Shown instead of the slider once the EC refuses a percentage.
                self.fp_pct_note = ttk.Label(
                    fp.content,
                    text="This EC does not accept a brightness percentage. Use the level above.",
                    style="Muted.TLabel",
                )
                ttk.Label(pct_row, text="Brightness", style="Key.TLabel", width=14, anchor="w").pack(side="left")
                self.fp_var = tk.IntVar(value=50)
                ttk.Scale(
                    pct_row, from_=0, to=100, orient="horizontal", variable=self.fp_var,
                    command=lambda v: self.fp_label.configure(text=f"{int(float(v))}%"),
                ).pack(side="left", fill="x", expand=True)
                self.fp_label = ttk.Label(pct_row, text="50%", style="Value.TLabel", width=6, anchor="e")
                self.fp_label.pack(side="left", padx=10)
                ttk.Button(pct_row, text="Apply", command=self._set_fp_brightness).pack(side="left")
            else:
                self.fp_var = None

            self._status_labels["fp"] = self._status(fp.content)
        else:
            self.fp_grid = None
            self.fp_var = None

        # Input hardware
        input_flags = [f for f in ("tablet-mode", "touchscreen-enable", "inputdeck-mode") if self.supports(f)]
        if input_flags:
            inputs = self.stacked_card("Input hardware")
            self._inputs_card = inputs
            # Rows that only exist on one board, hidden once the board is known.
            self._board_rows: list[tuple[ttk.Frame, int]] = []

            if "tablet-mode" in input_flags:
                box = ttk.Frame(inputs.content, style="Card.TFrame")
                box.pack(fill="x")
                self._board_rows.append((box, 12))
                row = ttk.Frame(box, style="Card.TFrame")
                row.pack(fill="x", pady=(0, 10))
                ttk.Label(row, text="Tablet mode", style="Key.TLabel", width=16, anchor="w").pack(side="left")
                self.tablet_mode = ttk.Combobox(row, values=TABLET_MODES, state="readonly", width=12)
                self.tablet_mode.set("auto")
                self.tablet_mode.pack(side="left", padx=(0, 10))
                ttk.Button(
                    row, text="Apply",
                    command=lambda: self._simple_command(
                        ["--tablet-mode", self.tablet_mode.get()],
                        f"Tablet mode set to {self.tablet_mode.get()}.",
                        "inputs",
                    ),
                ).pack(side="left")
                ttk.Label(
                    box,
                    text="Overrides the hall sensor and accelerometer rather than following them.",
                    style="Muted.TLabel",
                ).pack(anchor="w", pady=(0, 10))

            if "touchscreen-enable" in input_flags:
                box = ttk.Frame(inputs.content, style="Card.TFrame")
                box.pack(fill="x")
                self._board_rows.append((box, 12))
                row = ttk.Frame(box, style="Card.TFrame")
                row.pack(fill="x", pady=(0, 10))
                ttk.Label(row, text="Touchscreen", style="Key.TLabel", width=16, anchor="w").pack(side="left")
                ttk.Button(
                    row, text="Enable",
                    command=lambda: self._simple_command(
                        ["--touchscreen-enable", "true"], "Touchscreen enabled.", "inputs"
                    ),
                ).pack(side="left", padx=(0, 8))
                ttk.Button(
                    row, text="Disable",
                    command=lambda: self._simple_command(
                        ["--touchscreen-enable", "false"], "Touchscreen disabled.", "inputs"
                    ),
                ).pack(side="left")

            if "inputdeck-mode" in input_flags:
                self._has_inputdeck_mode = True
                row = ttk.Frame(inputs.content, style="Card.TFrame")
                row.pack(fill="x")
                ttk.Label(row, text="Input deck power", style="Key.TLabel", width=16, anchor="w").pack(side="left")
                self.deck_mode = ttk.Combobox(row, values=INPUTDECK_MODES, state="readonly", width=12)
                self.deck_mode.set("auto")
                self.deck_mode.pack(side="left", padx=(0, 10))
                ttk.Button(
                    row, text="Apply",
                    command=lambda: self._simple_command(
                        ["--inputdeck-mode", self.deck_mode.get()],
                        f"Input deck set to {self.deck_mode.get()}.",
                        "inputs",
                    ),
                ).pack(side="left")
                ttk.Label(
                    inputs.content,
                    text=(
                        "Anything other than auto stops the EC detecting whether the deck is fitted. "
                        "Set it back to auto when you are done."
                    ),
                    style="Muted.TLabel",
                    wraplength=560,
                ).pack(anchor="w", pady=(10, 0))

            self._status_labels["inputs"] = self._status(inputs.content)

        # Ambient sensors
        if self.supports("sensors"):
            sensors = self.stacked_card("Sensors", "Ambient light and lid angle")
            self.sensor_grid = KeyValueGrid(sensors.content, key_width=16)
            self.sensor_grid.pack(fill="x")
        else:
            self.sensor_grid = None

        if not self._status_labels and self.privacy_grid is None:
            card = self.stacked_card("Nothing available")
            ttk.Label(
                card.content,
                text="This build of framework_tool does not offer any of the hardware controls.",
                style="Muted.TLabel",
                wraplength=560,
            ).pack(anchor="w")

    def _status(self, parent: tk.Misc) -> ttk.Label:
        label = ttk.Label(parent, text="", style="Muted.TLabel", wraplength=560)
        label.pack(anchor="w", pady=(10, 0))
        return label

    # -- reads

    _inputs_card = None
    _board_rows: list = []
    _has_inputdeck_mode = False

    def _apply_board(self) -> None:
        """Hide tablet mode and touchscreen, which only a Laptop 12 has."""
        size = self.app.board_size
        if size is None or not self._board_rows:
            return
        for box, board in self._board_rows:
            if board != size:
                box.pack_forget()
        self._board_rows = [(b, n) for b, n in self._board_rows if n == size]
        if self._inputs_card is not None and not self._board_rows and not self._has_inputdeck_mode:
            self.remove_card(self._inputs_card)
            self._inputs_card = None

    def refresh_slow(self) -> None:
        self._apply_board()
        if self.privacy_grid is not None:
            self.submit("controls:privacy", ["--privacy"], self._on_privacy)
        if self.kb_var is not None:
            self.submit("controls:kblight", ["--kblight"], self._on_kblight)
        if self.fp_grid is not None and self.supports("fp-brightness"):
            self.submit("controls:fp", ["--fp-brightness"], self._on_fp)
        if self.sensor_grid is not None:
            self.submit("controls:sensors", ["--sensors"], self._on_sensors)

    def _on_privacy(self, result: Result) -> None:
        if not result.ok:
            self.privacy_grid.set("Camera", self.app.explain_failure(result), style="Muted.TLabel")
            self.privacy_grid.set("Microphone", "")
            return
        camera, mic = parse_privacy(result.text)
        for key, value in (("Camera", camera), ("Microphone", mic)):
            if value is None:
                self.privacy_grid.set(key, "Not reported", style="Muted.TLabel")
                continue
            engaged = privacy_engaged(value)
            if engaged is None:
                self.privacy_grid.set(key, value.capitalize())
            elif engaged:
                self.privacy_grid.set(key, "Cut off by the privacy switch", style="Warn.TLabel")
            else:
                self.privacy_grid.set(key, "Available", style="Ok.TLabel")

    def _on_kblight(self, result: Result) -> None:
        if not result.ok:
            self._status_labels["kblight"].configure(text=self.app.explain_failure(result))
            return
        value = percent(result.text)
        if value is not None:
            self.kb_var.set(value)
            self.kb_label.configure(text=f"{value}%")
            self._status_labels["kblight"].configure(text=f"Currently {value}%.")

    def _on_fp(self, result: Result) -> None:
        if not result.ok:
            self._status_labels["fp"].configure(text=self.app.explain_failure(result))
            return
        flat = flatten(parse_outline(result.text))
        requested = find(flat, "Requested")
        brightness = find(flat, "Brightness")
        if requested:
            self.fp_grid.set("Requested", requested)
        self.fp_grid.set("Brightness", brightness)
        value = percent(brightness)
        if value is not None and self.fp_var is not None:
            self.fp_var.set(value)
            self.fp_label.configure(text=f"{value}%")

    def _on_sensors(self, result: Result) -> None:
        if not result.ok:
            self.sensor_grid.set("Status", self.app.explain_failure(result), style="Muted.TLabel")
            return
        flat = flatten(parse_outline(result.text))
        if not flat:
            self.sensor_grid.set("Status", "No sensor data returned", style="Muted.TLabel")
            return
        for key, value in flat.items():
            self.sensor_grid.set(key.title(), value or "-")

    # -- writes

    def _set_kblight(self, value: int | None = None) -> None:
        target = int(value if value is not None else self.kb_var.get())
        self.kb_var.set(target)
        self.kb_label.configure(text=f"{target}%")
        self._simple_command(["--kblight", str(target)], f"Backlight set to {target}%.", "kblight", confirm=False)
        self.submit("controls:kblight", ["--kblight"], self._on_kblight)

    def _set_fp_brightness(self) -> None:
        target = int(self.fp_var.get())
        self._simple_command(
            ["--fp-brightness", str(target)], f"LED brightness set to {target}%.", "fp", confirm=False,
            on_result=self._after_fp_percent,
        )

    def _after_fp_percent(self, result: Result) -> None:
        # Some ECs (the Laptop 13 AMD on BIOS 03.20) answer a percentage with
        # InvalidVersion and only take --fp-led-level. Offer what works.
        if "InvalidVersion" in (result.ec_error or ""):
            self.fp_pct_row.pack_forget()
            self.fp_pct_note.pack(anchor="w", before=self._status_labels["fp"])

    def _set_fp_level(self) -> None:
        level = self.fp_level.get()
        self._simple_command(["--fp-led-level", level], f"LED level set to {level}.", "fp", confirm=False)

    def _simple_command(
        self, args: list[str], success: str, status_key: str, confirm: bool = True, on_result=None
    ) -> None:
        label = self._status_labels.get(status_key)
        if confirm and not self.app.confirm_write(f"Run framework_tool {' '.join(args)}?"):
            return
        if label is not None:
            label.configure(text="Applying...")

        def done(result: Result) -> None:
            if label is not None:
                label.configure(text=success if result.ok else self.app.explain_failure(result))
            if on_result is not None:
                on_result(result)
            if status_key == "fp" and self.supports("fp-brightness"):
                self.submit("controls:fp", ["--fp-brightness"], self._on_fp)

        self.submit(f"controls:{'-'.join(args)}", args, done)
