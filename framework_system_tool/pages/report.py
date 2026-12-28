"""Diagnostics bundle and version currency."""

from __future__ import annotations

import time
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from .. import __app_name__, __version__, diagnostics, selfupdate, updates
from .. import config as config_module
from ..fwtool import Result, query_applies
from ..widgets import ConsoleText, KeyValueGrid
from .base import Page


class ReportPage(Page):
    title = "Report"
    subtitle = "Collect a diagnostics bundle and check versions"

    def build(self) -> None:
        # -- versions
        version_card = self.stacked_card(
            "Versions",
            "Checks GitHub for the latest releases of this application and framework_tool",
        )
        self.version_grid = KeyValueGrid(
            version_card.content,
            ["This application", "Application release", "framework_tool", "Latest release", "BIOS", "EC firmware"],
            key_width=20,
        )
        self.version_grid.pack(fill="x")

        buttons = ttk.Frame(version_card.content, style="Card.TFrame")
        buttons.pack(fill="x", pady=(14, 0))
        self.check_button = ttk.Button(
            buttons, text="Check for updates", style="Accent.TButton", command=self._check_updates
        )
        self.check_button.pack(side="left")
        self.install_button = ttk.Button(buttons, text="Install update", command=self._install_update)
        # Packed only when there is something to install.
        ttk.Button(
            buttons, text="App releases", command=lambda: webbrowser.open(selfupdate.RELEASES_PAGE)
        ).pack(side="left", padx=(8, 0))
        ttk.Button(
            buttons, text="framework_tool releases", command=lambda: webbrowser.open(updates.RELEASES_PAGE)
        ).pack(side="left", padx=8)
        ttk.Button(
            buttons, text="BIOS downloads", command=lambda: webbrowser.open(updates.BIOS_GUIDE)
        ).pack(side="left")

        self.app_status = ttk.Label(version_card.content, text="", style="Muted.TLabel", wraplength=580)
        self.app_status.pack(anchor="w", pady=(12, 0))
        self.version_status = ttk.Label(
            version_card.content, text="", style="Muted.TLabel", wraplength=580
        )
        self.version_status.pack(anchor="w", pady=(6, 0))

        ttk.Label(
            version_card.content,
            text=(
                "BIOS versions cannot be checked automatically. Framework publish them on "
                "knowledge base pages with no machine-readable index, so rather than guess, "
                "this shows what you have and links to the page listing what is current."
            ),
            style="Muted.TLabel",
            wraplength=580,
            justify="left",
        ).pack(anchor="w", pady=(8, 0))

        # -- diagnostics
        diag = self.stacked_card(
            "Diagnostics bundle",
            "Every read-only query, collected into one file",
        )
        ttk.Label(
            diag.content,
            text=(
                "Runs the full set of read-only queries and writes them to a single markdown "
                "file, ready to attach to a forum thread or a support ticket. Nothing here "
                "writes to the hardware."
            ),
            style="Muted.TLabel",
            wraplength=580,
            justify="left",
        ).pack(anchor="w", pady=(0, 12))

        self.redact_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            diag.content,
            text="Redact serial numbers (recommended before posting publicly)",
            variable=self.redact_var,
        ).pack(anchor="w")

        self.include_logs_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            diag.content,
            text="Include application logs (writes a zip instead of a markdown file)",
            variable=self.include_logs_var,
        ).pack(anchor="w", pady=(6, 0))

        diag_buttons = ttk.Frame(diag.content, style="Card.TFrame")
        diag_buttons.pack(fill="x", pady=(14, 0))
        self.collect_button = ttk.Button(
            diag_buttons, text="Collect diagnostics", style="Accent.TButton", command=self._collect
        )
        self.collect_button.pack(side="left")
        self.save_button = ttk.Button(diag_buttons, text="Save as...", command=self._save, state="disabled")
        self.save_button.pack(side="left", padx=8)
        self.copy_button = ttk.Button(diag_buttons, text="Copy to clipboard", command=self._copy, state="disabled")
        self.copy_button.pack(side="left")

        self.progress = ttk.Progressbar(diag.content, maximum=100, style="Accent.Horizontal.TProgressbar")
        self.progress.pack(fill="x", pady=(14, 6))
        self.diag_status = ttk.Label(diag.content, text="Not collected yet", style="Muted.TLabel")
        self.diag_status.pack(anchor="w")

        preview = self.stacked_card("Preview")
        self.preview = ConsoleText(preview.content, self.palette, height=18)
        self.preview.pack(fill="both", expand=True)
        self.track_table(self.preview)

        self._markdown = ""
        self._pending: list = []
        self._sections: list[diagnostics.Section] = []

    def refresh_slow(self) -> None:
        self.version_grid.set("This application", __version__)
        if self.app.app_update and not (self._app_busy or self._app_checking):
            self._show_app_update(self.app.app_update, None)
        self.version_grid.set("framework_tool", self.app.tool.version or "Unknown")
        summary = getattr(self.app, "last_versions", None)
        if summary:
            self.version_grid.set("BIOS", summary.bios_version or "Unknown")
            self.version_grid.set("EC firmware", summary.ec_build or "Unknown")

    # -- updates

    def _check_updates(self) -> None:
        if not self.app.settings.get("allow_network"):
            if not messagebox.askokcancel(
                __app_name__,
                "Checking for updates contacts api.github.com, for new releases of "
                "framework_tool and of this application. Nothing else uses the network. "
                "Allow it?\n\nA daily check at start-up is a separate choice in Settings.",
                parent=self,
            ):
                return
            self.app.settings.set("allow_network", True)
            self.app.settings.save()

        self._app_checking = self._tool_checking = True
        self._sync_check_button()
        self.version_status.configure(text="Contacting GitHub...")
        self.app_status.configure(text="Checking for a newer Framework System Tool...", style="Muted.TLabel")

        def app_done(found: selfupdate.Found | None, error: str | None) -> None:
            self._app_checking = False
            self._sync_check_button()
            self._show_app_update(found, error)

        self.app.check_app_update(done=app_done)

        def tool_done(release: object) -> None:
            if not isinstance(release, updates.ToolRelease):
                release = updates.ToolRelease(error="The update check failed.")
            self._show_release(release)

        self.app.run_background(updates.fetch_latest_tool_release, tool_done)

    def _sync_check_button(self) -> None:
        busy = self._app_checking or self._tool_checking or self._app_busy
        self.check_button.state(["disabled" if busy else "!disabled"])

    def _show_release(self, release: updates.ToolRelease) -> None:
        self._tool_checking = False
        self._sync_check_button()
        if release.error:
            self.version_grid.set("Latest release", "Unknown", style="Muted.TLabel")
            self.version_status.configure(text=release.error)
            return

        label = release.tag or release.name or "Unknown"
        if release.published:
            label = f"{label}  ({release.published})"
        self.version_grid.set("Latest release", label)

        verdict = updates.compare(self.app.tool.version, release.tag)
        messages = {
            "outdated": (
                f"A newer framework_tool is available ({release.tag}). "
                "Update with: winget upgrade framework_tool",
                "Warn.TLabel",
            ),
            "current": ("framework_tool is up to date.", "Ok.TLabel"),
            "ahead": ("Your framework_tool is newer than the latest release.", "Muted.TLabel"),
            "unknown": (
                "Could not compare versions. Check the releases page directly.",
                "Muted.TLabel",
            ),
        }
        text, style = messages[verdict]
        self.version_status.configure(text=text, style=style)

    # -- updating this application

    _app_busy = False  # downloading
    _app_checking = False
    _tool_checking = False

    def _show_app_update(self, found: selfupdate.Found | None, error: str | None) -> None:
        offer = bool(found) and found.installable and selfupdate.why_not_install() is None
        if not offer:
            self.install_button.pack_forget()
        if error:
            self.version_grid.set("Application release", "Unknown", style="Muted.TLabel")
            self.app_status.configure(text=error, style="Muted.TLabel")
            return
        if not found:
            self.version_grid.set("Application release", __version__)
            self.app_status.configure(text="Framework System Tool is up to date.", style="Ok.TLabel")
            return
        self.version_grid.set("Application release", found.tag)
        reason = selfupdate.why_not_install()
        if reason is None and found.installable:
            self.install_button.configure(text=f"Install {found.label}")
            if not self.install_button.winfo_ismapped():
                self.install_button.pack(side="left", padx=(8, 0), after=self.check_button)
            text = f"Framework System Tool {found.label} is available."
        elif reason is None:
            text = (
                f"Framework System Tool {found.label} is available, but the release has no checksums "
                f"to verify it against. Download it from {found.page_url}"
            )
        else:
            text = f"Framework System Tool {found.label} is available. {reason}"
        self.app_status.configure(text=text, style="Warn.TLabel")

    def _install_update(self) -> None:
        found = self.app.app_update
        if not found or self._app_busy:
            return
        fans = " Automatic fan control is restored first." if self.app.fan_curve.curve_owns_fans else ""
        if not messagebox.askokcancel(
            __app_name__,
            f"Download and install Framework System Tool {found.label}?\n\n"
            f"The download is checked against the release's checksum. The application then "
            f"closes, installs and starts again.{fans}",
            parent=self,
        ):
            return
        self._app_busy = True
        self.install_button.state(["disabled"])
        self._sync_check_button()
        self.app_status.configure(text=f"Downloading {found.asset_name}...", style="Muted.TLabel")

        def work() -> tuple[Path | None, str | None]:
            try:
                return selfupdate.fetch_installer(found), None
            except selfupdate.UpdateError as exc:
                return None, str(exc)

        def finished(outcome: object) -> None:
            path, error = outcome if isinstance(outcome, tuple) else (None, "The download failed.")
            self._app_busy = False
            self.install_button.state(["!disabled"])
            self._sync_check_button()
            if path is None:
                self.app_status.configure(text=error, style="Warn.TLabel")
                return
            self.app.install_update(path, found.sha256)

        self.app.run_background(work, finished)

    # -- diagnostics collection

    def _collect(self) -> None:
        self.collect_button.state(["disabled"])
        self.save_button.state(["disabled"])
        self.copy_button.state(["disabled"])
        self.progress.configure(value=0)
        self.diag_status.configure(text="Reading host information...")
        # host_sections() can start PowerShell on Windows; keep it off the Tk thread.
        self.app.run_background(diagnostics.host_sections, self._start_queries)

    def _start_queries(self, sections) -> None:
        self._sections = list(sections or [])

        # Only run queries this build actually supports, so the report is not
        # padded with "unrecognised argument" for half its length.
        # Nor queries for another board's hardware: --stylus-battery hangs
        # for 30 s on a Laptop 13.
        self._pending = [
            (args, heading)
            for args, heading in diagnostics.QUERIES
            if self.supports(args[0].lstrip("-")) and query_applies(args[0], self.app.board_size)
        ]
        self._total = len(self._pending)
        self.diag_status.configure(text=f"Running {self._total} queries...")
        self._next_query()

    def _next_query(self) -> None:
        if not self._pending:
            self._finish()
            return

        args, heading = self._pending.pop(0)
        done_count = self._total - len(self._pending)
        self.progress.configure(value=done_count / max(self._total, 1) * 100)
        self.diag_status.configure(text=f"Running framework_tool {' '.join(args)}")

        def finished(result: Result) -> None:
            body = result.stdout.strip()
            if not body and result.stderr.strip():
                body = result.stderr.strip()
            if result.error:
                body = result.error
            self._sections.append(
                diagnostics.Section(
                    heading=heading,
                    command=f"framework_tool {' '.join(args)}",
                    body=body,
                    ok=result.ok,
                )
            )
            self._next_query()

        if not self.submit(f"diag:{heading}", args, finished, timeout=45):
            # Already queued from elsewhere; skip rather than stall the run.
            self._next_query()

    def _finish(self) -> None:
        self.progress.configure(value=100)
        self._markdown = diagnostics.build_markdown(
            self._sections,
            str(self.app.tool.path or ""),
            self.app.ec_access,
            redact_serials=self.redact_var.get(),
        )
        self.preview.set_text(self._markdown)
        self.collect_button.state(["!disabled"])
        self.save_button.state(["!disabled"])
        self.copy_button.state(["!disabled"])

        failed = sum(1 for s in self._sections if s.command and not s.ok)
        note = f"{len(self._sections)} sections collected"
        if failed:
            note += f", {failed} returned an error"
        if not self.app.ec_access:
            note += ". No EC access, so EC sections are likely empty."
        self.diag_status.configure(text=note)

    def _save(self) -> None:
        zip_it = self.include_logs_var.get()
        stamp = time.strftime("%Y%m%d-%H%M")
        path = filedialog.asksaveasfilename(
            parent=self,
            title="Save diagnostics",
            defaultextension=".zip" if zip_it else ".md",
            filetypes=[("Zip archive", "*.zip")] if zip_it else [("Markdown", "*.md"), ("All files", "*.*")],
            initialfile=f"framework-diagnostics-{stamp}.{'zip' if zip_it else 'md'}",
        )
        if not path:
            return
        try:
            if zip_it:
                logs = sorted(config_module.log_dir().glob("*.log*"))
                diagnostics.write_bundle(Path(path), self._markdown, logs)
            else:
                Path(path).write_text(self._markdown, encoding="utf-8")
            self.diag_status.configure(text=f"Saved to {Path(path).name}")
        except OSError as exc:
            messagebox.showerror(__app_name__, f"Could not save: {exc}", parent=self)

    def _copy(self) -> None:
        self.clipboard_clear()
        self.clipboard_append(self._markdown)
        self.diag_status.configure(text="Copied to clipboard.")
