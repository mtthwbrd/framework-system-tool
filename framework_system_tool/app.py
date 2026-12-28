"""Application shell: window, sidebar, timers and shared services."""

from __future__ import annotations

import logging
import platform
import queue
import signal
import subprocess
import threading
import time
import tkinter as tk
from collections.abc import Callable, Iterable
from pathlib import Path
from tkinter import messagebox, ttk

from . import __app_name__, github, hidpi, selfupdate, theme
from . import config as config_module
from . import history as history_module
from .compat import IS_WINDOWS
from .config import Config
from .fancurve import FanCurveController
from .fwtool import (
    PRIORITY_READ,
    PRIORITY_WRITE,
    WRITE_FLAGS,
    CommandQueue,
    FrameworkTool,
    Result,
    is_elevated,
    relaunch_elevated,
)
from .pages import PAGE_ORDER, Page
from .parsers import board_size, parse_power, parse_thermal
from .widgets import ConsoleText

log = logging.getLogger(__name__)


# Inside the package, so pip and pipx installs carry it (see pyproject.toml
# package-data); the PyInstaller spec puts it at the same relative path.
WINDOW_ICON = Path(__file__).resolve().parent / "assets" / "app.png"
# Tk capitalises this into the WM_CLASS class, "Framework-system-tool". The
# Linux menu entry's StartupWMClass must match, or KDE cannot tie the window
# to the entry and the taskbar shows a generic icon.
WM_CLASS_NAME = "framework-system-tool"


class Application(tk.Tk):
    def __init__(self, config: Config) -> None:
        super().__init__(className=WM_CLASS_NAME)
        self.settings = config
        # The only switch for network use: github.py asks this before every request.
        github.allowed = lambda: bool(self.settings.get("allow_network"))
        self.palette = theme.get(config.get("theme"))
        self.elevated = is_elevated()

        self.tool = FrameworkTool(config)
        self.queue = CommandQueue(self.tool)

        # Scaling must be resolved before any widget is measured, and DPI
        # awareness before the window exists at all (see __main__).
        self.ui_scale = hidpi.apply_scaling(self, float(config.get("ui_scale")) or None)

        self.title(__app_name__)
        self._set_window_icon()
        try:
            self.geometry(config.get("geometry"))
        except tk.TclError:
            self.geometry("1080x760")
        self._keep_on_screen()
        self.minsize(hidpi.px(940), hidpi.px(620))
        self.configure(bg=self.palette.bg)

        self.style = ttk.Style(self)
        theme.apply(self.style, self.palette)

        # Recording runs regardless of which page is open, so battery wear is
        # tracked even if the History page is never visited.
        self.history: history_module.HistoryStore | None = None
        if config.get("record_history"):
            try:
                self.history = history_module.HistoryStore(
                    config_module.app_data_dir() / "history.db",
                    retention_days=int(config.get("history_retention_days")),
                )
            except Exception:  # noqa: BLE001 - recording is a nicety, not a requirement
                log.exception("Could not start history recording")
        self._last_record = 0.0
        self.last_versions = None
        self._dmi_board: str | None = None
        # The newer release of this application, once a check has found one.
        self.app_update: selfupdate.Found | None = None
        # (path, sha256) set by install_update(); __main__ runs it after the window has closed.
        self.pending_installer: tuple[Path, str] | None = None
        self._startup_update_checked = False

        self.fan_curve = FanCurveController(
            submit=self.submit,
            restore_blocking=self._restore_fans_blocking,
        )
        self._fan_job: str | None = None
        self._closing = False
        self.console_following = False

        # A page can attach a shared log pane. Until Advanced is opened, log
        # lines are buffered so nothing is lost.
        self.log_view: ConsoleText | None = None
        self._log_buffer: list[str] = []

        self._pages: dict[str, Page] = {}
        self._nav_buttons: dict[str, tk.Button] = {}
        self._current: Page | None = None
        self._fast_job: str | None = None
        self._slow_job: str | None = None
        self._pump_job: str | None = None
        self._dpi_job: str | None = None
        self._alive = True

        # Background threads must never touch Tk directly, including via
        # after(), which registers a Tcl command on the calling thread. They
        # push a callable here and the main loop runs it.
        self._ui_queue: queue.Queue[Callable[[], None]] = queue.Queue()

        self._build_chrome()
        self._build_pages()

        self.protocol("WM_DELETE_WINDOW", self._on_close)
        # Windows logoff and shutdown arrive as WM_SAVE_YOURSELF. Unbound, the
        # process was simply ended, skipping the fan restore.
        self.protocol("WM_SAVE_YOURSELF", self._on_close)
        self._install_signal_handlers()
        self.bind("<F5>", lambda _e: self.refresh_now())
        self.bind("<Control-r>", lambda _e: self.refresh_now())

        self._pump_results()
        self._tick_fan()
        self._probe_async()
        if self.settings.get("record_history"):
            from . import sysinfo

            # Fill the Windows PowerShell caches off the Tk thread.
            self.run_background(sysinfo.prewarm, lambda _r: None)

    # -- chrome

    def _build_chrome(self) -> None:
        self.columnconfigure(1, weight=1)
        self.rowconfigure(2, weight=1)

        # Header
        self.header = tk.Frame(self, bg=self.palette.sidebar_bg, height=hidpi.px(58))
        self.header.grid(row=0, column=0, columnspan=2, sticky="ew")
        self.header.grid_propagate(False)

        self.wordmark = tk.Label(
            self.header,
            text=__app_name__,
            bg=self.palette.sidebar_bg,
            fg="#FFFFFF",
            font=(self.palette.font, 13, "bold"),
            padx=20,
        )
        self.wordmark.pack(side="left", pady=16)

        self.badge = tk.Label(
            self.header,
            text="",
            bg=self.palette.sidebar_bg,
            fg=self.palette.warn,
            font=(self.palette.font, 9, "bold"),
            padx=12,
        )
        self.badge.pack(side="right", pady=16)

        self.elevate_button = tk.Button(
            self.header,
            text="Restart as administrator",
            command=self._elevate,
            bg=self.palette.accent,
            fg=self.palette.accent_text,
            activebackground=self.palette.accent_hover,
            activeforeground=self.palette.accent_text,
            relief="flat",
            borderwidth=0,
            padx=12,
            pady=5,
            font=(self.palette.font, 9, "bold"),
            cursor="hand2",
        )

        # Notice banner. Gridded only when there is something to say, so it
        # takes no space in the normal case.
        self.banner = tk.Frame(self, bg=self.palette.warn)
        self.banner_label = tk.Label(
            self.banner,
            text="",
            bg=self.palette.warn,
            fg="#FFFFFF",
            font=(self.palette.font, 9),
            anchor="w",
            justify="left",
            padx=16,
            pady=8,
            wraplength=hidpi.px(760),
        )
        self.banner_label.pack(side="left", fill="x", expand=True)
        self.banner_action = tk.Button(
            self.banner,
            text="Open settings",
            command=lambda: self.show("SettingsPage"),
            bg=self.palette.warn,
            fg="#FFFFFF",
            activebackground=self.palette.warn,
            activeforeground="#FFFFFF",
            relief="flat",
            borderwidth=0,
            padx=10,
            font=(self.palette.font, 9, "bold"),
            cursor="hand2",
        )
        self.banner_action.pack(side="right", padx=(0, 4))
        self.banner_dismiss = tk.Button(
            self.banner,
            text="Dismiss",
            command=self.hide_banner,
            bg=self.palette.warn,
            fg="#FFFFFF",
            activebackground=self.palette.warn,
            activeforeground="#FFFFFF",
            relief="flat",
            borderwidth=0,
            padx=10,
            font=(self.palette.font, 9),
            cursor="hand2",
        )
        self.banner_dismiss.pack(side="right", padx=(0, 12))

        # Sidebar
        self.sidebar = tk.Frame(self, bg=self.palette.sidebar_bg, width=hidpi.px(200))
        self.sidebar.grid(row=2, column=0, sticky="ns")
        self.sidebar.grid_propagate(False)

        # Content host
        self.container = ttk.Frame(self, style="Window.TFrame")
        self.container.grid(row=2, column=1, sticky="nsew")
        self.container.rowconfigure(0, weight=1)
        self.container.columnconfigure(0, weight=1)

        # Status bar
        self.statusbar = tk.Frame(self, bg=self.palette.surface_alt, height=hidpi.px(30))
        self.statusbar.grid(row=3, column=0, columnspan=2, sticky="ew")
        self.statusbar.grid_propagate(False)

        self.status_label = tk.Label(
            self.statusbar,
            text="Starting",
            bg=self.palette.surface_alt,
            fg=self.palette.text_muted,
            font=(self.palette.font, 9),
            padx=16,
        )
        self.status_label.pack(side="left")

        self.refresh_button = tk.Button(
            self.statusbar,
            text="Refresh now  (F5)",
            command=self.refresh_now,
            bg=self.palette.surface_alt,
            fg=self.palette.text,
            activebackground=self.palette.border,
            relief="flat",
            borderwidth=0,
            padx=14,
            font=(self.palette.font, 9),
            cursor="hand2",
        )
        self.refresh_button.pack(side="right", pady=3, padx=(0, 10))

        self.activity_label = tk.Label(
            self.statusbar,
            text="",
            bg=self.palette.surface_alt,
            fg=self.palette.text_muted,
            font=(self.palette.font, 9),
            padx=10,
        )
        self.activity_label.pack(side="right")

    def _build_pages(self) -> None:
        for entry in PAGE_ORDER:
            if entry is None:
                tk.Frame(self.sidebar, bg=self.palette.border, height=1).pack(
                    fill="x", padx=16, pady=8
                )
                continue

            page = entry(self.container, self)
            key = entry.__name__
            self._pages[key] = page

            button = tk.Button(
                self.sidebar,
                text=entry.title,
                anchor="w",
                command=lambda k=key: self.show(k),
                bg=self.palette.sidebar_bg,
                fg=self.palette.sidebar_text,
                activebackground=self.palette.sidebar_active,
                activeforeground="#FFFFFF",
                relief="flat",
                borderwidth=0,
                padx=20,
                pady=9,
                font=(self.palette.font, 10),
                cursor="hand2",
                highlightthickness=0,
            )
            button.pack(fill="x")
            self._nav_buttons[key] = button

        self.show("OverviewPage")

    # -- navigation

    def show(self, key: str) -> None:
        page = self._pages.get(key)
        if page is None or page is self._current:
            return
        if self._current is not None:
            self._current.on_hide()
            self._current.grid_forget()

        page.ensure_built()
        page.grid(row=0, column=0, sticky="nsew")
        self._current = page
        self._highlight(key)
        page.on_show()

    def _highlight(self, active: str) -> None:
        for key, button in self._nav_buttons.items():
            if key == active:
                button.configure(
                    bg=self.palette.sidebar_active,
                    fg="#FFFFFF",
                    font=(self.palette.font, 10, "bold"),
                )
            else:
                button.configure(
                    bg=self.palette.sidebar_bg,
                    fg=self.palette.sidebar_text,
                    font=(self.palette.font, 10),
                )

    def rescale_now(self) -> None:
        """Re-apply scaling after the user changed it in Settings.

        Fonts follow immediately. Fixed pixel sizes (sidebar, row heights) are
        set at construction, so a restart gives the cleanest result.
        """
        if not self._alive:
            return
        self.ui_scale = hidpi.apply_scaling(self, float(self.settings.get("ui_scale")) or None)
        self.apply_theme(self.settings.get("theme"))
        self.set_status(f"Interface scale now {self.ui_scale:.2f}x. Restart for the cleanest layout.")

    def _set_window_icon(self) -> None:
        if not WINDOW_ICON.is_file():
            log.warning("Window icon missing: %s", WINDOW_ICON)
            return
        try:
            self._icon_image = tk.PhotoImage(file=str(WINDOW_ICON))
            self.iconphoto(True, self._icon_image)
        except tk.TclError as exc:
            log.warning("Window icon not loaded: %s", exc)

    def _keep_on_screen(self) -> None:
        """A saved position can be off-screen after undocking from a monitor."""
        self.update_idletasks()
        x, y = self.winfo_x(), self.winfo_y()
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        if x < -50 or y < -50 or x > sw - 100 or y > sh - 100:
            self.geometry("+60+60")

    def _install_signal_handlers(self) -> None:
        """SIGTERM and SIGHUP skip atexit entirely, so route them to a clean close."""
        if IS_WINDOWS:
            return

        def handler(_signum, _frame) -> None:
            self.post_to_ui(self._on_close)

        for name in ("SIGTERM", "SIGHUP"):
            sig = getattr(signal, name, None)
            if sig is not None:
                try:
                    signal.signal(sig, handler)
                except (ValueError, OSError):
                    pass

    # -- probing

    def _probe_async(self) -> None:
        self.set_status("Looking for framework_tool")

        def worker() -> None:
            self.tool.probe()
            self.post_to_ui(self._on_probed)

        threading.Thread(target=worker, name="probe", daemon=True).start()

    def _on_probed(self, done: Callable[[], None] | None = None) -> None:
        if not self._alive:
            return
        if self.tool.path:
            self.set_status(f"{self.tool.path}  |  {len(self.tool.flags)} capabilities")
            self.hide_banner()
        else:
            self.set_status("framework_tool not found")
            install = (
                "winget install framework_tool"
                if IS_WINDOWS
                else "your package manager, or cargo install --locked framework_tool"
            )
            self.show_banner(
                f"framework_tool was not found, so anything reading the embedded controller "
                f"will not work. Install it with {install}, or point at an existing copy in "
                f"Settings. Everything else on this page keeps working."
            )

        self._update_badge()
        self.restart_timers()
        if self._current is not None:
            self._current.on_show()
        if done:
            done()
        if not self._startup_update_checked:
            # After the probe, which hides the banner, so a notice stays visible.
            self._startup_update_checked = True
            self._startup_update_check()

    def reprobe(self, done: Callable[[], None] | None = None) -> None:
        def worker() -> None:
            self.tool.probe()
            self.post_to_ui(lambda: self._on_probed(done))

        threading.Thread(target=worker, name="reprobe", daemon=True).start()

    def show_banner(self, message: str, action: tuple[str, str] = ("Open settings", "SettingsPage")) -> None:
        """Show a notice. action is the button's (label, page key)."""
        label, page = action
        self.banner_label.configure(text=message)
        self.banner_action.configure(text=label, command=lambda: self.show(page))
        self.banner.grid(row=1, column=0, columnspan=2, sticky="ew")

    def hide_banner(self) -> None:
        self.banner.grid_forget()

    @property
    def ec_access(self) -> bool:
        """True when EC calls are elevated: the app is root or administrator,
        or a privilege helper is set up and has not been refused."""
        return bool(self.tool.ec_route())

    def _update_badge(self) -> None:
        route = self.tool.ec_route()
        self._badge_route = route
        if route:
            text = f"EC access through {route}" if route in ("pkexec", "sudo") else "EC access available"
            self.badge.configure(text=text, fg=self.palette.ok)
            self.elevate_button.pack_forget()
            return
        if IS_WINDOWS:
            self.badge.configure(text="Not elevated. EC reads will fail.", fg=self.palette.warn)
            self.elevate_button.pack(side="right", pady=13, padx=(0, 16))
        else:
            self.badge.configure(text="No EC access. See Settings, Privileges.", fg=self.palette.warn)

    _badge_route = None

    def _elevate(self) -> None:
        if relaunch_elevated():
            self._on_close()
        else:
            messagebox.showerror(
                __app_name__,
                "The elevation request was refused.",
                parent=self,
            )

    # -- timers

    def restart_timers(self) -> None:
        for job in (self._fast_job, self._slow_job):
            if job:
                try:
                    self.after_cancel(job)
                except tk.TclError:
                    pass
        self._fast_job = self._slow_job = None
        self._tick_fast()
        self._tick_slow()

    def _tick_fast(self) -> None:
        if not self._alive:
            return
        if self._current is not None:
            try:
                self._current.refresh_fast()
            except Exception:  # noqa: BLE001 - one bad page must not stop the app
                log.exception("refresh_fast failed on %s", type(self._current).__name__)
        interval = max(1, int(self.settings.get("fast_interval")))
        self._fast_job = self.after(interval * 1000, self._tick_fast)

    def _tick_slow(self) -> None:
        if not self._alive:
            return
        interval = int(self.settings.get("slow_interval"))
        if interval > 0 and self._current is not None:
            try:
                self._current.tick_slow()
            except Exception:  # noqa: BLE001
                log.exception("refresh_slow failed on %s", type(self._current).__name__)

        self._sample_history()
        self._slow_job = self.after(max(interval, 5) * 1000, self._tick_slow)

    def _tick_fan(self) -> None:
        """The fan curve's own timer, once a second.

        It used to ride on the page refresh timer, so a 10 s refresh with a
        3 s curve tripped the watchdog in normal use, and the real control
        rate was whatever the page timer happened to be.
        """
        if not self._alive:
            return
        try:
            self.fan_curve.tick()
        except Exception:  # noqa: BLE001
            log.exception("Fan curve tick failed")
            self.fan_curve.restore_auto("Control loop error")
        self._fan_job = self.after(1000, self._tick_fan)

    def _restore_fans_blocking(self) -> bool:
        """--autofanctrl straight through FrameworkTool, bypassing the queue.

        Same path, driver and privilege helper as every other call. Waits up
        to 50 s for the tool lock in case the worker is mid-call.
        """
        result = self.tool.run(["--autofanctrl"], timeout=15, lock_timeout=50)
        if not result.ok:
            log.error("Blocking fan restore failed: %s", result.text.strip()[:200])
        return result.ok

    # -- recording

    def _sample_history(self) -> None:
        """Take a sample set on its own cadence, independent of the visible page."""
        if self.history is None or not self.tool.path:
            return
        now = time.monotonic()
        period = max(30, int(self.settings.get("history_interval")))
        if now - self._last_record < period:
            return
        self._last_record = now

        stamp = int(time.time())
        try:
            import psutil

            self.history.record_many(
                {
                    history_module.M_CPU_PERCENT: psutil.cpu_percent(interval=None),
                    history_module.M_MEMORY_PERCENT: psutil.virtual_memory().percent,
                },
                stamp,
            )
        except Exception:  # noqa: BLE001
            pass

        if self.tool.supports("power"):
            self.submit(
                "record:power",
                ["--power", "-vv"],
                lambda result: self._record_power(result, stamp),
            )
        if self.tool.supports("thermal"):
            self.submit(
                "record:thermal",
                ["--thermal"],
                lambda result: self._record_thermal(result, stamp),
            )

    def _record_power(self, result: Result, stamp: int) -> None:
        if not result.ok or self.history is None:
            return
        info = parse_power(result.text)
        self.history.record_many(
            {
                history_module.M_BATTERY_PERCENT: info.charge_level,
                history_module.M_BATTERY_HEALTH: info.health_percent,
                history_module.M_BATTERY_LFCC: info.lfcc_mah,
                history_module.M_BATTERY_DESIGN: info.design_mah,
                history_module.M_BATTERY_CYCLES: info.cycle_count,
                history_module.M_BATTERY_RATE: info.rate_ma,
                history_module.M_BATTERY_VOLTAGE: info.voltage_v,
            },
            stamp,
        )

    def _record_thermal(self, result: Result, stamp: int) -> None:
        if not result.ok or self.history is None:
            return
        info = parse_thermal(result.text)
        values: dict[str, float] = {}
        for name, value in info.sensors:
            values[history_module.TEMP_PREFIX + name] = value
        for name, rpm in info.fans:
            values[history_module.FAN_PREFIX + name] = float(rpm)
        self.history.record_many(values, stamp)

    def refresh_now(self) -> None:
        if self._current is None:
            return
        self._current.refresh_fast()
        self._current.tick_slow(force=True)
        self.set_status(f"Refreshed at {time.strftime('%H:%M:%S')}")

    # -- worker pump

    def post_to_ui(self, callback: Callable[[], None]) -> None:
        """Schedule a callable to run on the Tk thread. Safe from any thread."""
        self._ui_queue.put(callback)

    def run_background(self, func: Callable[[], object], on_done: Callable[[object], None]) -> None:
        """Run func on a daemon thread and hand its result to on_done on the Tk thread.

        For slow work that is not framework_tool (PowerShell queries, SQLite
        reads over months of history). on_done receives None if func raised.
        """

        def worker() -> None:
            try:
                value = func()
            except Exception:  # noqa: BLE001
                log.exception("Background task failed")
                value = None
            if self._alive:
                self.post_to_ui(lambda: on_done(value) if self._alive else None)

        threading.Thread(target=worker, name="background", daemon=True).start()

    def _pump_results(self) -> None:
        if not self._alive:
            return

        while True:
            try:
                callback = self._ui_queue.get_nowait()
            except queue.Empty:
                break
            try:
                callback()
            except Exception:  # noqa: BLE001 - never let one callback stop the pump
                log.exception("UI callback failed")
            if not self._alive:
                # That callback closed the app (installing an update does);
                # every widget below is gone.
                return

        self.queue.drain()
        busy = self.queue.busy()
        self.activity_label.configure(text=f"{busy} running" if busy else "")
        self._pump_job = self.after(100, self._pump_results)

    def submit(
        self,
        key: str,
        args: Iterable[str],
        callback: Callable[[Result], None],
        timeout: float = 25.0,
        priority: int | None = None,
    ) -> bool:
        args = list(args)
        if priority is None:
            # A setting change the user just asked for should not wait behind
            # routine polling. "--charge-limit 80" is a write; "--charge-limit"
            # on its own is a read.
            first = args[0].lstrip("-").split("=", 1)[0] if args else ""
            is_write = first in WRITE_FLAGS and (len(args) > 1 or "=" in args[0] or first == "autofanctrl")
            priority = PRIORITY_WRITE if is_write else PRIORITY_READ
        verbose = bool(self.settings.get("verbose_logging"))

        def wrapped(result: Result) -> None:
            if verbose or not result.ok:
                line = (
                    f"{' '.join(result.args)}  ->  rc={result.returncode}  {result.duration:.2f}s"
                    + (f"  {result.error or result.ec_error or ''}" if not result.ok else "")
                )
                self.log_line(line)
                # Also to the log file, which the Report bundle includes.
                (log.info if result.ok else log.warning)("framework_tool %s", line)
            # A pkexec refusal changes the route; keep the header honest.
            if self.tool.ec_route() != self._badge_route:
                self._update_badge()
            callback(result)

        return self.queue.submit(key, args, wrapped, timeout, priority)

    # -- shared services used by pages

    def set_status(self, text: str) -> None:
        self.status_label.configure(text=text)

    def log_line(self, text: str) -> None:
        stamped = f"{time.strftime('%H:%M:%S')}  {text}"
        if self.log_view is not None:
            self.log_view.append(stamped)
        else:
            self._log_buffer.append(stamped)
            if len(self._log_buffer) > 500:
                del self._log_buffer[:200]

    def flush_log_buffer(self) -> None:
        if self.log_view is None:
            return
        for line in self._log_buffer:
            self.log_view.append(line)
        self._log_buffer.clear()

    @property
    def board_size(self) -> int | None:
        """12, 13 or 16 once the board is known, else None.

        From --versions on any OS, or straight away on Linux from the DMI
        product name, which needs no root. Pages hide hardware the board
        cannot have only when this is known; unknown shows everything.
        """
        info = self.last_versions
        if info is not None and info.board_type:
            return board_size(info.board_type)
        if IS_WINDOWS:
            return None
        if self._dmi_board is None:
            try:
                self._dmi_board = Path("/sys/class/dmi/id/product_name").read_text(encoding="utf-8").strip()
            except OSError:
                self._dmi_board = ""
        return board_size(self._dmi_board)

    def confirm_write(self, question: str) -> bool:
        """Ask before a hardware write, unless the user has turned that off."""
        if not self.settings.get("confirm_writes"):
            return True
        return messagebox.askokcancel(__app_name__, question, parent=self)

    def explain_failure(self, result: Result) -> str:
        """Turn a failed call into something worth reading.

        The common cause by far is missing elevation, and the tool's own error
        text does not say so.
        """
        detail = (result.error or result.ec_error or result.stderr or result.stdout or "").strip()
        if not self.ec_access:
            hint = (
                "Run as administrator to read the EC."
                if IS_WINDOWS
                else "No EC access: run packaging/linux/install.sh to set up pkexec."
            )
            return f"{hint} {detail[:160]}".strip()
        if not detail:
            return f"framework_tool exited with code {result.returncode}."
        return detail.splitlines()[0][:200]

    def open_path(self, path: Path) -> None:
        try:
            if IS_WINDOWS:
                subprocess.Popen(["explorer", str(path)])
            elif platform.system() == "Darwin":
                subprocess.Popen(["open", str(path)])
            else:
                subprocess.Popen(["xdg-open", str(path)])
        except OSError as exc:
            messagebox.showerror(__app_name__, str(exc), parent=self)

    # -- theming

    def apply_theme(self, key: str) -> None:
        self.palette = theme.get(key)
        theme.apply(self.style, self.palette)
        self.configure(bg=self.palette.bg)

        self.header.configure(bg=self.palette.sidebar_bg)
        self.wordmark.configure(bg=self.palette.sidebar_bg)
        self.badge.configure(bg=self.palette.sidebar_bg)
        self.elevate_button.configure(
            bg=self.palette.accent,
            fg=self.palette.accent_text,
            activebackground=self.palette.accent_hover,
        )
        for widget in (self.banner, self.banner_label, self.banner_action, self.banner_dismiss):
            widget.configure(bg=self.palette.warn)
        self.sidebar.configure(bg=self.palette.sidebar_bg)
        for child in self.sidebar.winfo_children():
            if isinstance(child, tk.Frame):
                child.configure(bg=self.palette.border)
        for widget in (self.statusbar, self.status_label, self.refresh_button, self.activity_label):
            widget.configure(bg=self.palette.surface_alt)
        self.status_label.configure(fg=self.palette.text_muted)
        self.activity_label.configure(fg=self.palette.text_muted)
        self.refresh_button.configure(fg=self.palette.text, activebackground=self.palette.border)

        for page in self._pages.values():
            page.retheme(self.palette)
        self._highlight(type(self._current).__name__ if self._current else "")
        self._update_badge()

    # -- updating this application

    def _startup_update_check(self) -> None:
        """At most once a day, and only once the user has allowed the network."""
        try:
            selfupdate.clear_downloads()
        except OSError:
            pass
        if not (self.settings.get("allow_network") and self.settings.get("check_app_updates")):
            return
        if not selfupdate.due(float(self.settings.get("last_app_update_check"))):
            return
        self.check_app_update(announce=True)

    def check_app_update(
        self,
        announce: bool = False,
        done: Callable[[selfupdate.Found | None, str | None], None] | None = None,
    ) -> None:
        """Check GitHub off the Tk thread. done(found, error) runs on the Tk thread."""

        def work() -> tuple[selfupdate.Found | None, str | None]:
            try:
                return selfupdate.check(), None
            except selfupdate.UpdateError as exc:
                return None, str(exc)

        def finished(outcome: object) -> None:
            found, error = outcome if isinstance(outcome, tuple) else (None, "The update check failed.")
            if error is None:
                self.app_update = found
                # A release seen before CI has attached its files would offer
                # nothing to install here. Don't spend the day's check on it.
                waiting = found is not None and not found.installable and selfupdate.why_not_install() is None
                if not waiting:
                    self.settings.set("last_app_update_check", int(time.time()))
                    self.settings.save()
            if announce and found and not self.banner.winfo_ismapped():
                self.show_banner(
                    f"Framework System Tool {found.label} is available.",
                    action=("Open Report", "ReportPage"),
                )
            if done:
                done(found, error)

        self.run_background(work, finished)

    def install_update(self, path: Path, sha256: str) -> None:
        """Close through the normal exit, then __main__ starts the installer.

        Closing first means the fan curve restores automatic control and the
        settings and history are saved before any file is replaced.
        """
        self.pending_installer = (path, sha256)
        self._on_close()

    # -- shutdown

    def _on_close(self) -> None:
        if self._closing:
            return
        self._closing = True
        self._alive = False

        # Leaving the fans pinned is the worst outcome this app can produce.
        # Stop the queue first so no queued or late duty can land afterwards,
        # then restore directly. Previously the restore went through the queue
        # and was discarded if a slow job was ahead of it.
        self.queue.shutdown(wait=0.5)
        if self.fan_curve.curve_owns_fans:
            try:
                self.status_label.configure(text="Restoring automatic fan control...")
                self.update_idletasks()
            except tk.TclError:
                pass
        if not self.fan_curve.shutdown():
            try:
                messagebox.showwarning(
                    __app_name__,
                    "Automatic fan control could not be restored. The fans may stay at "
                    "their last setting until the machine restarts.\n\n"
                    "To fix it now, run:  framework_tool --autofanctrl",
                    parent=self,
                )
            except tk.TclError:
                pass

        try:
            self.settings.set("geometry", self.winfo_geometry())
            self.settings.save()
        except Exception:  # noqa: BLE001
            pass
        for page in self._pages.values():
            try:
                page.on_hide()
            except Exception:  # noqa: BLE001
                pass
        # Cancel anything already scheduled, or it fires against destroyed
        # widgets and raises "invalid command name" on the way out.
        for job in (self._fast_job, self._slow_job, self._pump_job, self._dpi_job, self._fan_job):
            if job:
                try:
                    self.after_cancel(job)
                except tk.TclError:
                    pass
        self._fast_job = self._slow_job = self._pump_job = self._dpi_job = self._fan_job = None

        if self.history is not None:
            self.history.shutdown()
        self.destroy()
