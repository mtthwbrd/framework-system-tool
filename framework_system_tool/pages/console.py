"""EC console output, including live follow."""

from __future__ import annotations

import queue
import threading
from pathlib import Path
from tkinter import filedialog, ttk

from ..fwtool import Result
from ..widgets import ConsoleText
from .base import Page


class ConsolePage(Page):
    title = "EC console"
    subtitle = "Log output from the embedded controller"
    requires = ("console",)

    def build(self) -> None:
        card = self.stacked_card("Console", "framework_tool --console")

        toolbar = ttk.Frame(card.content, style="Card.TFrame")
        toolbar.pack(fill="x", pady=(0, 10))
        self.recent_button = ttk.Button(toolbar, text="Read recent", command=self._read_recent)
        self.recent_button.pack(side="left", padx=(0, 8))
        self.follow_button = ttk.Button(
            toolbar, text="Start following", style="Accent.TButton", command=self._toggle_follow
        )
        self.follow_button.pack(side="left", padx=(0, 8))
        ttk.Button(toolbar, text="Clear", command=lambda: self.output.clear()).pack(side="left", padx=(0, 8))
        ttk.Button(toolbar, text="Save to file", command=self._save).pack(side="left")

        self.status = ttk.Label(toolbar, text="Idle", style="Muted.TLabel")
        self.status.pack(side="right")

        self.output = ConsoleText(card.content, self.palette, height=24, max_lines=6000)
        self.output.pack(fill="both", expand=True)
        self.track_table(self.output)

        ttk.Label(
            card.content,
            text=(
                "The EC log is a ring buffer, so 'read recent' returns whatever it still holds. "
                "Following keeps a process open until you stop it."
            ),
            style="Muted.TLabel",
            wraplength=560,
            justify="left",
        ).pack(anchor="w", pady=(10, 0))

        self._process = None
        self._reader: threading.Thread | None = None
        self._lines: queue.Queue[str | None] = queue.Queue()
        self._following = False

    def on_show(self) -> None:
        super().on_show()
        self._pump()

    def on_hide(self) -> None:
        super().on_hide()
        self._stop_follow()

    def refresh_slow(self) -> None:
        # Deliberately not polled. The console is an explicit action, because
        # every read pulls the EC buffer and following holds a process open.
        return

    # -- one-shot read

    def _read_recent(self) -> None:
        self.status.configure(text="Reading")
        self.recent_button.state(["disabled"])

        def done(result: Result) -> None:
            self.recent_button.state(["!disabled"])
            self.output.set_text(result.text if result.ok else self.app.explain_failure(result))
            self.status.configure(text="Idle")

        self.submit("console:recent", ["--console", "recent"], done, timeout=30)

    # -- follow

    def _toggle_follow(self) -> None:
        if self._following:
            self._stop_follow()
        else:
            self._start_follow()

    def _start_follow(self) -> None:
        # Follow keeps its own framework_tool polling the EC outside the
        # command lock. That is fine for reads but not alongside the fan
        # curve's writes, so the two are mutually exclusive.
        if self.app.fan_curve.running:
            self.status.configure(text="Stop the fan curve before following the console.")
            return
        try:
            self._process = self.app.tool.stream(["--console", "follow"])
        except (OSError, FileNotFoundError, PermissionError) as exc:
            self.status.configure(text=str(exc))
            return
        self.app.console_following = True

        self._following = True
        self.follow_button.configure(text="Stop following")
        self.status.configure(text="Following")

        def reader() -> None:
            try:
                assert self._process is not None and self._process.stdout is not None
                for line in self._process.stdout:
                    self._lines.put(line.rstrip("\n"))
            except Exception:  # noqa: BLE001 - the pipe closing is normal on stop
                pass
            finally:
                self._lines.put(None)

        self._reader = threading.Thread(target=reader, name="ec-console", daemon=True)
        self._reader.start()

    def _stop_follow(self) -> None:
        self._following = False
        self.follow_button.configure(text="Start following")
        self.status.configure(text="Idle")
        self.app.console_following = False
        process, self._process = self._process, None
        if process is not None:
            # Closing the pipe makes the tool exit on its next write, which
            # works even under pkexec where it runs as root and terminate()
            # is refused. terminate() then covers the unprivileged case.
            try:
                if process.stdout is not None:
                    process.stdout.close()
            except OSError:
                pass
            try:
                process.terminate()
                process.wait(timeout=2)
            except (OSError, PermissionError, Exception):  # noqa: BLE001
                pass

    def _pump(self) -> None:
        """Move console lines onto the Tk thread. Reschedules itself while visible."""
        drained = 0
        while drained < 200:
            try:
                line = self._lines.get_nowait()
            except queue.Empty:
                break
            if line is None:
                if self._following:
                    self._stop_follow()
                    self.status.configure(text="Stream ended")
                break
            self.output.append(line)
            drained += 1
        if self.visible:
            self.after(150, self._pump)

    def _save(self) -> None:
        path = filedialog.asksaveasfilename(
            parent=self,
            title="Save EC console output",
            defaultextension=".log",
            filetypes=[("Log files", "*.log"), ("Text files", "*.txt"), ("All files", "*.*")],
            initialfile="ec-console.log",
        )
        if not path:
            return
        try:
            Path(path).write_text(self.output.get_text(), encoding="utf-8")
            self.status.configure(text=f"Saved to {Path(path).name}")
        except OSError as exc:
            self.status.configure(text=f"Could not save: {exc}")
