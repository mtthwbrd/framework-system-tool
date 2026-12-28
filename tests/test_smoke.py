"""Headless smoke test: build every page, switch to each, run both refresh
paths, cycle all three themes. Nothing here needs framework_tool to exist."""
import os, sys, tempfile, traceback
CFG = tempfile.mkdtemp(prefix="fwcfg-")
# Windows reads APPDATA, everything else XDG_CONFIG_HOME. Set both, or the
# test writes to the real user config.
os.environ["XDG_CONFIG_HOME"] = os.environ["APPDATA"] = CFG

from framework_system_tool.config import Config, configure_logging
configure_logging(True)
from framework_system_tool.app import Application
from framework_system_tool import theme

cfg = Config()
assert str(cfg.path).startswith(CFG), f"config escaped the temp dir: {cfg.path}"
# Never the installed framework_tool: with the pkexec wrapper in place it
# would read the real EC, and unprivileged it hangs on --stylus-battery.
from pathlib import Path  # noqa: E402
cfg.set("tool_path", str(Path(__file__).resolve().parent / "mock_framework_tool.py"))
cfg.set("privilege_helper", "none")
cfg.set("slow_interval", 0)   # no background EC polling during the test
cfg.set("fast_interval", 1)

app = Application(cfg)
app.update()

failures = []
for key in list(app._pages):
    try:
        app.show(key)
        app.update()
        page = app._pages[key]
        page.refresh_fast()
        page.refresh_slow()
        app.update()
        print(f"  ok  {key:18s} {page.title}")
    except Exception as e:
        failures.append((key, traceback.format_exc()))
        print(f"  FAIL {key}: {e}")

for name in theme.THEMES:
    try:
        app.apply_theme(name)
        app.update()
        print(f"  ok  theme {name}")
    except Exception as e:
        failures.append((name, traceback.format_exc()))
        print(f"  FAIL theme {name}: {e}")

# Exercise the worker pump and a real (failing) submit path.
app.submit("test", ["--versions"], lambda r: print(f"  ok  submit returned rc={r.returncode} err={r.error!r}"))
for _ in range(40):
    app.update()
    import time; time.sleep(0.05)

app.queue.shutdown()
app.destroy()

if failures:
    print("\nFAILURES:")
    for k, tb in failures:
        print(f"--- {k} ---\n{tb}")
    sys.exit(1)
print("\nSMOKE TEST PASSED")
