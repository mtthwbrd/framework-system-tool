"""Platform facts shared by the modules that start processes."""

from __future__ import annotations

import platform
import subprocess

IS_WINDOWS = platform.system() == "Windows"


def no_window_kwargs() -> dict:
    """Stop a console window flashing on every call under a windowed build."""
    if not IS_WINDOWS:
        return {}
    startupinfo = subprocess.STARTUPINFO()
    startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startupinfo.wShowWindow = subprocess.SW_HIDE
    return {"startupinfo": startupinfo, "creationflags": subprocess.CREATE_NO_WINDOW}
