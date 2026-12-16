"""Headless smoke test: build every page, switch to each, run both refresh
paths, cycle all three themes. Nothing here needs framework_tool to exist."""
import os, sys, traceback
os.environ.setdefault("XDG_CONFIG_HOME", "/tmp/fwcfg")

from framework_system_tool.config import Config, configure_logging
configure_logging(True)
from framework_system_tool.app import Application
from framework_system_tool import theme

cfg = Config()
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
