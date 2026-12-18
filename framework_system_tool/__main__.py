"""Entry point."""

from __future__ import annotations

import argparse
import logging
import sys
import threading
import traceback

from . import __version__
from .config import Config, configure_logging


def _fatal(message: str) -> None:
    """Report a startup failure in a way the user will actually see.

    A windowed PyInstaller build has no console, so a traceback on stderr goes
    nowhere. Fall back to a message box.
    """
    try:
        import tkinter as tk
        from tkinter import messagebox

        root = tk.Tk()
        root.withdraw()
        messagebox.showerror("Framework System Tool", message)
        root.destroy()
    except Exception:  # noqa: BLE001
        if sys.stderr is not None:
            print(message, file=sys.stderr)


class _ErrorCounter(logging.Handler):
    """Counts ERROR records, so --self-test can fail on any logged exception."""

    def __init__(self) -> None:
        super().__init__(level=logging.ERROR)
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


def _install_error_hooks(log: logging.Logger) -> None:
    """Send every uncaught exception to the log file.

    In a windowed build sys.stderr is None, so Tk callback errors and worker
    thread exceptions otherwise vanish without trace, which is exactly when
    the log is needed.
    """

    def thread_hook(args: threading.ExceptHookArgs) -> None:
        log.error(
            "Unhandled exception in thread %s",
            getattr(args.thread, "name", "?"),
            exc_info=(args.exc_type, args.exc_value, args.exc_traceback),
        )

    threading.excepthook = thread_hook
    sys.excepthook = lambda t, v, tb: log.error("Unhandled exception", exc_info=(t, v, tb))


def _self_test(app, log: logging.Logger, counter: _ErrorCounter) -> None:
    """Open every page, refresh it, then close. Reads only, no writes."""
    keys = list(app._pages)

    def step(index: int) -> None:
        if index < len(keys):
            try:
                app.show(keys[index])
                app._current.refresh_fast()
                app._current.refresh_slow()
            except Exception:  # noqa: BLE001
                log.exception("Self-test failed on %s", keys[index])
            app.after(250, lambda: step(index + 1))
            return
        app.self_test_errors = len(counter.records)
        log.info("Self-test visited %d pages, %d errors", len(keys), app.self_test_errors)
        app._on_close()

    # Give the probe a moment so pages see real capabilities.
    app.after(1500, lambda: step(0))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="framework-system-tool", description=__doc__)
    parser.add_argument("--version", action="version", version=f"Framework System Tool {__version__}")
    parser.add_argument("--verbose", action="store_true", help="Log every command and its timing")
    parser.add_argument("--reset-config", action="store_true", help="Start from default settings")
    parser.add_argument(
        "--self-test",
        action="store_true",
        help="Open every page, then exit. Non-zero on any error. Never writes to hardware or settings.",
    )
    args = parser.parse_args(argv)

    config = Config()
    if args.reset_config:
        try:
            config.path.unlink()
        except OSError:
            pass
        config = Config()
    if args.verbose:
        config.set("verbose_logging", True)
    if args.self_test:
        # In memory only: the self-test must not change the user's settings
        # or add to their recorded history.
        config.save = lambda: None  # type: ignore[method-assign]
        config.set("record_history", False)
        config.set("confirm_writes", True)
        config.set("check_app_updates", False)  # no network during a self-test

    logfile = configure_logging(bool(config.get("verbose_logging", False)) or args.verbose)
    log = logging.getLogger(__name__)
    log.info("Framework System Tool %s starting, logging to %s", __version__, logfile)
    _install_error_hooks(log)
    counter = _ErrorCounter()
    logging.getLogger().addHandler(counter)

    try:
        import psutil  # noqa: F401
    except ImportError:
        _fatal("psutil is not installed.\n\nInstall it with:\n    pip install psutil")
        return 2

    try:
        # Must run before any Tk window exists, so it cannot live in Application.
        from .hidpi import enable_dpi_awareness

        enable_dpi_awareness()

        from .app import Application

        app = Application(config)
        # Tk swallows exceptions raised in callbacks and prints them to
        # stderr, which a windowed build does not have.
        app.report_callback_exception = lambda t, v, tb: log.error("Error in UI callback", exc_info=(t, v, tb))
        if args.self_test:
            app.self_test_errors = -1
            _self_test(app, log, counter)
        app.mainloop()
    except Exception:  # noqa: BLE001
        log.exception("Unhandled error")
        if args.self_test:
            return 1
        _fatal(
            "Framework System Tool hit an unexpected error and closed.\n\n"
            f"{traceback.format_exc(limit=3)}\n\nFull detail is in:\n{logfile}"
        )
        return 1

    if args.self_test:
        errors = getattr(app, "self_test_errors", -1)
        log.info("Self-test %s", "passed" if errors == 0 else f"FAILED ({errors} errors)")
        return 0 if errors == 0 else 1

    pending = getattr(app, "pending_installer", None)
    if pending:
        from . import selfupdate

        installer, sha256 = pending
        try:
            log.info("Starting the installer: %s", installer)
            selfupdate.install(installer, sha256)
        except selfupdate.UpdateError as exc:
            log.error("Update not installed: %s", exc)
            _fatal(f"The update was not installed.\n\n{exc}")
            return 1
        except OSError:
            log.exception("Could not start the installer")
            _fatal(f"The update was downloaded but the installer would not start.\n\nRun it yourself:\n{installer}")
            return 1

    log.info("Exited cleanly")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
