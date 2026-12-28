"""Host pages and their sysinfo sources, from the first run on real hardware
(Framework 13 AMD, Fedora 44 KDE on Wayland at 135%).

Everything the OS would report is stubbed, so this runs the same on any
machine. framework_tool is the mock serving the Fedora captures, with no
privilege helper, so nothing here reaches a real EC.
"""
import os
import sys
import tempfile
import time
from pathlib import Path

CFG = tempfile.mkdtemp(prefix="fwcfg-")
os.environ["APPDATA"] = CFG
os.environ["XDG_CONFIG_HOME"] = CFG
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
os.environ["FWTOOL_MOCK_REAL"] = str(HERE / "real_output" / "fedora")

from collections import namedtuple  # noqa: E402

from framework_system_tool import hidpi, sysinfo  # noqa: E402

fails = []


def check(name, ok, detail=""):
    print(f"  {'ok  ' if ok else 'FAIL'} {name}" + ("" if ok else f": {detail}"))
    if not ok:
        fails.append(name)


# --- sysinfo, no window ------------------------------------------------------

cpuinfo = Path(CFG) / "cpuinfo"
cpuinfo.write_text(
    "processor\t: 0\nvendor_id\t: AuthenticAMD\n"
    "model name\t: AMD Ryzen 7 7840U w/ Radeon  780M Graphics\n\nprocessor\t: 1\n"
)
# Model Linux here: on Windows cpu_model() reads the registry instead.
_was_windows, sysinfo.IS_WINDOWS = sysinfo.IS_WINDOWS, False
check("cpu model from /proc/cpuinfo",
      sysinfo.cpu_model(cpuinfo) == "AMD Ryzen 7 7840U w/ Radeon 780M Graphics", sysinfo.cpu_model(cpuinfo))
empty = Path(CFG) / "none"
check("cpu model falls back without cpuinfo", isinstance(sysinfo.cpu_model(empty), str) and sysinfo.cpu_model(empty))
sysinfo.IS_WINDOWS = _was_windows

Part = namedtuple("Part", "device mountpoint fstype opts")
Usage = namedtuple("Usage", "total used free percent")
real_parts, real_usage = sysinfo.psutil.disk_partitions, sysinfo.psutil.disk_usage
sysinfo.psutil.disk_partitions = lambda all=False: [
    Part("/dev/nvme0n1p6", "/", "btrfs", ""),
    Part("/dev/nvme0n1p6", "/home", "btrfs", ""),
    Part("/dev/nvme0n1p5", "/boot", "ext4", ""),
    Part("/dev/nvme0n1p1", "/boot/efi", "vfat", ""),
]
sysinfo.psutil.disk_usage = lambda m: (
    Usage(1_000_000_000, 400_000_000, 600_000_000, 40.0) if m in ("/", "/home") else Usage(1_000_000, 1, 999_999, 1.0)
)
rows = sysinfo.disk_rows()
sysinfo.psutil.disk_partitions, sysinfo.psutil.disk_usage = real_parts, real_usage
check("one row per volume", len(rows) == 3, rows)
check("subvolume mounts listed together", rows and rows[0][1] == "/, /home", rows[:1])

check("Xft.dpi parsed", hidpi.xft_dpi("Xft.antialias:\t1\nXft.dpi:\t129\n") == 129.0)
check("no Xft.dpi", hidpi.xft_dpi("Xft.antialias:\t1\n") is None)
check("nonsense Xft.dpi ignored", hidpi.xft_dpi("Xft.dpi:\tlots\n") is None)

# --- GUI ---------------------------------------------------------------------

from framework_system_tool.config import Config  # noqa: E402

cfg = Config()
assert str(cfg.path).startswith(CFG), cfg.path
cfg.set("tool_path", str(HERE / "mock_framework_tool.py"))
cfg.set("privilege_helper", "none")  # never escalate to the real EC
cfg.set("slow_interval", 0)
cfg.set("fast_interval", 1)
cfg.set("confirm_writes", False)

# KDE at 135% under XWayland: Tk measures 96 DPI, Xft.dpi says 129.
real_xrdb = hidpi.read_xresources
hidpi.read_xresources = lambda: "Xft.dpi:\t129\n"
hidpi.IS_LINUX_X = True

from framework_system_tool.app import Application  # noqa: E402

app = Application(cfg)
app.update()


def settle(seconds):
    end = time.time() + seconds
    while time.time() < end:
        app.update()
        time.sleep(0.02)


def until(cond, limit=10.0):
    end = time.monotonic() + limit
    while time.monotonic() < end:
        settle(0.1)
        if cond():
            return True
    return False


def label(grid, key):
    row = grid._rows.get(key)
    return row.cget("text") if row is not None else None


check("desktop scale detected", abs(app.ui_scale - 129 / 96) < 0.01, app.ui_scale)
hidpi.read_xresources = real_xrdb

settings = app._pages["SettingsPage"]
app.show("SettingsPage"); settle(0.3)
note = settings.scale_note.cget("text")
check("scale note says what was detected", "1.34x" in note, note)
check("scale note makes no display-move claim", "moves" not in note, note)

# GPU: every field follows the live reading, not only load and temperature.
reading = {"power": "5.2 W"}
real_gpus = sysinfo.gpu_info
sysinfo.gpu_info = lambda: [sysinfo.GpuInfo(
    name="card1 (amdgpu)", driver="amdgpu", load="3%", temperature="34 C",
    extra={"Power draw": reading["power"], "Core clock": "800 MHz"},
)]
real_live = sysinfo.gpu_has_live_data
sysinfo.gpu_has_live_data = lambda: True
gp = app._pages["GraphicsPage"]
app.show("GraphicsPage")
until(lambda: gp._grids)
reading["power"] = "9.8 W"
gp.refresh_fast(); settle(0.2)
check("gpu power is live", gp._grids and label(gp._grids[0], "Power draw") == "9.8 W",
      gp._grids and label(gp._grids[0], "Power draw"))
sysinfo.gpu_info, sysinfo.gpu_has_live_data = real_gpus, real_live

cpu = app._pages["CpuMemoryPage"]
app.show("CpuMemoryPage"); settle(0.3)
check("cpu model shown", label(cpu.cpu_grid, "Model") not in (None, "", "Unknown", "-"), label(cpu.cpu_grid, "Model"))

# Fingerprint LED, against the Fedora captures.
ct = app._pages["ControlsPage"]
app.show("ControlsPage"); ct.refresh_slow()
check("fp brightness read", until(lambda: label(ct.fp_grid, "Brightness") == "55%"), label(ct.fp_grid, "Brightness"))
check("no Requested row when not reported", label(ct.fp_grid, "Requested") is None, label(ct.fp_grid, "Requested"))
# This EC answers a percentage with InvalidVersion (captured as fp-brightness_55.txt).
ct.fp_var.set(55)
ct._set_fp_brightness()
check("percentage refusal hides the slider",
      until(lambda: not ct.fp_pct_row.winfo_ismapped() and ct.fp_pct_note.winfo_ismapped()),
      (ct.fp_pct_row.winfo_ismapped(), ct.fp_pct_note.winfo_ismapped()))
check("refusal explains the level control", "level" in ct.fp_pct_note.cget("text").lower(), ct.fp_pct_note.cget("text"))

# Icons. A pipx or pip install ships only the package, so the window icon
# must live inside it; KDE ties the window to the menu entry by WM class.
import tomllib  # noqa: E402

from framework_system_tool import app as app_mod  # noqa: E402

pkg = Path(app_mod.__file__).resolve().parent
check("window icon set", getattr(app, "_icon_image", None) is not None)
check("window icon inside the package", app_mod.WINDOW_ICON.is_file() and pkg in app_mod.WINDOW_ICON.parents,
      app_mod.WINDOW_ICON)
pyproject = tomllib.loads((HERE.parent / "pyproject.toml").read_text())
pkg_data = pyproject.get("tool", {}).get("setuptools", {}).get("package-data", {}).get("framework_system_tool", [])
check("package data includes the icon", any(Path("assets/app.png").match(g) for g in pkg_data), pkg_data)
entry = (HERE.parent / "packaging" / "linux" / "framework-system-tool.desktop").read_text()
wm = [ln.split("=", 1)[1] for ln in entry.splitlines() if ln.startswith("StartupWMClass=")]
check("menu entry names the window class", wm == [app.winfo_class()], (wm, app.winfo_class()))

app.queue.shutdown()
app.destroy()
print("\nHOST TESTS PASSED" if not fails else f"\nFAILED: {fails}")
sys.exit(1 if fails else 0)
