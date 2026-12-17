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
