"""packaging/linux/install.sh, without root and without changing the system.

sudo, pkexec and pipx are replaced by stubs first on PATH that only log
their arguments, so nothing here can install anything or reach the EC.
Linux only; skipped elsewhere.
"""
import os
import sys
import tempfile
from pathlib import Path

CFG = tempfile.mkdtemp(prefix="fwcfg-")
os.environ["APPDATA"] = CFG
os.environ["XDG_CONFIG_HOME"] = CFG

import shutil  # noqa: E402
import subprocess  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "packaging" / "linux" / "install.sh"

STUB = """#!/bin/sh
echo "$(basename "$0") $*" >> "$STUB_LOG"
case "$(basename "$0") $1 $2" in
    "pipx environment --value") echo "$STUB_HOME/.local/$3" ;;
esac
exit 0
"""


def _run(*args: str, home: Path) -> tuple[int, str, list[str]]:
    stubs = home / "stubs"
    stubs.mkdir(exist_ok=True)
    log = home / "calls.log"
    log.write_text("")
    for name in ("sudo", "pkexec", "pipx", "update-desktop-database"):
        p = stubs / name
        p.write_text(STUB)
        p.chmod(0o755)
    env = dict(os.environ)
    env.update(
        PATH=f"{stubs}:{env.get('PATH', '')}",
        HOME=str(home),
        XDG_DATA_HOME=str(home / "data"),
        XDG_CONFIG_HOME=str(home / "config"),
        STUB_LOG=str(log),
        STUB_HOME=str(home),
    )
    # stdin closed and no controlling terminal: questions take the default.
    proc = subprocess.run(
        ["bash", str(SCRIPT), *args],
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=60,
        start_new_session=True,
    )
    return proc.returncode, proc.stdout + proc.stderr, log.read_text().splitlines()


def _home() -> Path:
    return Path(tempfile.mkdtemp(prefix="fwhome-"))


def test_syntax():
    proc = subprocess.run(["bash", "-n", str(SCRIPT)], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr


def test_help_needs_nothing():
    rc, out, calls = _run("--help", home=_home())
    assert rc == 0 and "--dry-run" in out and "--check" in out, out
    assert calls == [], calls


def test_unknown_option_is_refused():
    rc, out, calls = _run("--frobnicate", home=_home())
    assert rc == 2 and calls == [], (rc, out, calls)


def test_dry_run_changes_nothing():
    home = _home()
    rc, out, calls = _run("--dry-run", home=home)
    if "tkinter is missing" in out:
        print("    (skipped: no tkinter for the system python3)")
        return
    assert rc == 0, out
    assert "Dry run: nothing was changed." in out, out
    # Every root step is shown, and none is run.
    assert "would run: sudo install -D -m 755" in out and "framework-system-tool-ec" in out, out
    assert not any(c.startswith("sudo") for c in calls), calls
    assert not any(c.startswith("pipx install") for c in calls), calls
    assert not (home / "data" / "applications").exists()


def test_root_steps_come_before_the_app_install():
    rc, out, calls = _run("--dry-run", home=_home())
    if "tkinter is missing" in out:
        return
    assert out.index("sudo install") < out.index("pipx install"), out


def test_icon_goes_in_before_the_menu_entry():
    # Plasma reads a new menu entry at once; with no icon yet it caches the
    # miss. The icon folders' mtime is what tells KDE to look again.
    rc, out, calls = _run("--dry-run", home=_home())
    if "tkinter is missing" in out:
        return
    assert out.index("framework-system-tool.svg") < out.index("framework-system-tool.desktop"), out
    assert "would run: touch" in out and "/icons" in out, out


def test_stale_build_output_is_removed_before_the_app_install():
    # pip builds in the checkout and reuses build/, so a module deleted from
    # the repo could still be installed. Only the checkout's own folders go.
    rc, out, calls = _run("--dry-run", home=_home())
    if "tkinter is missing" in out:
        return
    root = str(SCRIPT.parent.parent.parent)
    line = next((ln for ln in out.splitlines() if "would run: rm -rf" in ln), "")
    assert f"{root}/build" in line and f"{root}/framework_system_tool.egg-info" in line, out
    assert all(arg.startswith(root + "/") for arg in line.split("rm -rf", 1)[1].split()), line
    assert out.index("would run: rm -rf") < out.index("pipx install"), out


def test_check_reports_a_missing_install():
    rc, out, calls = _run("--check", home=_home())
    assert rc == 1 and "FAIL  the application is not installed" in out, out
    assert not any(c.startswith("sudo") for c in calls), calls


def test_check_without_terminal_does_not_hang_or_prompt():
    # No terminal and nothing to install: must finish, not wait on a prompt.
    rc, out, calls = _run("--check", "--yes", home=_home())
    assert rc in (0, 1), out


if __name__ == "__main__":
    if not sys.platform.startswith("linux") or not shutil.which("bash"):
        print("INSTALL TESTS SKIPPED (Linux only)")
        sys.exit(0)
    fails = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"  ok   {name}")
            except AssertionError as exc:
                fails += 1
                print(f"  FAIL {name}: {str(exc)[:600]}")
            except Exception as exc:  # noqa: BLE001
                fails += 1
                print(f"  ERROR {name}: {exc!r}")
    print("\nALL INSTALL TESTS PASSED" if not fails else f"\n{fails} FAILED")
    sys.exit(1 if fails else 0)
