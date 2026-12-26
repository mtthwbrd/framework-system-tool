"""Destructive-flag blocking. No display or framework_tool needed.

Every way of writing a forbidden flag must be refused before anything is
spawned. clap, which framework_tool uses, accepts both "--flag value" and
"--flag=value", so both forms are tested.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from framework_system_tool.config import Config  # noqa: E402
from framework_system_tool.fwtool import FORBIDDEN_FLAGS, FrameworkTool, forbidden_flag  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent

BLOCKED = [
    ["--flash-ec", "fw.bin"],
    ["--flash-ec=fw.bin"],
    ["--flash-ro-ec=fw.bin"],
    ["--flash-rw-ec", "fw.bin"],
    ["--flash-gpu-descriptor-file=x.bin"],
    ["--reboot-ec=jump-ro"],
    ["--reboot-ec", "reboot"],
    ["--pd-reset=0"],
    ["--remap-key", "1", "2", "3"],
    ["--thermalset", "0", "80", "90"],
    ["--thermalset=0"],
    ["--versions", "--dump-ec-flash=out.bin"],
    # Found in the real 0.6.7 --help (tests/real_output/fedora/help.txt).
    ["--flash-full-ec", "fw.bin"],
    ["--flash-stm32-kbd=kbd.hex"],
    ["--stm32-kbd-erase", "--force"],
    ["--stm32-kbd-reset"],
    ["--stm32-kbd-identify"],
    ["--host-command", "0x0002", "0"],
    ["--smartbattery-auth"],
    ["--dump=out.bmp"],
    ["--dump-gpu-descriptor-file", "out.bin"],
    ["--pd-addrs", "1", "2", "3"],
    ["--pd-ports", "1", "2", "3"],
    ["--force"],
    ["-f"],
    ["--versions", "-vf"],
    # Any future flashing flag.
    ["--flash-something-new=x.bin"],
]

ALLOWED = [
    ["--versions"],
    ["--power", "-vv"],
    ["--charge-limit", "80"],
    ["--charge-limit=80"],
    ["--thermal"],
    ["--thermalget"],
    ["--console", "recent"],
    # A value that merely contains a forbidden word is not a flag.
    ["--driver", "flash-ec"],
    ["--stm32-kbd-info"],
    ["-vv"],
    ["-h"],
]


def _tool() -> FrameworkTool:
    tool = FrameworkTool(Config(Path("/nonexistent/config.json")))
    # Point at something that exists so a call that got past the block would
    # actually try to run, rather than failing on a missing tool.
    tool.path = Path(sys.executable)
    return tool


def test_forbidden_flag_detects_every_form():
    for args in BLOCKED:
        assert forbidden_flag(args), args


def test_forbidden_flag_allows_normal_calls():
    for args in ALLOWED:
        assert forbidden_flag(args) is None, (args, forbidden_flag(args))


def test_runner_refuses_before_spawning():
    tool = _tool()
    for args in BLOCKED:
        result = tool.run(args)
        assert not result.ok, args
        assert result.error and "blocked" in result.error, (args, result.error)
        assert result.duration == 0.0, f"{args} reached subprocess"


def test_stream_refuses_forbidden_flags():
    tool = _tool()
    try:
        tool.stream(["--flash-ec=fw.bin"])
    except PermissionError:
        return
    raise AssertionError("stream() started a forbidden command")


def test_thermalset_is_forbidden():
    assert "thermalset" in FORBIDDEN_FLAGS


# --- The Linux privileged wrapper ---------------------------------------------
# pkexec runs it as root with no password for the active session, so it must
# allow only flags the app uses, never block-list. The Python flag lists and
# the shell lists cannot share code, so these tests keep them in step.

import re  # noqa: E402
import shutil  # noqa: E402
import subprocess  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
WRAPPER = ROOT / "packaging" / "linux" / "framework-system-tool-ec"
# The application's own command-line options and text that only looks like a flag.
NOT_TOOL_FLAGS = {"reset-config", "self-test", "flag", "test", "verbose"}


def _wrapper_allowed() -> set[str]:
    text = WRAPPER.read_text(encoding="utf-8")
    block = re.search(r"# allowed-flags-begin\n(.*?)# allowed-flags-end", text, re.S)
    assert block, "allowed-flags markers missing from the wrapper"
    return set(re.findall(r"--([a-z0-9-]+)", block.group(1)))


def _flags_the_app_sends() -> set[str]:
    found: set[str] = set()
    for path in (ROOT / "framework_system_tool").rglob("*.py"):
        found |= set(re.findall(r'"--([a-z0-9-]+)', path.read_text(encoding="utf-8")))
    # Forbidden names appear in messages and examples; they are never sent.
    return found - NOT_TOOL_FLAGS - set(FORBIDDEN_FLAGS)


def test_wrapper_allows_every_flag_the_app_sends():
    from framework_system_tool.fwtool import WRITE_FLAGS
    missing = (_flags_the_app_sends() | set(WRITE_FLAGS)) - _wrapper_allowed()
    assert not missing, f"wrapper would refuse: {sorted(missing)}"


def test_wrapper_allows_nothing_forbidden():
    clash = {f for f in _wrapper_allowed() if f in FORBIDDEN_FLAGS or f.startswith("flash")}
    assert not clash, sorted(clash)


REAL_HELP = ROOT / "tests" / "real_output" / "fedora" / "help.txt"

# Real flags that are neither forbidden nor in the wrapper, each reviewed
# against framework_tool 0.6.7's own help text. They stay usable from the
# Advanced page when the app itself is root, and the pkexec wrapper refuses
# them with a clear message. A new flag in a future capture fails
# test_every_real_flag_is_classified until it is added here, to the wrapper,
# or to FORBIDDEN_FLAGS.
REVIEWED_NOT_IN_WRAPPER = {
    "quiet", "device", "compare-version", "smartbattery", "pdports-chromebook", "info",
    "meinfo", "pd-bin", "ec-bin", "capsule", "h2o-capsule", "stm32-kbd-info",
    "stm32-kbd-fn-lock", "sysinfo", "uptimeinfo", "s0ix-counter", "hello", "protoinfo",
    "switches", "port80read", "panicinfo", "hash", "test", "test-retimer", "boardid",
    "dry-run", "validate-gpu-descriptor-file", "nvidia",
}


def test_every_real_flag_is_classified():
    from framework_system_tool.parsers import parse_help_flags
    real = parse_help_flags(REAL_HELP.read_text(encoding="utf-8"))
    unclassified = {
        f for f in real
        if f not in _wrapper_allowed() and f not in REVIEWED_NOT_IN_WRAPPER
        and forbidden_flag([f"--{f}"]) is None
    }
    assert not unclassified, f"review and classify: {sorted(unclassified)}"


def test_reviewed_flags_are_real_and_not_forbidden():
    from framework_system_tool.parsers import parse_help_flags
    real = parse_help_flags(REAL_HELP.read_text(encoding="utf-8"))
    assert real >= REVIEWED_NOT_IN_WRAPPER, sorted(REVIEWED_NOT_IN_WRAPPER - real)
    clash = {f for f in REVIEWED_NOT_IN_WRAPPER if forbidden_flag([f"--{f}"])}
    assert not clash, sorted(clash)


def test_app_wrapper_list_matches_the_wrapper():
    from framework_system_tool.fwtool import WRAPPER_FLAGS
    assert set(WRAPPER_FLAGS) == _wrapper_allowed(), (
        sorted(set(WRAPPER_FLAGS) ^ _wrapper_allowed())
    )


def _pkexec_tool(monkey_wrapper: Path) -> FrameworkTool:
    from framework_system_tool import fwtool
    tool = _tool()
    tool.config.set("privilege_helper", "pkexec")
    fwtool.PRIVILEGED_WRAPPER = str(monkey_wrapper)
    fwtool.is_elevated = lambda: False
    return tool


def test_pkexec_path_refuses_what_the_wrapper_refuses_before_spawning():
    import tempfile
    from framework_system_tool import fwtool
    saved = (fwtool.PRIVILEGED_WRAPPER, fwtool.is_elevated, fwtool.subprocess.Popen, fwtool.IS_WINDOWS)

    def no_spawn(*a, **k):
        raise AssertionError(f"spawned {a[0] if a else k}")

    # A refusal must happen before anything runs. Never let this test start a
    # real pkexec, which would raise a password dialog on the desktop.
    fwtool.subprocess.Popen = no_spawn
    # The pkexec helper is Linux only; on a Windows runner model Linux.
    fwtool.IS_WINDOWS = False
    with tempfile.TemporaryDirectory() as tmp:
        fake = Path(tmp) / "wrapper"
        fake.write_text("#!/bin/sh\nexit 0\n")
        try:
            tool = _pkexec_tool(fake)
            for args in (["--info"], ["--test"], ["-t"], ["--versions", "--sysinfo"]):
                result = tool.run(args)
                assert result.returncode == -1 and "pkexec wrapper" in (result.error or ""), (args, result)
            # Allowed flags still go through the wrapper, when the tool in use
            # is the system copy it runs.
            saved_paths = fwtool.SYSTEM_TOOL_PATHS
            fwtool.SYSTEM_TOOL_PATHS = (str(tool.path),)
            try:
                cmd = tool._command(["--power", "-vv"], use_driver=False, privileged=True)
            finally:
                fwtool.SYSTEM_TOOL_PATHS = saved_paths
            assert cmd == ["pkexec", str(fake), "--power", "-vv"], cmd
        finally:
            fwtool.PRIVILEGED_WRAPPER, fwtool.is_elevated, fwtool.subprocess.Popen, fwtool.IS_WINDOWS = saved


def test_advanced_suggestions_all_pass_the_wrapper():
    from framework_system_tool.fwtool import wrapper_refusal
    from framework_system_tool.pages.advanced import SUGGESTIONS
    refused = {s: wrapper_refusal(s.split()) for s in SUGGESTIONS if wrapper_refusal(s.split())}
    assert not refused, refused


def _run_wrapper(*args: str) -> int:
    sh = shutil.which("sh")
    proc = subprocess.run([sh, str(WRAPPER), *args], capture_output=True, text=True, timeout=60)
    return proc.returncode


def test_wrapper_refuses_unknown_and_forbidden_flags():
    if not shutil.which("sh"):
        print("    (skipped: no sh)")
        return
    for args in (["--flash-ec=fw.bin"], ["--versions", "--reboot-ec", "jump-ro"],
                 ["--some-flag-added-later"], ["--some-flag-added-later", "--console", "follow"],
                 ["-x"], ["--driver", "cros-ec", "--pd-reset=0"]):
        assert _run_wrapper(*args) == 64, args


def test_wrapper_passes_allowed_flags_to_the_tool():
    if not shutil.which("sh"):
        print("    (skipped: no sh)")
        return
    # 64 is the wrapper's refusal. Anything else means the filter let it
    # through (127 where framework_tool is not installed in a system path).
    for args in (["--help"], ["--driver", "cros-ec", "--help"], ["-vv", "--help"]):
        assert _run_wrapper(*args) != 64, args



# --- Timeouts through pkexec ---------------------------------------------------
# A pkexec child runs as root and cannot be killed by the app. Abandoning it
# released the EC lock while the root process was still talking to the EC,
# so the next call overlapped it. Found on hardware: --stylus-battery hangs
# for the wrapper's full 30 s on a Laptop 13.


def test_wrapper_time_limit_matches_the_app():
    from framework_system_tool.fwtool import WRAPPER_KILL_AFTER, WRAPPER_LIMIT
    text = WRAPPER.read_text(encoding="utf-8")
    assert f"timeout --kill-after={WRAPPER_KILL_AFTER} {WRAPPER_LIMIT} " in text, (WRAPPER_LIMIT, WRAPPER_KILL_AFTER)


class _UnkillableChild:
    """Stands in for pkexec: kill() is refused, and it exits on its own."""

    def __init__(self, exits_after: float, returncode: int = 124):
        import time as _t
        self._t = _t
        self._end = _t.monotonic() + exits_after
        self.returncode = None
        self._rc = returncode

    def kill(self):
        raise PermissionError("operation not permitted")

    def communicate(self, timeout=None):
        left = self._end - self._t.monotonic()
        if timeout is not None and left > timeout:
            self._t.sleep(timeout)
            raise subprocess.TimeoutExpired("pkexec", timeout)
        self._t.sleep(max(0.0, left))
        self.returncode = self._rc
        return "", ""


def _with_fake_pkexec(child, fn):
    from framework_system_tool import fwtool
    saved = (fwtool.subprocess.Popen, fwtool.WRAPPER_LIMIT, fwtool.WRAPPER_KILL_AFTER)
    fwtool.subprocess.Popen = lambda *a, **k: child
    fwtool.WRAPPER_LIMIT, fwtool.WRAPPER_KILL_AFTER = 2, 1
    try:
        return fn()
    finally:
        fwtool.subprocess.Popen, fwtool.WRAPPER_LIMIT, fwtool.WRAPPER_KILL_AFTER = saved


def test_timed_out_pkexec_call_keeps_the_lock_until_it_exits():
    import time
    tool = _tool()
    child = _UnkillableChild(exits_after=2.5)
    started = time.perf_counter()
    result = _with_fake_pkexec(
        child, lambda: tool._spawn(["--stylus-battery"], ["pkexec", "/w", "--stylus-battery"], 0.5, started)
    )
    took = time.perf_counter() - started
    # Waited for the child (2.5 s), well past the 0.5 s timeout plus the
    # 2 s grace that used to apply, and only then gave the result back.
    assert child.returncode is not None, "child was abandoned while still running"
    assert took >= 2.4, took
    assert not result.ok and "timed out" in (result.error or "").lower(), result


def test_wrapper_timeout_exit_is_reported_as_a_timeout():
    import time
    tool = _tool()
    child = _UnkillableChild(exits_after=0.1, returncode=124)
    result = _with_fake_pkexec(
        child, lambda: tool._spawn(["--stylus-battery"], ["pkexec", "/w", "--stylus-battery"], 10, time.perf_counter())
    )
    assert result.returncode == 124 and "timed out" in (result.error or "").lower(), result


# --- Which privilege route is in use ----------------------------------------
# On Linux the app is not root: EC access is through pkexec, or not at all.
# "" means automatic, which picks pkexec once install.sh has put the wrapper
# and a root-owned framework_tool in place; "none" never escalates.


def _linux_setup(tmp: Path, wrapper: bool = True, system_tool: bool = True):
    from framework_system_tool import fwtool
    saved = (fwtool.PRIVILEGED_WRAPPER, fwtool.SYSTEM_TOOL_PATHS, fwtool.IS_WINDOWS, fwtool.is_elevated)
    w = tmp / "wrapper"
    t = tmp / "framework_tool"
    if wrapper:
        w.write_text("#!/bin/sh\n")
    if system_tool:
        t.write_text("")
        t.chmod(0o755)
    fwtool.PRIVILEGED_WRAPPER = str(w)
    fwtool.SYSTEM_TOOL_PATHS = (str(t),)
    fwtool.IS_WINDOWS = False
    fwtool.is_elevated = lambda: False

    def restore():
        fwtool.PRIVILEGED_WRAPPER, fwtool.SYSTEM_TOOL_PATHS, fwtool.IS_WINDOWS, fwtool.is_elevated = saved
    return restore


def _route(helper: str, **setup) -> tuple[str, list]:
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        restore = _linux_setup(Path(tmp), **setup)
        try:
            tool = _tool()
            tool.path = Path(tmp) / "framework_tool"
            tool.config.set("privilege_helper", helper)
            tool.privilege_warning = tool._check_privilege_setup()
            return tool.ec_route(), tool._command(["--power"], use_driver=False, privileged=True)
        finally:
            restore()


def test_automatic_helper_uses_pkexec_once_installed():
    route, cmd = _route("")
    assert route == "pkexec" and cmd[0] == "pkexec", (route, cmd)


def test_automatic_helper_without_wrapper_runs_directly():
    for setup in ({"wrapper": False}, {"system_tool": False}):
        route, cmd = _route("", **setup)
        assert route == "" and cmd[0] != "pkexec", (setup, route, cmd)


def test_none_never_escalates():
    route, cmd = _route("none")
    assert route == "" and cmd[0] != "pkexec", (route, cmd)


def test_explicit_pkexec_without_wrapper_has_no_route():
    route, cmd = _route("pkexec", wrapper=False)
    assert route == "" and isinstance(cmd, str) and "not installed" in cmd, (route, cmd)


def test_root_is_its_own_route():
    from framework_system_tool import fwtool
    saved = fwtool.is_elevated
    fwtool.is_elevated = lambda: True
    try:
        assert _tool().ec_route() == ("administrator" if fwtool.IS_WINDOWS else "root")
    finally:
        fwtool.is_elevated = saved


def test_never_escalates_a_tool_the_wrapper_would_not_run():
    # The wrapper runs its own copy. A test or user pointing at another
    # framework_tool (the mock) must never be routed to the real EC.
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        restore = _linux_setup(Path(tmp))
        try:
            for helper in ("", "pkexec"):
                tool = _tool()  # the mock, not tmp/framework_tool
                tool.config.set("privilege_helper", helper)
                cmd = tool._command(["--charge-limit", "60"], use_driver=False, privileged=True)
                assert tool.ec_route() == "" and (isinstance(cmd, str) or cmd[0] != "pkexec"), (helper, cmd)
        finally:
            restore()


def test_refused_pkexec_drops_the_route_until_the_next_probe():
    import tempfile
    import time
    from framework_system_tool import fwtool
    with tempfile.TemporaryDirectory() as tmp:
        restore = _linux_setup(Path(tmp))
        saved_popen = fwtool.subprocess.Popen
        fwtool.subprocess.Popen = lambda *a, **k: _UnkillableChild(exits_after=0, returncode=126)
        try:
            tool = _tool()
            tool.path = Path(tmp) / "framework_tool"
            tool.config.set("privilege_helper", "")
            assert tool.ec_route() == "pkexec"
            result = tool._spawn(["--power"], ["pkexec", "/w", "--power"], 5, time.perf_counter())
            assert not result.ok and tool.ec_route() == "", (result, tool.ec_route())
            tool.pkexec_refused = False  # what probe() resets
            assert tool.ec_route() == "pkexec"
        finally:
            fwtool.subprocess.Popen = saved_popen
            restore()


# --- Discovery when the wrapper is installed ----------------------------------
# The wrapper runs the first system copy it finds. If discovery picked another
# (a cargo build on PATH), EC calls would quietly go unescalated.


def test_system_tool_paths_match_the_wrapper_order():
    from framework_system_tool.fwtool import SYSTEM_TOOL_PATHS
    text = WRAPPER.read_text(encoding="utf-8")
    block = text.split("for candidate in", 1)[1].split("do", 1)[0]
    listed = tuple(re.findall(r"(/\S+)", block))
    assert listed == SYSTEM_TOOL_PATHS, (listed, SYSTEM_TOOL_PATHS)


def _discovery_case(tmp: Path, system: list[str], wrapper: bool):
    """A fake PATH copy plus fake system copies; returns (discovered, wrapper_tool)."""
    from framework_system_tool import fwtool
    saved = (fwtool.SYSTEM_TOOL_PATHS, fwtool.PRIVILEGED_WRAPPER, fwtool.IS_WINDOWS, fwtool.shutil.which,
             fwtool.TOOL_NAMES)
    on_path = tmp / "cargo" / "framework_tool"
    on_path.parent.mkdir()
    on_path.write_text("")
    paths = []
    for name in ("usr-bin", "usr-local-bin"):
        p = tmp / name / "framework_tool"
        p.parent.mkdir()
        if name in system:
            p.write_text("")
            p.chmod(0o755)
        paths.append(str(p))
    w = tmp / "wrapper"
    if wrapper:
        w.write_text("")
    fwtool.SYSTEM_TOOL_PATHS = tuple(paths)
    fwtool.PRIVILEGED_WRAPPER = str(w)
    # Model Linux on any runner: Windows looks for framework_tool.exe.
    fwtool.IS_WINDOWS = False
    fwtool.TOOL_NAMES = ("framework_tool",)
    fwtool.shutil.which = lambda name: str(on_path) if name == "framework_tool" else None
    try:
        return fwtool.discover(""), fwtool.wrapper_tool(), on_path, paths
    finally:
        (fwtool.SYSTEM_TOOL_PATHS, fwtool.PRIVILEGED_WRAPPER, fwtool.IS_WINDOWS, fwtool.shutil.which,
         fwtool.TOOL_NAMES) = saved


def test_discovery_prefers_the_wrappers_tool_once_installed():
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        found, wtool, on_path, paths = _discovery_case(Path(tmp), ["usr-local-bin"], wrapper=True)
        assert wtool == Path(paths[1]) and found == wtool, (found, wtool)


def test_wrapper_tool_is_the_first_system_copy():
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        found, wtool, on_path, paths = _discovery_case(Path(tmp), ["usr-bin", "usr-local-bin"], wrapper=True)
        assert wtool == Path(paths[0]) and found == wtool, (found, wtool)


def test_discovery_without_wrapper_keeps_path_first():
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        found, wtool, on_path, paths = _discovery_case(Path(tmp), ["usr-local-bin"], wrapper=False)
        assert found == on_path, found


def test_a_shadowed_system_copy_is_not_escalated():
    # /usr/bin wins in the wrapper, so an app pointed at /usr/local/bin
    # would be escalated to run a different binary.
    import tempfile
    from framework_system_tool import fwtool
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        restore = _linux_setup(t)
        first = t / "first" / "framework_tool"
        first.parent.mkdir()
        first.write_text("")
        first.chmod(0o755)
        fwtool.SYSTEM_TOOL_PATHS = (str(first), str(t / "framework_tool"))
        try:
            tool = _tool()
            tool.path = t / "framework_tool"
            tool.config.set("privilege_helper", "")
            assert tool.ec_route() == "", tool.ec_route()
            tool.path = first
            assert tool.ec_route() == "pkexec", tool.ec_route()
        finally:
            restore()

# --- The mock as a .py tool path ---------------------------------------------
# Windows cannot execute a .py file directly (WinError 193), so the GUI tests
# could not reach the mock there. A .py tool path runs through the current
# interpreter, except in a frozen build, where sys.executable is the app.

MOCK = Path(__file__).resolve().parent / "mock_framework_tool.py"


def test_py_tool_path_runs_through_interpreter():
    tool = _tool()
    tool.path = MOCK
    full = tool._command(["--versions"], use_driver=False, privileged=False)
    assert full == [sys.executable, str(MOCK), "--versions"], full


def test_py_tool_path_not_rewritten_when_frozen():
    tool = _tool()
    tool.path = MOCK
    sys.frozen = True
    try:
        full = tool._command(["--versions"], use_driver=False, privileged=False)
    finally:
        del sys.frozen
    assert full == [str(MOCK), "--versions"], full


def test_py_tool_path_runs_mock_end_to_end():
    tool = _tool()
    tool.path = MOCK
    result = tool.run(["--help"], use_driver=False, privileged=False, timeout=20)
    assert result.returncode == 0, (result.returncode, result.stderr, result.error)
    assert "--charge-limit" in result.stdout


def test_py_tool_path_still_blocks_forbidden_flags():
    tool = _tool()
    tool.path = MOCK
    result = tool.run(["--flash-ec=fw.bin"], use_driver=False, privileged=False)
    assert result.returncode == -1 and "blocked" in (result.error or ""), result


def test_launch_command_for_mock_and_binary():
    from framework_system_tool.fwtool import launch_command

    assert launch_command(MOCK) == [sys.executable, str(MOCK)]
    exe = Path("C:/tools/framework_tool.exe")
    assert launch_command(exe) == [str(exe)]
    sys.frozen = True
    try:
        assert launch_command(MOCK) == [str(MOCK)]
    finally:
        del sys.frozen


def test_stream_blocks_forbidden_flags_like_run():
    tool = _tool()
    tool.path = MOCK
    for flag in ("--flash-ec=fw.bin", "--reboot-ec", "--thermalset=1"):
        try:
            tool.stream([flag])
            raise AssertionError(f"stream started {flag}")
        except PermissionError as exc:
            assert "blocked" in str(exc), exc
        assert "blocked" in (tool.run([flag], use_driver=False, privileged=False).error or "")


def test_stream_and_run_refuse_when_tool_missing():
    tool = _tool()
    tool.path = None
    tool.locate = lambda: None
    try:
        tool.stream(["--console", "follow"])
        raise AssertionError("stream started without a tool")
    except FileNotFoundError:
        pass
    result = tool.run(["--power"])
    assert result.returncode == -1 and "not found" in (result.error or ""), result


def test_theme_default_matches_theme_module():
    # Settings defaults live only in config.DEFAULTS, so the theme default
    # there must name a theme that exists and is the module's own default.
    from framework_system_tool import theme
    from framework_system_tool.config import DEFAULTS

    assert DEFAULTS["theme"] == theme.DEFAULT_THEME, DEFAULTS["theme"]


if __name__ == "__main__":
    failures = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"  ok   {name}")
            except AssertionError as exc:
                failures += 1
                print(f"  FAIL {name}: {exc}")
            except Exception as exc:  # noqa: BLE001
                failures += 1
                print(f"  ERROR {name}: {exc!r}")
    print("\nALL SAFETY TESTS PASSED" if not failures else f"\n{failures} FAILED")
    raise SystemExit(1 if failures else 0)
