"""Locating, probing and invoking framework_tool.

Everything that shells out lives here. Calls are serialised through a single
worker thread: EC access is not safe to hammer concurrently, and it keeps the
Tk main loop free.
"""

from __future__ import annotations

import ctypes
import itertools
import logging
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from .compat import IS_WINDOWS, no_window_kwargs
from .config import Config, bundle_dir
from .parsers import ec_error, output_failed, parse_help_flags, tool_version

log = logging.getLogger(__name__)

TOOL_NAMES = ("framework_tool.exe",) if IS_WINDOWS else ("framework_tool", "framework-tool")

# Installed by packaging/linux/install.sh alongside a polkit policy, so only
# the framework_tool call is privileged rather than the whole GUI.
PRIVILEGED_WRAPPER = "/usr/libexec/framework-system-tool-ec"

# Root-owned locations the privileged wrapper will run framework_tool from.
# Kept in step with packaging/linux/framework-system-tool-ec.
SYSTEM_TOOL_PATHS = (
    "/usr/bin/framework_tool",
    "/usr/local/bin/framework_tool",
    "/run/current-system/sw/bin/framework_tool",
    "/snap/bin/framework-tool",
)

# Flags that can brick hardware or that have no business being driven from a
# GUI. Blocked unconditionally, including from the raw command runner and the
# Linux privileged wrapper. thermalset is here because there is no command to
# put the factory thresholds back.
FORBIDDEN_FLAGS = frozenset(
    {
        "flash-ec",
        "flash-ro-ec",
        "flash-rw-ec",
        "flash-gpu-descriptor",
        "flash-gpu-descriptor-file",
        "dump-ec-flash",
        "dp-hdmi-update",
        "pd-reset",
        "pd-disable",
        "pd-enable",
        "reboot-ec",
        "remap-key",
        "thermalset",
        # From the real 0.6.7 --help (tests/real_output/fedora/help.txt).
        "flash-full-ec",
        "flash-stm32-kbd",
        "stm32-kbd-erase",
        "stm32-kbd-reset",
        "stm32-kbd-identify",
        "stm32-kbd-no-verify",
        "stm32-kbd-update-protect",
        "host-command",
        "smartbattery-auth",
        "dump",
        "dump-gpu-descriptor-file",
        "pd-addrs",
        "pd-ports",
        "force",
    }
)
# Short forms of forbidden flags. -f is --force.
FORBIDDEN_SHORT = frozenset("f")

# The Linux root wrapper's allow-list, mirrored so a refusal is explained here
# instead of surfacing as the wrapper's exit 64. test_safety.py keeps the two
# identical.
WRAPPER_FLAGS = frozenset(
    {
        "help", "version", "versions", "esrt", "power", "thermal", "thermalget", "sensors",
        "pdports", "pd-info", "privacy", "intrusion", "inputdeck", "expansion-bay",
        "stylus-battery", "audio-card-info", "dp-hdmi-info", "features", "get-gpio",
        "console", "driver", "verbose",
        "charge-limit", "charge-current-limit", "charge-rate-limit", "kblight",
        "fp-brightness", "fp-led-level", "tablet-mode", "touchscreen-enable",
        "inputdeck-mode", "fansetduty", "fansetrpm", "autofanctrl",
        "haptic-intensity", "click-force", "rgbkbd", "ec-hib-delay",
    }
)
WRAPPER_SHORT = ("-v", "-vv", "-vvv", "-h")

# Flags that change hardware state when given a value. Used to give writes
# priority over routine reads.
WRITE_FLAGS = frozenset(
    {
        "charge-limit",
        "charge-current-limit",
        "charge-rate-limit",
        "kblight",
        "fp-brightness",
        "fp-led-level",
        "tablet-mode",
        "touchscreen-enable",
        "inputdeck-mode",
        "fansetduty",
        "fansetrpm",
        "autofanctrl",
        "haptic-intensity",
        "click-force",
        "rgbkbd",
        "ec-hib-delay",
    }
)

# Job priorities for CommandQueue. Lower runs first. Fan control must never
# wait behind a 40-second --versions call.
PRIORITY_WRITE = 5
PRIORITY_READ = 10


def forbidden_flag(args: Iterable[str]) -> str | None:
    """The first forbidden flag in args, or None.

    clap accepts "--flag value" and "--flag=value", so compare the flag name
    only. Checking whole arguments let "--flash-ec=fw.bin" straight through.
    """
    for arg in args:
        arg = str(arg)
        if arg.startswith("--"):
            name = arg[2:].split("=", 1)[0]
            # Any flashing flag, including ones a later release adds.
            if name in FORBIDDEN_FLAGS or name.startswith("flash-"):
                return f"--{name}"
        elif arg.startswith("-") and len(arg) > 1:
            # Bundled short flags: "-vf" includes -f.
            hit = next((c for c in arg[1:] if c in FORBIDDEN_SHORT), None)
            if hit:
                return f"-{hit}"
    return None


def wrapper_refusal(args: Iterable[str]) -> str | None:
    """The first argument the Linux root wrapper would refuse, or None.

    Mirrors the wrapper's checks exactly: long flags must be in its list,
    short flags only -v, -vv, -vvv and -h, and anything else is a value.
    """
    for arg in args:
        arg = str(arg)
        if arg.startswith("--"):
            name = arg[2:].split("=", 1)[0]
            if name not in WRAPPER_FLAGS:
                return f"--{name}"
        elif arg.startswith("-") and arg not in WRAPPER_SHORT:
            return arg
    return None


# --- Elevation --------------------------------------------------------------


def is_elevated() -> bool:
    """True when the process can talk to the EC.

    Windows needs Administrator for the EC driver. Linux needs root for both
    the portio and cros-ec paths.
    """
    if IS_WINDOWS:
        try:
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        except Exception:  # noqa: BLE001 - any failure means assume not elevated
            return False
    try:
        return os.geteuid() == 0
    except AttributeError:
        return False


def relaunch_elevated() -> bool:
    """Restart this process with elevation. Returns True if the request went out.

    The installed exe already requests elevation in its manifest, so this is
    mainly for running from source. Under "python -m framework_system_tool",
    sys.argv[0] is the package's __main__.py, which cannot be run as a plain
    script (relative imports), so relaunch with -m instead.
    """
    if not IS_WINDOWS:
        return False
    try:
        if getattr(sys, "frozen", False):
            executable, args = sys.executable, sys.argv[1:]
        else:
            executable, args = sys.executable, ["-m", "framework_system_tool", *sys.argv[1:]]
        params = subprocess.list2cmdline(args)
        rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", executable, params, None, 1)
        return int(rc) > 32
    except Exception as exc:  # noqa: BLE001
        log.warning("Elevation request failed: %s", exc)
        return False


# --- Discovery --------------------------------------------------------------


def launch_command(path: Path) -> list[str]:
    """How to start the tool at path directly, without a privilege helper.

    A .py path is the test mock. Linux runs it by its shebang; Windows cannot
    run a .py at all. Going through the interpreter keeps it the direct child,
    so a timeout kill still reaches it. Never when frozen: there
    sys.executable is this app.
    """
    if path.suffix.lower() == ".py" and not getattr(sys, "frozen", False):
        return [sys.executable, str(path)]
    return [str(path)]


def wrapper_tool() -> Path | None:
    """The framework_tool the Linux wrapper would run: the first system copy."""
    if IS_WINDOWS:
        return None
    for p in SYSTEM_TOOL_PATHS:
        try:
            # The wrapper tests -x, so a non-executable file is skipped there too.
            if Path(p).is_file() and os.access(p, os.X_OK):
                return Path(p)
        except OSError:
            continue
    return None


def candidate_paths() -> list[Path]:
    """Every plausible location for framework_tool, in priority order."""
    out: list[Path] = []

    # Once the wrapper is installed, the copy it runs comes first. A cargo
    # build earlier on PATH would otherwise win, and EC calls through it
    # are never escalated.
    if not IS_WINDOWS and Path(PRIVILEGED_WRAPPER).is_file():
        chosen = wrapper_tool()
        if chosen:
            out.append(chosen)

    for name in TOOL_NAMES:
        # Bundled with the app. PyInstaller 6 onedir puts bundled binaries in
        # _internal, which is what bundle_dir() returns when frozen.
        out.append(bundle_dir() / "vendor" / name)
        out.append(bundle_dir() / name)
        if getattr(sys, "frozen", False):
            out.append(Path(sys.executable).parent / name)
        on_path = shutil.which(name)
        if on_path:
            out.append(Path(on_path))

    if IS_WINDOWS:
        # WinGet installs the portable package per-user by default, or under
        # Program Files with --scope machine. The package folder carries a
        # source hash suffix, so glob for it.
        bases = []
        if os.environ.get("LOCALAPPDATA"):
            bases.append(Path(os.environ["LOCALAPPDATA"]) / "Microsoft" / "WinGet")
        if os.environ.get("PROGRAMFILES"):
            bases.append(Path(os.environ["PROGRAMFILES"]) / "WinGet")
        for base in bases:
            out.append(base / "Links" / "framework_tool.exe")
            packages = base / "Packages"
            if packages.is_dir():
                try:
                    out.extend(sorted(packages.glob("FrameworkComputer.framework_tool*/framework_tool.exe")))
                except OSError:
                    pass
    else:
        out.extend(Path(p) for p in SYSTEM_TOOL_PATHS)
        out.append(Path.home() / ".cargo" / "bin" / "framework_tool")

    seen: set[Path] = set()
    unique: list[Path] = []
    for path in out:
        try:
            resolved = path.resolve()
        except OSError:
            continue
        if resolved not in seen:
            seen.add(resolved)
            unique.append(path)
    return unique


def discover(preferred: str = "") -> Path | None:
    if preferred:
        candidate = Path(preferred)
        if candidate.is_file():
            return candidate
        log.warning("Configured tool path does not exist: %s", preferred)
    for path in candidate_paths():
        try:
            if path.is_file():
                return path
        except OSError:
            continue
    return None


# --- Invocation -------------------------------------------------------------


@dataclass
class Result:
    args: tuple[str, ...]
    returncode: int
    stdout: str
    stderr: str
    duration: float
    error: str | None = None

    @property
    def ok(self) -> bool:
        # framework_tool exits 0 after an EC refusal and prints "[ERROR] ...".
        return self.error is None and self.returncode == 0 and not output_failed(self.stdout + "\n" + self.stderr)

    @property
    def ec_error(self) -> str | None:
        """The first "[ERROR]" message framework_tool printed, if any."""
        return ec_error(self.stdout) or ec_error(self.stderr)

    @property
    def text(self) -> str:
        """Best available output, since some subcommands log to stderr."""
        if self.error:
            return self.error
        return self.stdout if self.stdout.strip() else self.stderr



# Queries for hardware only one board has, and that board's size. Not sent
# once the board is known to be another: --stylus-battery hangs for the
# wrapper's full 30 s on a Laptop 13.
BOARD_ONLY_QUERIES = {"expansion-bay": 16, "stylus-battery": 12}


def query_applies(flag: str, board: int | None) -> bool:
    """False when flag is for another board. An unknown board allows all."""
    need = BOARD_ONLY_QUERIES.get(flag.lstrip("-"))
    return need is None or board is None or board == need


# The Linux wrapper's own time limit: `timeout --kill-after=5 30`, as root.
# test_safety.py checks these against the wrapper.
WRAPPER_LIMIT = 30
WRAPPER_KILL_AFTER = 5
# timeout(1)'s exit code when it stopped the command.
TIMEOUT_EXIT = 124

# pkexec exit codes: 126 means the user dismissed or failed authentication,
# 127 means not authorised (or the wrapper was missing).
PKEXEC_DENIED = {126, 127}


class FrameworkTool:
    """Synchronous wrapper. Call through CommandQueue from the UI."""

    def __init__(self, config: Config) -> None:
        self.config = config
        self.path: Path | None = None
        self.version: str = ""
        self.flags: set[str] = set()
        self.probe_error: str = ""
        self.privilege_warning: str = ""
        # Set when pkexec refuses (126/127), so the app stops claiming EC
        # access it does not have. probe() clears it.
        self.pkexec_refused = False
        self._lock = threading.Lock()

    # -- setup

    def locate(self) -> Path | None:
        self.path = discover(self.config.get("tool_path"))
        return self.path

    def probe(self) -> None:
        """Discover the tool and read its capabilities from --help.

        --help and --version never touch the EC, so they run unprivileged. Run
        through pkexec they cost up to three password prompts before the
        window was usable.
        """
        self.locate()
        self.pkexec_refused = False
        self.privilege_warning = self._check_privilege_setup()
        if not self.path:
            self.probe_error = "framework_tool was not found on this system."
            self.flags = set()
            return

        help_result = self.run(["--help"], timeout=15, use_driver=False, privileged=False)
        if not help_result.ok and not help_result.stdout.strip():
            # Older builds print help to stdout when run with no arguments.
            help_result = self.run([], timeout=15, use_driver=False, privileged=False)
        self.flags = parse_help_flags(help_result.text)
        self.probe_error = "" if self.flags else f"Could not read capabilities: {help_result.text[:200]}"

        version_result = self.run(["--version"], timeout=15, use_driver=False, privileged=False)
        self.version = tool_version(version_result.text)

    def helper(self) -> str:
        """The privilege helper actually in use: "pkexec", "sudo" or "".

        The setting "" means automatic: pkexec once install.sh has put the
        wrapper and a root-owned framework_tool in place, otherwise none.
        "none" never escalates. Nothing escalates on Windows or when the app
        is already root.
        """
        if IS_WINDOWS or is_elevated():
            return ""
        chosen = self.config.get("privilege_helper") or ""
        if chosen == "none":
            return ""
        if chosen:
            return chosen
        if Path(PRIVILEGED_WRAPPER).is_file() and self._uses_system_tool():
            return "pkexec"
        return ""

    def _uses_system_tool(self) -> bool:
        """True when the tool in use is the root-owned copy the wrapper runs.

        The wrapper always runs its own framework_tool, whatever path the app
        chose. Escalating anything else would quietly run a different binary
        against the real EC: a test pointing at the mock did exactly that.
        """
        target = wrapper_tool()
        if not self.path or not target:
            return False
        try:
            return Path(self.path).resolve() == target.resolve()
        except OSError:
            return False

    def ec_route(self) -> str:
        """How EC calls get the privilege they need, or "" if they do not.

        "root" or "administrator" when the app itself is elevated, "pkexec"
        or "sudo" through a helper that is set up and has not been refused.
        """
        if is_elevated():
            return "administrator" if IS_WINDOWS else "root"
        helper = self.helper()
        if helper == "pkexec":
            return "" if self.pkexec_refused or self._check_privilege_setup() else "pkexec"
        return helper

    def _check_privilege_setup(self) -> str:
        if IS_WINDOWS or self.helper() != "pkexec":
            return ""
        if not Path(PRIVILEGED_WRAPPER).is_file():
            return (
                "The pkexec helper is selected but its wrapper is not installed. "
                "Run packaging/linux/install.sh."
            )
        if not any(Path(p).is_file() for p in SYSTEM_TOOL_PATHS):
            return (
                "framework_tool is not in a system location, so the privileged wrapper "
                "cannot run it. Copy it to /usr/local/bin (install.sh offers to)."
            )
        if self.path and not self._uses_system_tool():
            return (
                f"The pkexec wrapper runs {SYSTEM_TOOL_PATHS[0]}, not the framework_tool "
                "selected in Settings, so EC calls are not escalated. Clear the path in Settings."
            )
        return ""

    def supports(self, *flags: str) -> bool:
        """True if every named flag appears in the tool's help output."""
        if not self.flags:
            # Nothing probed successfully. Let the call through and let it fail
            # honestly rather than hiding features on a bad probe.
            return True
        return all(f.lstrip("-") in self.flags for f in flags)

    def _prepare(self, args: Sequence[str], use_driver: bool, privileged: bool) -> tuple[list[str], list[str]]:
        """The safety checks every call goes through, then the command line.

        Returns (args, full command). Raises PermissionError for a forbidden
        flag or a refused privilege helper, FileNotFoundError with no tool.
        """
        args = [str(a) for a in args]
        blocked = forbidden_flag(args)
        if blocked:
            raise PermissionError(f"{blocked} is blocked by this application.")
        if not self.path:
            self.locate()
        if not self.path:
            raise FileNotFoundError("framework_tool was not found.")
        full = self._command(args, use_driver, privileged)
        if isinstance(full, str):
            raise PermissionError(full)
        return args, full

    def _command(self, args: list[str], use_driver: bool, privileged: bool) -> list[str] | str:
        """Build the full command line, or return an error string."""
        # On Linux the EC needs root. Running the whole application as root
        # would put Tk, SQLite and a network check in a privileged process and
        # leave root-owned files in the user's config directory. Instead only
        # this call is escalated, through a fixed wrapper covered by a polkit
        # policy.
        helper = self.helper() if privileged else ""
        if helper:
            if helper == "pkexec":
                if not Path(PRIVILEGED_WRAPPER).is_file():
                    # Plain "pkexec framework_tool" would prompt on every call,
                    # which makes polling and the fan curve unusable. Refuse.
                    return "The pkexec wrapper is not installed. Run packaging/linux/install.sh."
                refused = wrapper_refusal(args)
                if refused:
                    return (
                        f"{refused} is not allowed through the pkexec wrapper, which only "
                        "passes flags this application uses."
                    )
                if not self._uses_system_tool():
                    return (
                        f"pkexec runs {SYSTEM_TOOL_PATHS[0]}, not the framework_tool selected "
                        "in Settings. Clear the path in Settings, or choose no helper."
                    )
                full = ["pkexec", PRIVILEGED_WRAPPER]
            elif helper == "sudo":
                # Only useful with a NOPASSWD rule; -n fails fast rather than
                # hanging on a password prompt with no terminal.
                full = ["sudo", "-n", str(self.path)]
            else:
                full = launch_command(self.path)
        else:
            full = launch_command(self.path)

        driver = self.config.get("driver")
        if use_driver and driver and self.supports("driver"):
            full += ["--driver", driver]
        return full + args

    # -- running

    def run(
        self,
        args: Sequence[str],
        timeout: float = 25.0,
        use_driver: bool = True,
        privileged: bool = True,
        lock_timeout: float | None = None,
    ) -> Result:
        try:
            args, full = self._prepare(args, use_driver, privileged)
        except (PermissionError, FileNotFoundError) as exc:
            return Result(tuple(str(a) for a in args), -1, "", "", 0.0, str(exc))

        # EC access is single-threaded in the tool; serialise here too.
        if not self._lock.acquire(timeout=-1 if lock_timeout is None else lock_timeout):
            return Result(tuple(args), -1, "", "", 0.0, "framework_tool is busy.")
        started = time.perf_counter()
        try:
            return self._spawn(args, full, timeout, started)
        finally:
            self._lock.release()

    def _spawn(self, args: list[str], full: list[str], timeout: float, started: float) -> Result:
        try:
            proc = subprocess.Popen(
                full,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                **no_window_kwargs(),
            )
        except OSError as exc:
            return Result(tuple(args), -1, "", "", time.perf_counter() - started, str(exc))

        try:
            stdout, stderr = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            # subprocess.run would kill and then wait without a limit. A child
            # started through pkexec runs as root and cannot be killed from
            # here. The wrapper ends it within WRAPPER_LIMIT plus
            # WRAPPER_KILL_AFTER, so wait that long while still holding the
            # EC lock: abandoning it let the next call reach the EC while
            # this one was still running. Anything else gets 2 s after kill.
            try:
                proc.kill()
            except (PermissionError, ProcessLookupError, OSError):
                pass
            grace = 2.0
            if full[0] == "pkexec":
                spent = time.perf_counter() - started
                grace = max(grace, WRAPPER_LIMIT + WRAPPER_KILL_AFTER + 2 - spent)
            try:
                proc.communicate(timeout=grace)
            except (subprocess.TimeoutExpired, ValueError, OSError):
                log.warning("Abandoned an unkillable framework_tool process: %s", " ".join(args))
            elapsed = time.perf_counter() - started
            log.warning("Timeout after %.1fs: %s", elapsed, " ".join(args))
            return Result(tuple(args), -1, "", "", elapsed, f"Timed out after {timeout:.0f}s.")

        elapsed = time.perf_counter() - started
        error = None
        if full[0] == "pkexec" and proc.returncode in PKEXEC_DENIED:
            error = "Authorisation was refused or cancelled (pkexec)."
            self.pkexec_refused = True
        elif full[0] == "pkexec" and proc.returncode == TIMEOUT_EXIT:
            error = f"Timed out after {WRAPPER_LIMIT}s (the privileged wrapper's limit)."
            log.warning("Wrapper time limit hit: %s", " ".join(args))
        result = Result(tuple(args), proc.returncode, stdout or "", stderr or "", elapsed, error)
        log.debug("run %s -> rc=%s in %.2fs", " ".join(args), result.returncode, elapsed)
        return result

    def stream(self, args: Sequence[str]) -> subprocess.Popen:
        """Start a long-running command, e.g. `--console follow`.

        The caller stops it by closing stdout (the tool exits on the broken
        pipe, which works even when it runs as root under pkexec) and then
        terminating it as a fallback.
        """
        _, full = self._prepare(args, use_driver=True, privileged=True)
        extra = {} if IS_WINDOWS else {"start_new_session": True}
        return subprocess.Popen(
            full,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            **no_window_kwargs(),
            **extra,
        )


# --- Async dispatch ---------------------------------------------------------


@dataclass(order=True)
class _Job:
    priority: int
    seq: int
    key: str = field(compare=False)
    args: tuple[str, ...] = field(compare=False)
    callback: Callable[[Result], None] = field(compare=False)
    timeout: float = field(compare=False, default=25.0)


class CommandQueue:
    """Runs framework_tool calls off the Tk thread and hands results back on it.

    Jobs are keyed. Submitting a key that is already queued or in flight is a
    no-op, which stops a fast refresh timer stacking up EC calls behind a slow
    one. Jobs run in priority order, so fan control jumps the queue.
    """

    def __init__(self, tool: FrameworkTool) -> None:
        self.tool = tool
        self._in: queue.PriorityQueue = queue.PriorityQueue()
        self._out: queue.Queue = queue.Queue()
        self._pending: set[str] = set()
        self._pending_lock = threading.Lock()
        self._seq = itertools.count()
        self._stop = threading.Event()
        self._worker = threading.Thread(target=self._loop, name="fwtool-worker", daemon=True)
        self._worker.start()

    def submit(
        self,
        key: str,
        args: Iterable[str],
        callback: Callable[[Result], None],
        timeout: float = 25.0,
        priority: int = PRIORITY_READ,
    ) -> bool:
        if self._stop.is_set():
            return False
        with self._pending_lock:
            if key in self._pending:
                return False
            self._pending.add(key)
        self._in.put(_Job(priority, next(self._seq), key, tuple(str(a) for a in args), callback, timeout))
        return True

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                job = self._in.get(timeout=0.25)
            except queue.Empty:
                continue
            if self._stop.is_set():
                break
            try:
                result = self.tool.run(job.args, timeout=job.timeout)
            except Exception as exc:  # noqa: BLE001 - worker must never die
                log.exception("Worker error")
                result = Result(job.args, -1, "", "", 0.0, str(exc))
            self._out.put((job, result))

    def drain(self, limit: int = 12) -> int:
        """Deliver completed results. Call from the Tk thread only."""
        delivered = 0
        while delivered < limit:
            try:
                job, result = self._out.get_nowait()
            except queue.Empty:
                break
            with self._pending_lock:
                self._pending.discard(job.key)
            try:
                job.callback(result)
            except Exception:  # noqa: BLE001 - a bad callback must not stop the pump
                log.exception("Callback error for %s", job.key)
            delivered += 1
        return delivered

    def busy(self) -> int:
        with self._pending_lock:
            return len(self._pending)

    def shutdown(self, wait: float = 0.0) -> None:
        """Stop the worker. Queued jobs are discarded.

        Anything that must run at exit (restoring fan control) is called
        directly afterwards with FrameworkTool.run, not through the queue.
        """
        self._stop.set()
        if wait > 0:
            self._worker.join(timeout=wait)
