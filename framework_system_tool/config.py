"""Settings persistence and application paths.

Config lives in %APPDATA%\\FrameworkSystemTool on Windows and
~/.config/framework-system-tool elsewhere. Logs sit alongside it.
"""

from __future__ import annotations

import json
import logging
import logging.handlers
import os
import platform
import sys
import threading
from pathlib import Path
from typing import Any

APP_DIR_NAME = "FrameworkSystemTool"
CONFIG_FILENAME = "config.json"
LOG_FILENAME = "framework-system-tool.log"

DEFAULTS: dict[str, Any] = {
    # Absolute path to framework_tool(.exe). Empty means auto-discover.
    "tool_path": "",
    # Driver passed to --driver. Empty means let the tool decide.
    # Windows builds generally want "windows"; Linux wants "cros-ec" or "portio".
    "driver": "",
    # Seconds between cheap psutil polls. 0 disables live updating.
    "fast_interval": 2,
    # Seconds between framework_tool polls. Kept deliberately slower: every
    # call spawns a process and touches the EC.
    "slow_interval": 10,
    "theme": "framework-light",
    "geometry": "1080x760",
    "last_charge_limit": 80,
    "confirm_writes": True,
    # Show commands and timings in the Log panel.
    "verbose_logging": False,
    # Time-series recording.
    "record_history": True,
    "history_interval": 120,
    "history_retention_days": 180,
    # Named setting bundles. Empty means load the built-in defaults.
    "profiles": [],
    "active_profile": "",
    # The update check is the only thing that touches the network, so it is
    # opt-in and remembered once granted.
    "allow_network": False,
    # Check this application's own releases once a day at start-up. Its own
    # opt-in (Settings), on top of allow_network: users who allowed the
    # network before 2.3.0 agreed to a manual check only.
    "check_app_updates": False,
    "last_app_update_check": 0,
    # 0 means detect from the display.
    "ui_scale": 0,
    # Linux only: "pkexec", "sudo", or empty to run framework_tool unprivileged.
    "privilege_helper": "",
}


def app_data_dir() -> Path:
    if platform.system() == "Windows":
        base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        return Path(base) / APP_DIR_NAME
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg) if xdg else Path.home() / ".config"
    return base / "framework-system-tool"


def log_dir() -> Path:
    return app_data_dir() / "logs"


def bundle_dir() -> Path:
    """Directory holding bundled resources.

    Under PyInstaller (6.x, onefile or onedir) this is sys._MEIPASS, which for
    onedir is the _internal folder beside the exe. Running from source it is
    the package directory's parent.
    """
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        return Path(meipass)
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


# Numeric settings that may legitimately be fractional.
_FLOAT_KEYS = {"ui_scale"}


def _coerce(key: str, value: Any) -> Any:
    """Return value converted to the type of DEFAULTS[key], or raise."""
    default = DEFAULTS[key]
    if isinstance(default, bool):
        if isinstance(value, bool):
            return value
        raise TypeError("expected true or false")
    if isinstance(default, int):
        if isinstance(value, bool):
            raise TypeError("expected a number")
        number = float(value)  # accepts 10, 10.0 and "10"; rejects "10s"
        if number < 0:
            raise ValueError("expected a positive number")
        return number if key in _FLOAT_KEYS else int(number)
    if isinstance(default, str):
        if value is None:
            raise TypeError("expected text")
        return str(value)
    if isinstance(default, list):
        if not isinstance(value, list):
            raise TypeError("expected a list")
        return value
    return value


class Config:
    """Thread-safe JSON-backed settings store."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or (app_data_dir() / CONFIG_FILENAME)
        self._lock = threading.Lock()
        self._data: dict[str, Any] = dict(DEFAULTS)
        self.load()

    def load(self) -> None:
        try:
            with self.path.open("r", encoding="utf-8") as fh:
                stored = json.load(fh)
            if isinstance(stored, dict):
                # Merge rather than replace so new defaults appear on upgrade.
                # Values are checked against each default's type: a
                # hand-edited "slow_interval": "10s" used to raise inside a
                # timer and silently stop all EC polling for the session.
                for key, value in stored.items():
                    if key not in DEFAULTS:
                        continue
                    try:
                        self._data[key] = _coerce(key, value)
                    except (TypeError, ValueError):
                        logging.getLogger(__name__).warning(
                            "Ignoring bad config value %s=%r, using %r", key, value, DEFAULTS[key]
                        )
        except FileNotFoundError:
            pass
        except (json.JSONDecodeError, OSError) as exc:
            logging.getLogger(__name__).warning("Could not read config: %s", exc)

    def save(self) -> None:
        with self._lock:
            snapshot = dict(self._data)
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            with tmp.open("w", encoding="utf-8") as fh:
                json.dump(snapshot, fh, indent=2)
            tmp.replace(self.path)
        except OSError as exc:
            logging.getLogger(__name__).warning("Could not write config: %s", exc)

    def get(self, key: str, default: Any = None) -> Any:
        with self._lock:
            return self._data.get(key, DEFAULTS.get(key, default))

    def set(self, key: str, value: Any) -> None:
        with self._lock:
            self._data[key] = value

    def __getitem__(self, key: str) -> Any:
        return self.get(key)

    def __setitem__(self, key: str, value: Any) -> None:
        self.set(key, value)


def configure_logging(verbose: bool = False) -> Path:
    """Set up rotating file logging plus stderr when not frozen."""
    directory = log_dir()
    try:
        directory.mkdir(parents=True, exist_ok=True)
    except OSError:
        directory = Path.home()
    logfile = directory / LOG_FILENAME

    root = logging.getLogger()
    root.setLevel(logging.DEBUG if verbose else logging.INFO)
    for handler in list(root.handlers):
        root.removeHandler(handler)

    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s")

    try:
        fh = logging.handlers.RotatingFileHandler(
            logfile, maxBytes=512 * 1024, backupCount=3, encoding="utf-8"
        )
        fh.setFormatter(fmt)
        root.addHandler(fh)
    except OSError:
        pass

    # A windowed PyInstaller build has no usable stdio, so only add a stream
    # handler when there is a console to write to.
    if sys.stderr is not None and not getattr(sys, "frozen", False):
        sh = logging.StreamHandler()
        sh.setFormatter(fmt)
        root.addHandler(sh)

    return logfile
