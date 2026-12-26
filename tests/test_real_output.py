"""The GUI against output captured on a real Framework 13 AMD (Fedora 44,
framework_tool 0.6.7). The mock serves tests/real_output/fedora/, so what is
checked here is what that laptop's owner sees."""
import os, sys, time, tempfile
from pathlib import Path

CFG = tempfile.mkdtemp()
# Windows reads APPDATA, everything else XDG_CONFIG_HOME. Set both, or the
# test writes to the real user config.
os.environ["XDG_CONFIG_HOME"] = os.environ["APPDATA"] = CFG
HERE = Path(__file__).resolve().parent
os.environ["FWTOOL_MOCK_REAL"] = str(HERE / "real_output" / "fedora")
sys.path.insert(0, str(HERE.parent))

from framework_system_tool.config import Config, configure_logging  # noqa: E402
configure_logging(False)
from framework_system_tool.app import Application  # noqa: E402

cfg = Config()
assert str(cfg.path).startswith(CFG), f"config escaped the temp dir: {cfg.path}"
cfg.set("tool_path", str(HERE / "mock_framework_tool.py"))
cfg.set("privilege_helper", "none")  # never escalate to the real EC
cfg.set("slow_interval", 0)   # refresh by hand below
cfg.set("fast_interval", 1)

app = Application(cfg)
fails = []


def settle(seconds=2.0):
    end = time.time() + seconds
    while time.time() < end:
        app.update(); time.sleep(0.02)


def check(label, cond, detail=""):
    print(f"  {'ok  ' if cond else 'FAIL'} {label}{'' if cond else ': ' + str(detail)}")
    if not cond: fails.append(label)


def wait_for(cond, seconds=20):
    end = time.time() + seconds
    while time.time() < end:
        settle(0.2)
        if cond():
            return True
    return False


def label(grid, key):
    return grid._rows[key].cget("text")


def outline_text(view):
    return [view.tree.item(i, "text") for i in view.tree.get_children()]


# probe() reads --help, then --version in a separate call: wait for both.
wait_for(lambda: app.tool.flags and app.tool.version)
check("tool version is the number", app.tool.version == "0.6.7", app.tool.version)

# On a Laptop 12 the stylus card stays, but is read only on request.
Application = type(app)
real_board = Application.board_size
Application.board_size = property(lambda self: 12)
sent = []
real_submit = app.submit
app.submit = lambda key, *a, **k: (sent.append(key), real_submit(key, *a, **k))[1]
ports = app._pages["PortsPage"]
app.show("PortsPage"); ports.refresh_slow(); settle(0.5)
check("stylus card kept on a 12", "stylus-battery" in ports._views, list(ports._views))
check("stylus not polled", "ports:stylus-battery" not in sent and "ports:intrusion" in sent, sent)
ports._read("stylus-battery")
check("stylus read on request", "ports:stylus-battery" in sent, sent)
app.submit = real_submit
Application.board_size = real_board
settle(1)

# Real --versions says Laptop 13 on any CI runner, whatever its DMI says.
app.show("OverviewPage"); app._pages["OverviewPage"].refresh_slow()
check("board known from --versions", wait_for(lambda: app.board_size == 13), app.board_size)

controls = app._pages["ControlsPage"]
app.show("ControlsPage"); controls.refresh_slow()
check("privacy engaged is called out",
      wait_for(lambda: label(controls.privacy_grid, "Camera") == "Cut off by the privacy switch"),
      label(controls.privacy_grid, "Camera"))
check("privacy uses the warning style",
      str(controls.privacy_grid._rows["Camera"].cget("style")) == "Warn.TLabel")
check("no Laptop 12 rows on a 13", not controls._board_rows, controls._board_rows)

thermal = app._pages["ThermalPage"]
app.show("ThermalPage"); thermal.refresh_slow()
check("unknown throttle is not reported as none",
      wait_for(lambda: label(thermal.throttle_grid, "Throttling") == "Not reported"),
      label(thermal.throttle_grid, "Throttling"))

ports = app._pages["PortsPage"]
app.show("PortsPage"); ports.refresh_slow()
check("no Laptop 16 or 12 cards on a 13",
      "expansion-bay" not in ports._views and "stylus-battery" not in ports._views, list(ports._views))
check("unsupported query is labelled",
      wait_for(lambda: outline_text(ports._views["pdports"]) == ["Not supported by this EC"]),
      outline_text(ports._views["pdports"]))
check("no audio card is not an error",
      wait_for(lambda: outline_text(ports._views["audio-card-info"]) == ["None connected"]),
      outline_text(ports._views["audio-card-info"]))
check("real data still shown",
      wait_for(lambda: "Chassis status" in outline_text(ports._views["intrusion"])),
      outline_text(ports._views["intrusion"]))

# EC access through pkexec. The mock is not in a system location, so model
# the route rather than install a wrapper.
from framework_system_tool.fwtool import Result  # noqa: E402
app.tool.ec_route = lambda: "pkexec"
app._update_badge()
check("badge names pkexec", "pkexec" in app.badge.cget("text") and "fail" not in app.badge.cget("text"),
      app.badge.cget("text"))
check("an EC error is not blamed on root",
      app.explain_failure(Result(("--pdports",), 0, "[ERROR] EC Response Code: InvalidCommand\n", "", 0.0))
      == "EC Response Code: InvalidCommand",
      app.explain_failure(Result(("--pdports",), 0, "[ERROR] EC Response Code: InvalidCommand\n", "", 0.0)))
settings = app._pages["SettingsPage"]
app.show("SettingsPage"); settings.refresh_fast(); settle(0.3)
check("settings shows the route", "pkexec" in label(settings.tool_grid, "Elevation").lower(),
      label(settings.tool_grid, "Elevation"))
app.tool.ec_route = lambda: ""
app._update_badge()
check("no route says so", "Settings" in app.badge.cget("text") or "administrator" in app.badge.cget("text").lower(),
      app.badge.cget("text"))
check("no route hints at setup",
      "pkexec" in app.explain_failure(Result(("--power",), 1, "", "Permission denied", 0.0))
      or "administrator" in app.explain_failure(Result(("--power",), 1, "", "Permission denied", 0.0)).lower())
del app.tool.ec_route

report = app._pages["ReportPage"]
app.show("ReportPage"); settle(0.5)
report._start_queries([])
queued = [args[0] for args, _h in report._pending]
check("report skips another board's queries",
      "--stylus-battery" not in queued and "--expansion-bay" not in queued, queued)
settle(3)

app.queue.shutdown()
app.destroy()
print("\nREAL OUTPUT TESTS PASSED" if not fails else f"\nFAILED: {fails}")
sys.exit(1 if fails else 0)
