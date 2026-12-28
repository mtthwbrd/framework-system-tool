"""Host telemetry that does not come from the EC.

psutil is the only hard dependency. GPU data comes from CIM on Windows and
sysfs on Linux, because GPUtil only ever worked with NVIDIA hardware (it
shells out to nvidia-smi) and has had no release since 2019, so on a Ryzen
7040 with a Radeon 780M it reports nothing at all.
"""

from __future__ import annotations

import json
import logging
import platform
import socket
import subprocess
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import psutil

from .compat import IS_WINDOWS, no_window_kwargs

log = logging.getLogger(__name__)

AF_LINK = getattr(psutil, "AF_LINK", None)



def human_bytes(value: float, suffix: str = "B") -> str:
    for unit in ("", "K", "M", "G", "T"):
        if abs(value) < 1024.0:
            return f"{value:.1f} {unit}{suffix}".replace(" B", " B")
        value /= 1024.0
    return f"{value:.1f} P{suffix}"


def human_seconds(seconds: float | int | None) -> str:
    if seconds is None:
        return "Unknown"
    if seconds == psutil.POWER_TIME_UNLIMITED:
        return "On AC power"
    if seconds == psutil.POWER_TIME_UNKNOWN or seconds < 0:
        return "Estimating"
    minutes, _ = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}h {minutes:02d}m"


# --- CPU / memory -----------------------------------------------------------


class CpuSampler:
    """Wraps psutil's CPU counters.

    psutil.cpu_percent() with no interval is a delta against the previous
    call, so the first reading after import is always 0.0. Priming at
    construction and then polling on a timer means the first thing the user
    sees is a real number.
    """

    def __init__(self) -> None:
        psutil.cpu_percent(interval=None)
        psutil.cpu_percent(interval=None, percpu=True)
        self._primed_at = time.monotonic()

    @property
    def ready(self) -> bool:
        return (time.monotonic() - self._primed_at) > 0.2

    def overall(self) -> float:
        return psutil.cpu_percent(interval=None)

    def per_core(self) -> list[float]:
        return psutil.cpu_percent(interval=None, percpu=True)

    @staticmethod
    def frequency() -> tuple[float | None, float | None]:
        try:
            freq = psutil.cpu_freq()
        except (NotImplementedError, AttributeError, OSError):
            return None, None
        if not freq:
            return None, None
        return freq.current, freq.max or None


def memory_summary() -> dict[str, str]:
    vm = psutil.virtual_memory()
    sm = psutil.swap_memory()
    return {
        "Total": human_bytes(vm.total),
        "Used": f"{human_bytes(vm.used)} ({vm.percent:.0f}%)",
        "Available": human_bytes(vm.available),
        "Swap total": human_bytes(sm.total),
        "Swap used": f"{human_bytes(sm.used)} ({sm.percent:.0f}%)",
    }


# --- Disks ------------------------------------------------------------------


def disk_rows() -> list[tuple[str, ...]]:
    # One row per volume. Btrfs subvolumes (/ and /home on Fedora) and bind
    # mounts are the same device with the same usage, so list their mount
    # points together instead of repeating the volume.
    volumes: dict[tuple, list] = {}
    for part in psutil.disk_partitions(all=False):
        try:
            usage = psutil.disk_usage(part.mountpoint)
        except (PermissionError, OSError):
            # Empty card readers and unmounted volumes raise here.
            continue
        key = (part.device, part.fstype, usage.total)
        if key in volumes:
            volumes[key][0].append(part.mountpoint)
        else:
            volumes[key] = [[part.mountpoint], part, usage]
    return [
        (
            part.device,
            ", ".join(mounts),
            part.fstype,
            human_bytes(usage.total),
            human_bytes(usage.used),
            human_bytes(usage.free),
            f"{usage.percent:.0f}%",
        )
        for mounts, part, usage in volumes.values()
    ]


# --- Network ----------------------------------------------------------------


def network_rows() -> list[tuple[str, ...]]:
    """Interface table.

    The address family must be compared against the socket constants, not
    against str(family). Python 3.11 changed IntEnum.__str__ to return the
    integer, so the old string comparison silently matched nothing and every
    interface showed N/A.
    """
    stats = psutil.net_if_stats()
    counters = psutil.net_io_counters(pernic=True)
    rows: list[tuple[str, ...]] = []

    for name, addresses in psutil.net_if_addrs().items():
        ipv4 = netmask = ipv6 = mac = ""
        for addr in addresses:
            if addr.family == socket.AF_INET:
                ipv4 = addr.address or ""
                netmask = addr.netmask or ""
            elif addr.family == socket.AF_INET6:
                if not ipv6:
                    ipv6 = (addr.address or "").split("%")[0]
            elif AF_LINK is not None and addr.family == AF_LINK:
                mac = addr.address or ""

        stat = stats.get(name)
        state = "Up" if stat and stat.isup else "Down"
        speed = f"{stat.speed} Mb/s" if stat and stat.speed else ""
        io = counters.get(name)
        traffic = f"{human_bytes(io.bytes_sent)} / {human_bytes(io.bytes_recv)}" if io else ""

        rows.append((name, state, ipv4, netmask, ipv6, mac, speed, traffic))

    rows.sort(key=lambda r: (r[1] != "Up", not r[2], r[0]))
    return rows


# --- Battery ----------------------------------------------------------------


@dataclass
class BatterySnapshot:
    present: bool = False
    percent: float | None = None
    plugged: bool | None = None
    seconds_left: int | None = None

    @property
    def state(self) -> str:
        if not self.present:
            return "No battery detected"
        if self.plugged and (self.percent or 0) >= 99:
            return "Full, on AC"
        if self.plugged:
            return "Charging"
        return "Discharging"


def battery_snapshot() -> BatterySnapshot:
    try:
        battery = psutil.sensors_battery()
    except (AttributeError, OSError):
        return BatterySnapshot()
    if battery is None:
        return BatterySnapshot()
    return BatterySnapshot(True, battery.percent, battery.power_plugged, battery.secsleft)


# --- Platform detail --------------------------------------------------------


def _powershell_json(command: str, timeout: float = 12.0):
    """Run a PowerShell snippet and parse its JSON output.

    Windows PowerShell 5.1 writes stdout in the OEM code page unless told
    otherwise, which mangles anything non-ASCII, so force UTF-8 first. This
    starts a new powershell.exe each time (around a second cold), so callers
    must cache the result and never call it from the Tk thread.
    """
    command = "[Console]::OutputEncoding=[Text.Encoding]::UTF8; " + command
    try:
        completed = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", command],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
            **no_window_kwargs(),
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        log.debug("PowerShell query failed: %s", exc)
        return None
    body = (completed.stdout or "").strip()
    if not body:
        return None
    try:
        return json.loads(body)
    except json.JSONDecodeError:
        return None


def cpu_model(cpuinfo: Path = Path("/proc/cpuinfo")) -> str:
    """The processor's marketing name.

    platform.processor() is empty on Linux and only "AMD64 Family 25 ..." on
    Windows, so read /proc/cpuinfo or the registry instead.
    """
    if IS_WINDOWS:
        try:
            import winreg
            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0"
            ) as key:
                name = str(winreg.QueryValueEx(key, "ProcessorNameString")[0])
            if name.strip():
                return " ".join(name.split())
        except OSError:
            pass
    else:
        try:
            for line in cpuinfo.read_text(encoding="utf-8", errors="replace").splitlines():
                key, _, value = line.partition(":")
                if key.strip() == "model name" and value.strip():
                    return " ".join(value.split())
        except OSError:
            pass
    return platform.processor() or platform.uname().machine or "Unknown"


def system_summary() -> dict[str, str]:
    uname = platform.uname()
    boot = datetime.fromtimestamp(psutil.boot_time())
    uptime = datetime.now() - boot
    hours, remainder = divmod(int(uptime.total_seconds()), 3600)
    days, hours = divmod(hours, 24)

    info = {
        "Operating system": f"{uname.system} {uname.release}",
        "Build": uname.version,
        "Hostname": uname.node,
        "Architecture": uname.machine,
        "Processor": cpu_model(),
        "Booted": boot.strftime("%d %b %Y, %H:%M"),
        "Uptime": f"{days}d {hours}h {remainder // 60 % 60}m",
        "Python": platform.python_version(),
    }

    if not IS_WINDOWS:
        try:
            release = Path("/etc/os-release").read_text(encoding="utf-8")
            for line in release.splitlines():
                if line.startswith("PRETTY_NAME="):
                    info["Distribution"] = line.split("=", 1)[1].strip().strip('"')
                    break
        except OSError:
            pass
    return info


_cache_lock = threading.Lock()
_identity_cache: dict[str, str] | None = None
_windows_gpu_cache: list | None = None


def firmware_identity() -> dict[str, str]:
    """Board and BIOS identity from the OS rather than the EC.

    framework_tool's --info only works under UEFI, so on a booted OS this is
    the route to model, serial and BIOS date. None of it changes while the
    machine is running, so it is read once per session. On Windows the first
    call costs a PowerShell start: call it from a background thread (see
    Application.run_background).
    """
    global _identity_cache
    with _cache_lock:
        if _identity_cache is None:
            _identity_cache = _read_firmware_identity()
        return dict(_identity_cache)


def _read_firmware_identity() -> dict[str, str]:
    out: dict[str, str] = {}
    if IS_WINDOWS:
        data = _powershell_json(
            "$cs = Get-CimInstance Win32_ComputerSystem; "
            "$bios = Get-CimInstance Win32_BIOS; "
            "$bb = Get-CimInstance Win32_BaseBoard; "
            "[pscustomobject]@{Manufacturer=$cs.Manufacturer; Model=$cs.Model; "
            "SystemFamily=$cs.SystemFamily; BiosVersion=$bios.SMBIOSBIOSVersion; "
            "BiosDate=$(if ($bios.ReleaseDate) { $bios.ReleaseDate.ToString('yyyy-MM-dd') }); "
            "SerialNumber=$bios.SerialNumber; "
            "Board=$bb.Product; BoardSerial=$bb.SerialNumber} | ConvertTo-Json"
        )
        if isinstance(data, dict):
            mapping = {
                "Manufacturer": "Manufacturer",
                "Model": "Model",
                "SystemFamily": "Family",
                "Board": "Mainboard",
                "BiosVersion": "BIOS version",
                "BiosDate": "BIOS date",
                "SerialNumber": "System serial",
                "BoardSerial": "Mainboard serial",
            }
            for source, label in mapping.items():
                value = data.get(source)
                if value:
                    out[label] = str(value)
    else:
        dmi = Path("/sys/class/dmi/id")
        mapping = {
            "sys_vendor": "Manufacturer",
            "product_name": "Model",
            "product_family": "Family",
            "board_name": "Mainboard",
            "bios_version": "BIOS version",
            "bios_date": "BIOS date",
        }
        for filename, label in mapping.items():
            try:
                value = (dmi / filename).read_text(encoding="utf-8").strip()
            except OSError:
                continue
            if value:
                out[label] = value
    return out


# --- GPU --------------------------------------------------------------------


@dataclass
class GpuInfo:
    name: str = "Unknown"
    driver: str = ""
    vram_total: str = ""
    vram_used: str = ""
    load: str = ""
    temperature: str = ""
    extra: dict[str, str] = field(default_factory=dict)


def _read_sysfs(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return None


def _linux_gpus() -> list[GpuInfo]:
    gpus: list[GpuInfo] = []
    drm = Path("/sys/class/drm")
    if not drm.is_dir():
        return gpus
    for card in sorted(drm.glob("card[0-9]")):
        device = card / "device"
        info = GpuInfo()

        try:
            uevent = (device / "uevent").read_text(encoding="utf-8")
            for line in uevent.splitlines():
                if line.startswith("DRIVER="):
                    info.driver = line.split("=", 1)[1]
                elif line.startswith("PCI_ID="):
                    info.extra["PCI ID"] = line.split("=", 1)[1]
        except OSError:
            continue

        info.name = f"{card.name} ({info.driver or 'unknown driver'})"

        busy = _read_sysfs(device / "gpu_busy_percent")
        if busy:
            info.load = f"{busy}%"
        total = _read_sysfs(device / "mem_info_vram_total")
        used = _read_sysfs(device / "mem_info_vram_used")
        if total:
            info.vram_total = human_bytes(int(total))
        if used:
            info.vram_used = human_bytes(int(used))

        for hwmon in sorted((device / "hwmon").glob("hwmon*")) if (device / "hwmon").is_dir() else []:
            try:
                millidegrees = (hwmon / "temp1_input").read_text(encoding="utf-8").strip()
                info.temperature = f"{int(millidegrees) / 1000:.0f} C"
            except (OSError, ValueError):
                pass
            for label, filename in (("Power draw", "power1_average"), ("Core clock", "freq1_input")):
                try:
                    raw = (hwmon / filename).read_text(encoding="utf-8").strip()
                except OSError:
                    continue
                if filename.startswith("power"):
                    info.extra[label] = f"{int(raw) / 1_000_000:.1f} W"
                else:
                    info.extra[label] = f"{int(raw) / 1_000_000:.0f} MHz"
        gpus.append(info)
    return gpus


def _windows_gpus() -> list[GpuInfo]:
    data = _powershell_json(
        "Get-CimInstance Win32_VideoController | Select-Object Name,DriverVersion,"
        "@{n='DriverDate';e={ if ($_.DriverDate) { $_.DriverDate.ToString('yyyy-MM-dd') } }},"
        "AdapterRAM,VideoModeDescription,CurrentRefreshRate,Status,VideoProcessor | ConvertTo-Json"
    )
    if data is None:
        return []
    if isinstance(data, dict):
        data = [data]

    gpus: list[GpuInfo] = []
    for entry in data:
        info = GpuInfo(
            name=str(entry.get("Name") or "Unknown"),
            driver=str(entry.get("DriverVersion") or ""),
        )
        ram = entry.get("AdapterRAM")
        if isinstance(ram, int) and ram > 0:
            # AdapterRAM is a 32-bit field, so it wraps above 4 GB. On shared
            # memory parts it is meaningless anyway, so label it honestly.
            info.vram_total = f"{human_bytes(ram)} (reported)"
        for source, label in (
            ("VideoProcessor", "Processor"),
            ("VideoModeDescription", "Mode"),
            ("CurrentRefreshRate", "Refresh rate"),
            ("DriverDate", "Driver date"),
            ("Status", "Status"),
        ):
            value = entry.get(source)
            if value:
                info.extra[label] = str(value)
        gpus.append(info)
    return gpus


def gpu_info() -> list[GpuInfo]:
    """Graphics adapters.

    Linux reads sysfs, which is cheap and live, so it is re-read every call.
    Windows has no live fields without a vendor library and costs a
    PowerShell start, so its answer is cached for the session. The Graphics
    page used to re-run it every two seconds on the Tk thread.
    """
    global _windows_gpu_cache
    try:
        if not IS_WINDOWS:
            return _linux_gpus()
        with _cache_lock:
            if _windows_gpu_cache is None:
                _windows_gpu_cache = _windows_gpus()
            return list(_windows_gpu_cache)
    except Exception as exc:  # noqa: BLE001 - telemetry must never crash the app
        log.debug("GPU query failed: %s", exc)
        return []


def gpu_has_live_data() -> bool:
    return not IS_WINDOWS


def prewarm() -> None:
    """Fill the Windows caches. Run once from a background thread at startup."""
    firmware_identity()
    gpu_info()


def host_temperatures() -> list[tuple[str, float]]:
    """OS-visible thermal sensors. Linux only, and complementary to --thermal."""
    readings: list[tuple[str, float]] = []
    try:
        sensors = psutil.sensors_temperatures()
    except (AttributeError, OSError):
        return readings
    for chip, entries in (sensors or {}).items():
        for entry in entries:
            label = entry.label or chip
            readings.append((f"{chip}: {label}", entry.current))
    return readings
