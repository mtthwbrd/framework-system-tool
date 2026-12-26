"""End-to-end test of history recording, profiles, diagnostics and the fan
curve, driving the real GUI against tests/mock_framework_tool.py."""
import os, sys, time, shutil, tempfile
from pathlib import Path

CFG = tempfile.mkdtemp()
# Windows reads APPDATA, everything else XDG_CONFIG_HOME. Set both, or the
# test writes to the real user config.
os.environ["XDG_CONFIG_HOME"] = os.environ["APPDATA"] = CFG
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from framework_system_tool.config import Config, configure_logging  # noqa: E402
configure_logging(False)
from framework_system_tool.app import Application  # noqa: E402
from framework_system_tool import history as H  # noqa: E402

MOCK = str(Path(__file__).resolve().parent / "mock_framework_tool.py")

cfg = Config()
assert str(cfg.path).startswith(CFG), f"config escaped the temp dir: {cfg.path}"
cfg.set("tool_path", MOCK)
cfg.set("privilege_helper", "none")  # never escalate to the real EC
cfg.set("slow_interval", 5)
cfg.set("fast_interval", 1)
cfg.set("confirm_writes", False)
cfg.set("history_interval", 30)

app = Application(cfg)
fails = []

def until(cond, limit=10.0):
    """Pump Tk until cond() holds or limit passes. Background work (update
    checks, downloads) can take well over a second on a loaded CI runner."""
    end = time.monotonic() + limit
    while time.monotonic() < end:
        settle(0.1)
        if cond():
            return True
    return False


def settle(seconds=2.0):
    end = time.time() + seconds
    while time.time() < end:
        app.update(); time.sleep(0.02)

def check(label, cond, detail=""):
    print(f"  {'ok  ' if cond else 'FAIL'} {label}{'' if cond else ': ' + str(detail)}")
    if not cond: fails.append(label)

settle(3)
check("tool discovered", app.tool.path is not None)
check("history store live", app.history is not None and app.history.available)

# --- history recording ---
app._last_record = 0
app._sample_history()
# Wait for the outcome rather than a fixed sleep: a slow first start (cold
# caches, a busy machine) once took longer than a fixed 4 s window.
deadline = time.time() + 20
while time.time() < deadline:
    settle(0.5)
    metrics = app.history.metrics()
    if H.M_BATTERY_HEALTH in metrics and any(m.startswith(H.FAN_PREFIX) for m in metrics):
        break
check("battery health recorded", H.M_BATTERY_HEALTH in metrics, metrics)
check("temps recorded", any(m.startswith(H.TEMP_PREFIX) for m in metrics), metrics)
check("fans recorded", any(m.startswith(H.FAN_PREFIX) for m in metrics), metrics)
s = app.history.series(H.M_BATTERY_HEALTH, hours=1)
check("health value sane", s.latest is not None and 90 < s.latest < 100, s.latest)

# --- history page renders with data ---
app.show("HistoryPage"); settle(3)
hp = app._pages["HistoryPage"]
check("health chart has series", any(pts for _l,_c,pts in hp.health_chart._series))
check("stats populated", "Samples" in hp.stats_grid._rows)
for label, hours in [("7 days", 24*7), ("6 months", 24*182)]:
    hp._set_range(hours, label); settle(1)
check("range switching works", hp._hours == 24*182, hp._hours)

# --- profiles ---
app.show("ProfilesPage"); settle(2)
pp = app._pages["ProfilesPage"]
check("built-in profiles loaded", len(pp.store.profiles) == 3, [p.name for p in pp.store.profiles])
travel = pp.store.get("Travel")
check("travel summary", "charge 60%" in travel.summary(), travel.summary())
pp._apply(travel); settle(4)
check("profile applied ok", "applied" in pp.status.cget("text").lower(), pp.status.cget("text"))
check("active profile saved", app.settings.get("active_profile") == "Travel")

# A profile that only sets one thing must not emit other commands.
from framework_system_tool.profiles import Profile  # noqa: E402
only_charge = Profile(name="OnlyCharge", charge_limit=70)
check("partial profile is partial", len(only_charge.commands()) == 1, only_charge.commands())

# --- fan curve, driven through the real app ---
app.show("ThermalPage"); settle(3)
tp = app._pages["ThermalPage"]
check("curve card built", hasattr(tp, "curve_chart"))
check("sensor list from EC", "cpu_f75303@4d" in list(tp.curve_sensor.cget("values")),
      tp.curve_sensor.cget("values"))
tp._toggle_curve(); settle(1)
check("curve running", app.fan_curve.running)
# Make the next tick due without looking like a stall: last_tick=0 would make
# elapsed enormous and correctly trip the watchdog.
now = time.monotonic()
app.fan_curve.last_tick = now - app.fan_curve.interval - 0.1
app.fan_curve.tick(now=now)
settle(3)
check("curve set a duty", app.fan_curve.last_duty is not None, app.fan_curve.last_duty)
check("curve read a temperature", app.fan_curve.last_temperature == 42.0, app.fan_curve.last_temperature)
check("curve still running after tick", app.fan_curve.running)
tp._toggle_curve(); settle(2)
check("curve stopped", not app.fan_curve.running)

# --- diagnostics ---
app.show("ReportPage"); settle(2)
rp = app._pages["ReportPage"]
rp._collect()
settle(12)
md = rp._markdown
check("report built", len(md) > 500, len(md))
check("report has firmware", "Firmware versions" in md)
check("report has battery", "Battery and charger" in md)
check("serials redacted", "FRANGWA" in md and "038F" not in md,
      "serial leaked" if "038F" in md else "model missing")
rp.redact_var.set(False); rp._finish()
check("redaction can be disabled", "038F" in rp._markdown)

# --- updating this application (no network: selfupdate is stubbed) ---
from framework_system_tool import selfupdate as SU  # noqa: E402
from tkinter import messagebox as _mb  # noqa: E402
from framework_system_tool import updates as UP  # noqa: E402
_found = SU.Found(version=(9, 9, 9), tag="v9.9.9", page_url="https://example.invalid/v9.9.9",
                  asset_name="FrameworkSystemTool-Setup-9.9.9.exe", asset_url="https://example.invalid/a",
                  size=1, sums_url="https://example.invalid/s")
_real = (SU.check, SU.fetch_installer, SU.why_not_install, _mb.askokcancel, app.install_update, UP.fetch_latest_tool_release)
UP.fetch_latest_tool_release = lambda: UP.ToolRelease(error="offline in tests")
SU.check = lambda: _found
SU.why_not_install = lambda: None
check("start-up check is off by default", cfg.get("check_app_updates") is False)
from framework_system_tool import github as GH  # noqa: E402
cfg.set("allow_network", False)
check("github refuses while network use is off", GH.allowed() is False)
cfg.set("allow_network", True)
check("github follows the allow_network setting", GH.allowed() is True)
cfg.set("allow_network", True); cfg.set("last_app_update_check", 0)
app.hide_banner()
app._startup_update_check(); settle(1.0)
check("no start-up check until opted in", app.app_update is None and cfg.get("last_app_update_check") == 0)
cfg.set("check_app_updates", True)
app._startup_update_check()
# Wait for the background check rather than a fixed time: under the load of
# a full run_all it can take longer than 1.5 s.
until(lambda: app.app_update is _found and app.banner.winfo_ismapped())
check("startup check found the update", app.app_update is _found)
check("startup check shows a banner", "9.9.9" in app.banner_label.cget("text") and app.banner.winfo_ismapped(),
      (app.banner_label.cget("text"), app.banner.winfo_ismapped()))
check("update banner button opens Report", app.banner_action.cget("text") == "Open Report")
app.banner_action.invoke(); settle(0.5)
check("banner button went to Report", app._current is rp)
check("startup check is remembered", cfg.get("last_app_update_check") > 0)
app.app_update = None
app._startup_update_check(); settle(1.0)
check("no second check the same day", app.app_update is None)
app.hide_banner()
app.show_banner("plain notice")
check("other banners keep Open settings", app.banner_action.cget("text") == "Open settings")
app.hide_banner()
# A release seen before its files are attached must not use up the day's check.
_bare = SU.Found(version=(9, 9, 9), tag="v9.9.9", page_url="https://example.invalid/v9.9.9")
SU.check = lambda: _bare
cfg.set("last_app_update_check", 0)
app._startup_update_check(); settle(1.5)
check("an uninstallable release is re-checked later", cfg.get("last_app_update_check") == 0)
app.hide_banner()
SU.check = lambda: _found
rp._check_updates(); until(lambda: rp.install_button.winfo_ismapped())
check("report offers the install", rp.install_button.winfo_ismapped()
      and "9.9.9" in rp.install_button.cget("text"))
_installed = []
def _fake_fetch(found):
    found.sha256 = "ab" * 32
    return Path("C:/fake/setup.exe")
SU.fetch_installer = _fake_fetch
_mb.askokcancel = lambda *a, **k: True
app.install_update = lambda path, sha: _installed.append((path, sha))
rp._install_update(); until(lambda: _installed)
check("install hands the verified file and hash to the app",
      _installed == [(Path("C:/fake/setup.exe"), "ab" * 32)], _installed)
SU.fetch_installer = lambda found: (_ for _ in ()).throw(SU.UpdateError("bad checksum"))
rp._install_update(); until(lambda: "bad checksum" in rp.app_status.cget("text"))
check("a failed download is explained", "bad checksum" in rp.app_status.cget("text"), rp.app_status.cget("text"))
SU.check, SU.fetch_installer, SU.why_not_install, _mb.askokcancel, app.install_update, UP.fetch_latest_tool_release = _real
_closed = []
_real_close = app._on_close
app._on_close = lambda: _closed.append(True)
app.install_update(Path("C:/fake/setup.exe"), "ab" * 32)
check("install_update closes through _on_close",
      _closed == [True] and app.pending_installer == (Path("C:/fake/setup.exe"), "ab" * 32))
app._on_close = _real_close; app.pending_installer = None
cfg.set("allow_network", False); cfg.set("check_app_updates", False)

# --- EC traffic: firmware read once, ports at most once a minute, F5 forces ---
def _record_submits(page):
    seen = []
    real = page.submit
    page.submit = lambda key, *a, **k: seen.append(key) or real(key, *a, **k)
    return seen

app.show("FirmwarePage"); settle(1)
fw = app._current
fw_seen = _record_submits(fw)
app._tick_slow(); app._tick_slow(); settle(0.5)
check("firmware not re-read on slow ticks", "firmware:versions" not in fw_seen, fw_seen)
app.refresh_now(); settle(0.5)
check("F5 re-reads firmware", fw_seen.count("firmware:versions") == 1, fw_seen)
app.show("PortsPage"); settle(1)
ports = app._current
ports_seen = _record_submits(ports)
app._tick_slow(); settle(0.5)
check("ports not re-read within a minute", not ports_seen, ports_seen)
ports._slow_at -= 61
app._tick_slow(); settle(0.5)
check("ports re-read after a minute", any(k.startswith("ports:") for k in ports_seen), ports_seen)
app.show("PowerPage"); settle(1)
power_seen = _record_submits(app._current)
app._tick_slow(); settle(0.5)
check("other pages still refresh every slow tick", bool(power_seen), power_seen)
app.show("FirmwarePage"); settle(0.5)
check("returning to firmware does not re-read it", fw_seen.count("firmware:versions") == 1, fw_seen)
from framework_system_tool.fwtool import Result as _Result  # noqa: E402
fw._on_versions(_Result(("--versions",), 1, "", "", 0.1, "Timed out after 45s."))
app._tick_slow(); settle(0.5)
check("a failed firmware read is retried on the next tick", fw_seen.count("firmware:versions") == 2, fw_seen)

# --- closing with the curve in control restores the fans, even with slow work queued ---
# The live-app race: a duty landed, slow work sat in the queue, and the old
# close path discarded the queued restore. Drive the real app and check what
# the mock tool was actually told, in order.
import tempfile as _tf  # noqa: E402
calls = Path(_tf.mkdtemp()) / "calls.log"
os.environ["FWTOOL_MOCK_LOG"] = str(calls)
os.environ["FWTOOL_MOCK_SLOW"] = "4"
app.show("ThermalPage"); settle(1)
app.fan_curve.interval = 3
app.fan_curve.start()
deadline = time.time() + 15
while time.time() < deadline and not app.fan_curve.curve_owns_fans:
    settle(0.5)
settle(1.5)
check("curve took the fans", app.fan_curve.curve_owns_fans)
app.last_versions = None
app.submit("test:slow", ["--versions"], lambda r: None, timeout=10)   # slow job queued
settle(0.3)
app._on_close()
log_lines = [line for line in calls.read_text().splitlines() if line.startswith("--fan") or line.startswith("--auto")]
check("fans were set before close", any(line.startswith("--fansetduty") for line in log_lines), log_lines)
check("last fan command was --autofanctrl", log_lines and log_lines[-1] == "--autofanctrl", log_lines)
check("controller no longer owns fans", not app.fan_curve.curve_owns_fans)
os.environ.pop("FWTOOL_MOCK_LOG"); os.environ.pop("FWTOOL_MOCK_SLOW")
settle(0.5)
print("\nFAILED:", fails if fails else "none")
shutil.rmtree(CFG, ignore_errors=True)
sys.exit(1 if fails else 0)
