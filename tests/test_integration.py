"""Integration test: real GUI against a mock framework_tool, checking that
parsed values actually land in the widgets."""
import os, sys, tempfile, time
from pathlib import Path
CFG = tempfile.mkdtemp(prefix="fwcfg-")
# Windows reads APPDATA, everything else XDG_CONFIG_HOME. Set both, or the
# test writes to the real user config.
os.environ["XDG_CONFIG_HOME"] = os.environ["APPDATA"] = CFG

from framework_system_tool.config import Config, configure_logging
configure_logging(False)
from framework_system_tool.app import Application

cfg = Config()
assert str(cfg.path).startswith(CFG), f"config escaped the temp dir: {cfg.path}"
cfg.set("tool_path", str(Path(__file__).resolve().parent / "mock_framework_tool.py"))
cfg.set("privilege_helper", "none")  # never escalate to the real EC
cfg.set("slow_interval", 0)
cfg.set("fast_interval", 1)
cfg.set("confirm_writes", False)

app = Application(cfg)

def settle(seconds=3.0):
    end = time.time() + seconds
    while time.time() < end:
        app.update()
        time.sleep(0.02)

settle(3)
assert app.tool.path is not None, "tool not discovered"
print(f"tool: {app.tool.path}")
print(f"version: {app.tool.version}")
print(f"flags: {len(app.tool.flags)} detected")
assert "charge-limit" in app.tool.flags
assert "thermal" in app.tool.flags
assert "expansion-bay" not in app.tool.flags, "should not invent unsupported flags"

fails = []
def check(label, got, want):
    ok = want in str(got)
    print(f"  {'ok ' if ok else 'FAIL'} {label}: {got!r}")
    if not ok: fails.append(label)

# Overview
app.show("OverviewPage"); settle(3)
ov = app._pages["OverviewPage"]
check("model",  ov.identity_grid._rows["Model"].cget("text"), "Laptop 13 (AMD Ryzen 7040")
check("bios",   ov.identity_grid._rows["BIOS"].cget("text"), "03.16")
check("ec",     ov.identity_grid._rows["EC firmware"].cget("text"), "lotus-3.16")
check("limit",  ov.battery_grid._rows["Charge limit"].cget("text"), "80%")
check("cycles", ov.battery_grid._rows["Cycle count"].cget("text"), "64")
check("hottest",ov.thermal_grid._rows["Hottest sensor"].cget("text"), "peci-temp")
check("fans",   ov.thermal_grid._rows["Fans"].cget("text"), "APU Fan 0 RPM")
check("health", ov.health_gauge.readout.cget("text"), "95%")

# Power
app.show("PowerPage"); settle(3)
pw = app._pages["PowerPage"]
check("limit readout", pw.limit_readout.cget("text"), "80%")
check("manufacturer",  pw.pack_grid._rows["Manufacturer"].cget("text"), "NVT")
check("design cap",    pw.pack_grid._rows["Design capacity"].cget("text"), "3915 mAh / 60.6 Wh")
check("ac",            pw.state_grid._rows["AC adapter"].cget("text"), "Connected, 17.8 V")
check("health %",      pw.health_gauge.readout.cget("text"), "94.8%")

# Thermal
app.show("ThermalPage"); settle(3)
th = app._pages["ThermalPage"]
rows = [th.sensor_table.tree.item(i)["values"] for i in th.sensor_table.tree.get_children()]
check("sensor rows", len(rows), "5")
check("first sensor", rows[0], "local_f75397@4c")

# Controls
app.show("ControlsPage"); settle(3)
ct = app._pages["ControlsPage"]
# Mock wording "Camera Switch: On / Microphone Switch: Off" (EXAMPLES.md):
# Off means the privacy switch has cut the device off.
check("camera", ct.privacy_grid._rows["Camera"].cget("text"), "Available")
check("mic",    ct.privacy_grid._rows["Microphone"].cget("text"), "Cut off by the privacy switch")
check("kblight", ct.kb_label.cget("text"), "5%")
check("fp",      ct.fp_grid._rows["Brightness"].cget("text"), "55%")

# A write path, end to end.
pw._apply_limit(60); settle(3)
check("limit write", pw.limit_status.cget("text"), "Limit set to 60%")
check("limit detail kept", pw.limit_detail.cget("text"), "Minimum 0%")

# Advanced runner
app.show("AdvancedPage"); settle(2)
ad = app._pages["AdvancedPage"]
ad.command.set("--pdports"); ad._run(); settle(3)
check("runner output", ad.output.get_text(), "USB-C Port 0")
ad.command.set("--flash-ec /tmp/x.bin"); ad._run(); settle(1)
check("flash blocked", ad.run_status.cget("text"), "blocked")

# Installing an update closes the app from inside the UI pump. The pump
# used to carry on against the destroyed window and log a TclError.
_callback_errors = []
app.report_callback_exception = lambda *exc: _callback_errors.append(exc[1])
app.post_to_ui(lambda: app.install_update(Path("C:/fake/setup.exe"), "ab" * 32))
end = time.time() + 1.5
while time.time() < end:
    try:
        app.update()
    except Exception:  # noqa: BLE001 - the window is gone, which is the point
        break
    time.sleep(0.02)
check("closed from the pump without errors", repr(_callback_errors), "[]")
check("installer left for main()", repr(app.pending_installer), "setup.exe")
print("\nFAILED:", fails if fails else "none")
sys.exit(1 if fails else 0)
