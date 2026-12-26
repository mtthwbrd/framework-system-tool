"""Raw command runner, activity log and settings."""

from __future__ import annotations

import platform
import shlex
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from .. import __app_name__, hidpi, theme
from .. import config as config_module
from ..compat import IS_WINDOWS
from ..fwtool import PRIVILEGED_WRAPPER, Result, forbidden_flag
from ..widgets import ConsoleText, KeyValueGrid
from .base import Page

SUGGESTIONS = [
    "--versions",
    "--power -vv",
    "--thermal",
    "--thermalget",
    "--pdports",
    "--pd-info",
    "--inputdeck",
    "--intrusion",
    "--privacy",
    "--sensors",
    "--get-gpio",
    "--esrt",
    "--features",
]


# Settings > Privileges. "" in the config means automatic.
HELPER_CHOICES = {"automatic": "", "pkexec": "pkexec", "sudo": "sudo", "none": "none"}
HELPER_LABELS = {v: k for k, v in HELPER_CHOICES.items()}
ROUTE_LABELS = {
    "root": "Root",
    "administrator": "Administrator",
    "pkexec": "Standard user, EC through pkexec",
    "sudo": "Standard user, EC through sudo",
}


class AdvancedPage(Page):
    title = "Advanced"
    subtitle = "Run framework_tool directly and read the activity log"

    def build(self) -> None:
        runner = self.stacked_card("Command runner")
        ttk.Label(
            runner.content,
            text=(
                "Arguments are passed straight through to framework_tool. Flashing, EC dumps, "
                "PD controller resets and key remapping are blocked outright: none of them "
                "belong behind a button, and a failed flash leaves the machine unbootable."
            ),
            style="Muted.TLabel",
            wraplength=580,
            justify="left",
        ).pack(anchor="w", pady=(0, 12))

        entry_row = ttk.Frame(runner.content, style="Card.TFrame")
        entry_row.pack(fill="x")
        self.command = ttk.Combobox(entry_row, values=SUGGESTIONS, width=48)
        self.command.set("--versions")
        self.command.pack(side="left", fill="x", expand=True, padx=(0, 10))
        self.run_button = ttk.Button(entry_row, text="Run", style="Accent.TButton", command=self._run)
        self.run_button.pack(side="left")
        self.command.bind("<Return>", lambda _e: self._run())

        self.run_status = ttk.Label(runner.content, text="", style="Muted.TLabel")
        self.run_status.pack(anchor="w", pady=(10, 8))

        self.output = ConsoleText(runner.content, self.palette, height=16)
        self.output.pack(fill="both", expand=True)
        self.track_table(self.output)

        capability = self.stacked_card(
            "Detected capabilities",
            "Parsed from the tool's own help output",
        )
        self.capability_view = ConsoleText(capability.content, self.palette, height=7)
        self.capability_view.pack(fill="both", expand=True)
        self.track_table(self.capability_view)

        log_card = self.stacked_card("Activity log")
        log_toolbar = ttk.Frame(log_card.content, style="Card.TFrame")
        log_toolbar.pack(fill="x", pady=(0, 10))
        ttk.Button(log_toolbar, text="Clear", command=lambda: self.app.log_view.clear()).pack(side="left")
        ttk.Button(log_toolbar, text="Open log folder", command=self._open_logs).pack(side="left", padx=8)
        self.app.log_view = ConsoleText(log_card.content, self.palette, height=10, max_lines=2000)
        self.app.log_view.pack(fill="both", expand=True)
        self.track_table(self.app.log_view)
        self.app.flush_log_buffer()

    def on_show(self) -> None:
        super().on_show()
        flags = sorted(self.app.tool.flags)
        if flags:
            self.capability_view.set_text(
                f"{len(flags)} flags detected.\n\n" + "  ".join(f"--{f}" for f in flags)
            )
        else:
            self.capability_view.set_text(
                self.app.tool.probe_error or "No capability data. framework_tool was not readable."
            )

    def _run(self) -> None:
        raw = self.command.get().strip()
        if not raw:
            return
        try:
            args = shlex.split(raw)
        except ValueError as exc:
            self.run_status.configure(text=f"Could not parse arguments: {exc}")
            return

        blocked = forbidden_flag(args)
        if blocked:
            self.run_status.configure(text=f"{blocked} is blocked by this application.")
            return

        self.run_status.configure(text=f"Running framework_tool {raw}")
        self.run_button.state(["disabled"])

        def done(result: Result) -> None:
            self.run_button.state(["!disabled"])
            self.run_status.configure(
                text=f"Exit code {result.returncode} in {result.duration:.2f}s"
            )
            body = result.stdout
            if result.stderr.strip():
                body += ("\n\n--- stderr ---\n" if body.strip() else "") + result.stderr
            if result.error:
                body += f"\n\n{result.error}"
            self.output.set_text(body.strip() or "No output.")

        self.submit(f"advanced:{raw}", args, done, timeout=60)

    def _open_logs(self) -> None:
        self.app.open_path(config_module.log_dir())


class SettingsPage(Page):
    title = "Settings"
    subtitle = "Tool location, refresh rates and appearance"

    def build(self) -> None:
        tool_card = self.stacked_card("framework_tool")
        self.tool_grid = KeyValueGrid(tool_card.content, ["In use", "Version", "Elevation"], key_width=16)
        self.tool_grid.pack(fill="x", pady=(0, 12))

        path_row = ttk.Frame(tool_card.content, style="Card.TFrame")
        path_row.pack(fill="x")
        ttk.Label(path_row, text="Override path", style="Key.TLabel", width=16, anchor="w").pack(side="left")
        self.path_entry = ttk.Entry(path_row)
        self.path_entry.insert(0, self.app.settings.get("tool_path"))
        self.path_entry.pack(side="left", fill="x", expand=True, padx=(0, 8))
        ttk.Button(path_row, text="Browse", command=self._browse).pack(side="left", padx=(0, 8))
        ttk.Button(path_row, text="Apply and reprobe", style="Accent.TButton", command=self._apply_path).pack(side="left")

        driver_row = ttk.Frame(tool_card.content, style="Card.TFrame")
        driver_row.pack(fill="x", pady=(12, 0))
        ttk.Label(driver_row, text="EC driver", style="Key.TLabel", width=16, anchor="w").pack(side="left")
        self.driver = ttk.Combobox(
            driver_row, values=["", "windows", "cros-ec", "portio"], state="readonly", width=14
        )
        self.driver.set(self.app.settings.get("driver"))
        self.driver.pack(side="left", padx=(0, 10))
        ttk.Button(driver_row, text="Apply", command=self._apply_driver).pack(side="left")
        ttk.Label(
            tool_card.content,
            text=(
                "Leave the driver blank unless a read fails. Windows uses the Framework EC driver "
                "from BIOS 3.16 and the 2.05 driver bundle; Linux uses cros-ec where the kernel "
                "exposes it and falls back to portio."
            ),
            style="Muted.TLabel",
            wraplength=580,
            justify="left",
        ).pack(anchor="w", pady=(10, 0))

        self.tool_status = ttk.Label(tool_card.content, text="", style="Muted.TLabel", wraplength=580)
        self.tool_status.pack(anchor="w", pady=(8, 0))

        refresh_card = self.stacked_card(
            "Refresh",
            "EC polling is deliberately slower than host polling",
        )
        fast_row = ttk.Frame(refresh_card.content, style="Card.TFrame")
        fast_row.pack(fill="x", pady=(0, 10))
        ttk.Label(fast_row, text="Host telemetry", style="Key.TLabel", width=16, anchor="w").pack(side="left")
        self.fast = ttk.Combobox(fast_row, values=["1", "2", "5", "10"], state="readonly", width=6)
        self.fast.set(str(self.app.settings.get("fast_interval")))
        self.fast.pack(side="left")
        ttk.Label(fast_row, text="seconds", style="Key.TLabel").pack(side="left", padx=8)

        slow_row = ttk.Frame(refresh_card.content, style="Card.TFrame")
        slow_row.pack(fill="x")
        ttk.Label(slow_row, text="EC queries", style="Key.TLabel", width=16, anchor="w").pack(side="left")
        self.slow = ttk.Combobox(slow_row, values=["0", "5", "10", "30", "60"], state="readonly", width=6)
        self.slow.set(str(self.app.settings.get("slow_interval")))
        self.slow.pack(side="left")
        ttk.Label(slow_row, text="seconds, 0 to poll only on demand", style="Key.TLabel").pack(side="left", padx=8)

        ttk.Button(
            refresh_card.content, text="Apply intervals", command=self._apply_intervals
        ).pack(anchor="w", pady=(14, 0))

        # -- recording
        recording = self.stacked_card(
            "History recording",
            "Samples battery, temperatures and fans in the background",
        )
        self.record_var = tk.BooleanVar(value=bool(self.app.settings.get("record_history")))
        ttk.Checkbutton(
            recording.content,
            text="Record history (takes effect at next launch)",
            variable=self.record_var,
            command=lambda: self.app.settings.set("record_history", self.record_var.get()),
        ).pack(anchor="w")

        sample_row = ttk.Frame(recording.content, style="Card.TFrame")
        sample_row.pack(fill="x", pady=(10, 0))
        ttk.Label(sample_row, text="Sample every", style="Key.TLabel", width=16, anchor="w").pack(side="left")
        self.history_interval = ttk.Combobox(
            sample_row, values=["30", "60", "120", "300", "600"], state="readonly", width=6
        )
        self.history_interval.set(str(self.app.settings.get("history_interval")))
        self.history_interval.pack(side="left")
        ttk.Label(sample_row, text="seconds", style="Key.TLabel").pack(side="left", padx=8)

        retention_row = ttk.Frame(recording.content, style="Card.TFrame")
        retention_row.pack(fill="x", pady=(10, 0))
        ttk.Label(retention_row, text="Keep for", style="Key.TLabel", width=16, anchor="w").pack(side="left")
        self.retention = ttk.Combobox(
            retention_row, values=["30", "90", "180", "365", "730"], state="readonly", width=6
        )
        self.retention.set(str(self.app.settings.get("history_retention_days")))
        self.retention.pack(side="left")
        ttk.Label(retention_row, text="days", style="Key.TLabel").pack(side="left", padx=8)
        ttk.Button(recording.content, text="Apply recording settings", command=self._apply_recording).pack(
            anchor="w", pady=(14, 0)
        )
        self.recording_status = ttk.Label(recording.content, text="", style="Muted.TLabel", wraplength=580)
        self.recording_status.pack(anchor="w", pady=(8, 0))
        ttk.Label(
            recording.content,
            text=(
                "At two-minute sampling this is roughly 15 MB a year. Battery wear only means "
                "something over weeks, so there is little value in sampling faster."
            ),
            style="Muted.TLabel",
            wraplength=580,
            justify="left",
        ).pack(anchor="w", pady=(8, 0))

        # -- privileges, Linux only
        if platform.system() != "Windows":
            privilege = self.stacked_card(
                "Privileges",
                "How framework_tool is run when the app is not root",
            )
            row = ttk.Frame(privilege.content, style="Card.TFrame")
            row.pack(fill="x")
            ttk.Label(row, text="Helper", style="Key.TLabel", width=16, anchor="w").pack(side="left")
            self.helper = ttk.Combobox(
                row, values=list(HELPER_CHOICES), state="readonly", width=12
            )
            self.helper.set(HELPER_LABELS.get(self.app.settings.get("privilege_helper"), "automatic"))
            self.helper.pack(side="left", padx=(0, 10))
            ttk.Button(row, text="Apply", command=self._apply_helper).pack(side="left")

            # Rechecked on every refresh: install.sh may run while the app is open.
            self.wrapper_note = ttk.Label(
                privilege.content,
                text=self._wrapper_text(),
                style="Muted.TLabel",
                wraplength=580,
                justify="left",
            )
            self.wrapper_note.pack(anchor="w", pady=(10, 0))

        appearance = self.stacked_card("Appearance")
        theme_row = ttk.Frame(appearance.content, style="Card.TFrame")
        theme_row.pack(fill="x")
        ttk.Label(theme_row, text="Theme", style="Key.TLabel", width=16, anchor="w").pack(side="left")
        self._theme_labels = {palette.label: key for key, palette in theme.THEMES.items()}
        self.theme_box = ttk.Combobox(
            theme_row, values=list(self._theme_labels), state="readonly", width=18
        )
        current = theme.get(self.app.settings.get("theme"))
        self.theme_box.set(current.label)
        self.theme_box.pack(side="left", padx=(0, 10))
        self.theme_box.bind("<<ComboboxSelected>>", lambda _e: self._apply_theme())

        scale_row = ttk.Frame(appearance.content, style="Card.TFrame")
        scale_row.pack(fill="x", pady=(12, 0))
        ttk.Label(scale_row, text="Interface scale", style="Key.TLabel", width=16, anchor="w").pack(side="left")
        self.scale_box = ttk.Combobox(
            scale_row,
            values=["Detect", "1.00", "1.25", "1.50", "1.75", "2.00"],
            state="readonly",
            width=10,
        )
        current_scale = float(self.app.settings.get("ui_scale") or 0)
        self.scale_box.set("Detect" if not current_scale else f"{current_scale:.2f}")
        self.scale_box.pack(side="left", padx=(0, 10))
        ttk.Button(scale_row, text="Apply", command=self._apply_scale).pack(side="left")
        self.scale_note = ttk.Label(
            appearance.content,
            text=self._scale_text(),
            style="Muted.TLabel",
            wraplength=580,
            justify="left",
        )
        self.scale_note.pack(anchor="w", pady=(8, 0))

        behaviour = self.stacked_card("Behaviour")
        self.confirm_var = tk.BooleanVar(value=bool(self.app.settings.get("confirm_writes")))
        ttk.Checkbutton(
            behaviour.content,
            text="Ask before changing a hardware setting",
            variable=self.confirm_var,
            command=lambda: self.app.settings.set("confirm_writes", self.confirm_var.get()),
        ).pack(anchor="w")

        self.app_updates_var = tk.BooleanVar(value=bool(self.app.settings.get("check_app_updates")))
        ttk.Checkbutton(
            behaviour.content,
            text="Check GitHub for a new version of this application at start-up (once a day)",
            variable=self.app_updates_var,
            command=self._toggle_app_updates,
        ).pack(anchor="w", pady=(6, 0))

        self.verbose_var = tk.BooleanVar(value=bool(self.app.settings.get("verbose_logging")))
        ttk.Checkbutton(
            behaviour.content,
            text="Log every command and its timing",
            variable=self.verbose_var,
            command=lambda: self.app.settings.set("verbose_logging", self.verbose_var.get()),
        ).pack(anchor="w", pady=(6, 0))

        about = self.stacked_card("About")
        from .. import __version__

        about_grid = KeyValueGrid(about.content, key_width=16)
        about_grid.pack(fill="x")
        about_grid.update_many(
            {
                "Version": __version__,
                "Config file": str(config_module.app_data_dir() / config_module.CONFIG_FILENAME),
                "Log folder": str(config_module.log_dir()),
            }
        )

    def refresh_fast(self) -> None:
        tool = self.app.tool
        self.tool_grid.set("In use", str(tool.path) if tool.path else "Not found")
        self.tool_grid.set("Version", tool.version or "Unknown")
        self.tool_grid.set(
            "Elevation",
            ROUTE_LABELS.get(tool.ec_route(), "Standard user, no EC access"),
            style="Ok.TLabel" if tool.ec_route() else "Warn.TLabel",
        )
        if getattr(self, "wrapper_note", None) is not None:
            self.wrapper_note.configure(text=self._wrapper_text())

    def _browse(self) -> None:
        name = "framework_tool.exe" if IS_WINDOWS else "framework_tool"
        path = filedialog.askopenfilename(
            parent=self, title="Locate framework_tool", initialfile=name
        )
        if path:
            self.path_entry.delete(0, "end")
            self.path_entry.insert(0, path)

    def _apply_path(self) -> None:
        value = self.path_entry.get().strip()
        if value and not Path(value).is_file():
            messagebox.showerror(__app_name__, "That path does not exist.", parent=self)
            return
        self.app.settings.set("tool_path", value)
        self.app.settings.save()
        self.tool_status.configure(text="Reprobing framework_tool...")
        self.app.reprobe(lambda: self.tool_status.configure(text=self._probe_summary()))

    def _apply_driver(self) -> None:
        self.app.settings.set("driver", self.driver.get())
        self.app.settings.save()
        self.tool_status.configure(text="Reprobing framework_tool...")
        self.app.reprobe(lambda: self.tool_status.configure(text=self._probe_summary()))

    def _probe_summary(self) -> str:
        tool = self.app.tool
        if tool.probe_error:
            return tool.probe_error
        return f"Found {tool.path} with {len(tool.flags)} flags."

    def _apply_intervals(self) -> None:
        self.app.settings.set("fast_interval", int(self.fast.get()))
        self.app.settings.set("slow_interval", int(self.slow.get()))
        self.app.settings.save()
        self.app.restart_timers()

    def _toggle_app_updates(self) -> None:
        on = self.app_updates_var.get()
        self.app.settings.set("check_app_updates", on)
        if on:
            # Ticking this is consent to contact GitHub, the same as the
            # Report page's prompt.
            self.app.settings.set("allow_network", True)
        self.app.settings.save()

    def _apply_recording(self) -> None:
        self.app.settings.set("record_history", self.record_var.get())
        self.app.settings.set("history_interval", int(self.history_interval.get()))
        self.app.settings.set("history_retention_days", int(self.retention.get()))
        self.app.settings.save()
        if self.app.history is not None:
            self.app.history.retention_days = int(self.retention.get())
        self.recording_status.configure(
            text="Saved. Turning recording on or off takes effect at next launch."
        )

    def _wrapper_text(self) -> str:
        installed = Path(PRIVILEGED_WRAPPER).is_file()
        return (
            "Automatic uses pkexec once packaging/linux/install.sh has installed its wrapper, "
            "which escalates only the framework_tool call rather than this whole application. "
            + ("The wrapper is installed." if installed else "The wrapper is not installed.")
        )

    def _apply_helper(self) -> None:
        self.app.settings.set("privilege_helper", HELPER_CHOICES[self.helper.get()])
        self.app.settings.save()
        self.app.reprobe(lambda: self.tool_status.configure(text=self._probe_summary()))

    def _scale_text(self) -> str:
        detected = hidpi.detected_scale()
        using = self.app.ui_scale
        text = f"Detected {detected:.2f}x from the desktop"
        if abs(using - detected) > 0.005:
            text += f", using {using:.2f}x"
        return (
            text + ". Tk does not scale itself, so this is applied at startup. After changing "
            "the desktop's scale, restart the app. Override it only if detection gets it wrong."
        )

    def _apply_scale(self) -> None:
        chosen = self.scale_box.get()
        value = 0 if chosen == "Detect" else float(chosen)
        self.app.settings.set("ui_scale", value)
        self.app.settings.save()
        self.app.rescale_now()
        self.scale_note.configure(text=self._scale_text())

    def _apply_theme(self) -> None:
        key = self._theme_labels.get(self.theme_box.get(), theme.DEFAULT_THEME)
        self.app.settings.set("theme", key)
        self.app.settings.save()
        self.app.apply_theme(key)
