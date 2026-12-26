"""High-DPI handling.

Tk 8.6 has no automatic DPI handling on Windows. Without this the app is
either bitmap-stretched and blurry, or rendered at 96 DPI and tiny, on any
panel above about 150% scaling. The Framework 13's 2256x1504 display is 201
DPI, so this is not an edge case.

Two separate jobs:
  1. Tell Windows we will do our own scaling, before any window exists.
  2. Work out the actual scale factor and apply it to Tk's point-to-pixel
     conversion, so fonts sized in points come out right.

Pixel dimensions (widget widths, canvas sizes, padding) do not follow Tk's
scaling factor, so anything specified in pixels goes through px().
"""

from __future__ import annotations

import ctypes
import logging
import platform

log = logging.getLogger(__name__)

# Tk sizes fonts in points and converts at 72 points per inch.
POINTS_PER_INCH = 72.0
BASELINE_DPI = 96.0

_scale = 1.0
_detected = 1.0

# Tk on Linux is an X11 client, under XWayland on a Wayland desktop. X
# reports a fixed 96 DPI there, so the desktop's scale is invisible to
# winfo_fpixels. KDE and GNOME publish it as Xft.dpi instead.
IS_LINUX_X = platform.system() == "Linux"


def enable_dpi_awareness() -> None:
    """Declare DPI awareness. Must run before the Tk root window is created.

    System-aware, not per-monitor. Tk 8.6 does not handle WM_DPICHANGED, so a
    per-monitor-aware Tk app keeps its original size when dragged to a screen
    with different scaling, with nothing to correct it. System-aware is what
    IDLE uses: crisp on the built-in panel, and Windows bitmap-scales the
    window on a secondary display at a different scale, which is slightly
    soft but correctly sized.
    """
    if platform.system() != "Windows":
        return
    try:
        # oledll, not windll: SetProcessDpiAwareness returns an HRESULT, and
        # only oledll turns a failure code into an exception. Under windll the
        # fallback below never ran. 1 = PROCESS_SYSTEM_DPI_AWARE.
        ctypes.oledll.shcore.SetProcessDpiAwareness(1)
        log.debug("System DPI awareness enabled")
        return
    except (AttributeError, OSError) as exc:
        log.debug("SetProcessDpiAwareness unavailable: %s", exc)
    try:
        if ctypes.windll.user32.SetProcessDPIAware():
            log.debug("System DPI awareness enabled (legacy call)")
    except (AttributeError, OSError) as exc:
        log.debug("SetProcessDPIAware unavailable: %s", exc)


def measure_dpi(widget) -> float:
    """Screen DPI as Tk sees it."""
    try:
        return float(widget.winfo_fpixels("1i"))
    except Exception:  # noqa: BLE001
        return BASELINE_DPI


def read_xresources() -> str:
    """The X resource database, or "" if xrdb is missing or fails."""
    import subprocess
    try:
        return subprocess.run(
            ["xrdb", "-query"], capture_output=True, text=True, timeout=2, check=False
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def xft_dpi(resources: str) -> float | None:
    """Xft.dpi from `xrdb -query` output, if present and sensible."""
    for line in resources.splitlines():
        key, _, value = line.partition(":")
        if key.strip() == "Xft.dpi":
            try:
                dpi = float(value.strip())
            except ValueError:
                return None
            return dpi if 48 <= dpi <= 480 else None
    return None


def detect_dpi(root) -> float:
    """The desktop's DPI: Xft.dpi on Linux when set, else what Tk measures."""
    if IS_LINUX_X:
        dpi = xft_dpi(read_xresources())
        if dpi:
            return dpi
    return measure_dpi(root)


def detected_scale() -> float:
    """The scale detection found, whether or not an override is in use."""
    return _detected


def apply_scaling(root, override: float | None = None) -> float:
    """Set Tk's scaling factor and return the resulting UI scale.

    Returns the multiplier against a 96 DPI baseline, which is what px() uses.
    """
    global _scale, _detected

    detected = detect_dpi(root)
    _detected = max(1.0, min(4.0, detected / BASELINE_DPI))
    dpi = BASELINE_DPI * override if override and override > 0 else detected

    # Below about 1.1 the difference is not worth the rounding artefacts, and
    # above 4 something has gone wrong with the reported DPI.
    scale = max(1.0, min(4.0, dpi / BASELINE_DPI))

    try:
        root.tk.call("tk", "scaling", dpi / POINTS_PER_INCH)
    except Exception as exc:  # noqa: BLE001
        log.debug("Could not set Tk scaling: %s", exc)

    _scale = scale
    log.info("Display DPI %.0f, UI scale %.2f", dpi, scale)
    return scale


def px(value: float) -> int:
    """Convert a design pixel measurement to a device pixel measurement."""
    return max(1, int(round(value * _scale)))
