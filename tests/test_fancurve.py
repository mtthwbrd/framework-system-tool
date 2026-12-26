"""Fan curve safety tests. No display or framework_tool needed.

These matter more than anything else in the project: a fault here leaves the
fans pinned until the machine is power cycled.

The harness models the real system rather than calling callbacks instantly,
which is what let the earlier version pass while racing in the live app:

  * FakeEC holds the fan state the hardware would be in.
  * Commands sit in a priority queue (as in CommandQueue) until execute().
  * Executing a command changes the EC state immediately; its callback is
    only delivered by deliver(), the way the Tk thread drains results later.

So a test can stop the curve between a command executing and its result
arriving, which is exactly where the bugs were.
"""
import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from framework_system_tool.fancurve import (  # noqa: E402
    DEFAULT_CURVE,
    FanCurveController,
    interpolate,
    validate,
)

THERMAL = """  cpu_f75303@4d:   {cpu} C
  battery_temp@b:  {batt} C
  APU Fan:            0 RPM
"""


@dataclass
class Res:
    ok: bool = True
    text: str = ""


class FakeEC:
    def __init__(self, cpu=70, batt=32):
        self.fans = "auto"           # "auto" or an int duty
        self.cpu, self.batt = cpu, batt
        self.queue = []              # (priority, seq, key, args, callback)
        self.done = []               # (callback, result) awaiting delivery
        self.seq = 0
        self.log = []
        self.fail = set()            # command names that fail, e.g. {"--thermal"}
        self.blocking_restores = 0

    # CommandQueue.submit
    def submit(self, key, args, callback, priority=10, timeout=25.0):
        if any(job[2] == key for job in self.queue) or any(k == key for k, _c, _r in self._inflight()):
            return False
        self.seq += 1
        self.queue.append((priority, self.seq, key, list(args), callback))
        return True

    def _inflight(self):
        return [(getattr(cb, "_key", None), cb, r) for cb, r in self.done]

    def execute(self, count=None):
        """Run queued commands on the 'EC' in priority order."""
        ran = 0
        while self.queue and (count is None or ran < count):
            self.queue.sort(key=lambda j: (j[0], j[1]))
            _p, _s, key, args, cb = self.queue.pop(0)
            self.log.append(" ".join(args))
            name = args[0]
            if name in self.fail:
                result = Res(ok=False, text="EC error")
            elif name == "--thermal":
                result = Res(text=THERMAL.format(cpu=self.cpu, batt=self.batt))
            elif name == "--fansetduty":
                self.fans = int(args[1])
                result = Res()
            elif name == "--autofanctrl":
                self.fans = "auto"
                result = Res()
            else:
                result = Res()
            self.done.append((cb, result))
            ran += 1

    def deliver(self):
        """Deliver results, as the Tk thread's drain() does."""
        while self.done:
            cb, result = self.done.pop(0)
            cb(result)

    def settle(self, rounds=5):
        for _ in range(rounds):
            self.execute()
            self.deliver()

    def restore_blocking(self):
        self.blocking_restores += 1
        self.fans = "auto"
        return True

    def duties(self):
        return [line for line in self.log if line.startswith("--fansetduty")]


def make(ec, **kw):
    statuses = []
    c = FanCurveController(
        submit=ec.submit,
        restore_blocking=ec.restore_blocking,
        on_state_change=statuses.append,
        interval=kw.pop("interval", 5),
        **kw,
    )
    c.statuses = statuses
    return c


def run_one_cycle(c, ec, now):
    c.tick(now=now)
    ec.settle()


# --- curve maths ------------------------------------------------------------


def test_interpolation():
    assert interpolate(DEFAULT_CURVE, 20) == 0.0
    assert interpolate(DEFAULT_CURVE, 200) == 100.0
    assert interpolate(DEFAULT_CURVE, 55) == 25.0
    assert abs(interpolate(DEFAULT_CURVE, 60) - 35.0) < 0.01


def test_validation_rejects_bad_curves():
    assert validate(DEFAULT_CURVE)[0]
    assert not validate([(50, 30)])[0]
    assert not validate([(50, 60), (70, 20)])[0]
    assert not validate([(50, 0), (70, 30)])[0]
    assert not validate([(50, 0), (200, 100)])[0]


def test_interval_is_clamped():
    ec = FakeEC()
    c = make(ec, interval=0)
    assert c.interval >= 3.0


# --- normal operation -------------------------------------------------------


def test_normal_operation_sets_duty():
    ec = FakeEC(cpu=75)
    c = make(ec)
    c.start(now=1000)
    run_one_cycle(c, ec, 1005)
    assert ec.fans == 70, ec.fans          # 75 C on the default curve
    assert c.last_duty == 70
    assert c.curve_owns_fans


def test_deadband_avoids_pointless_commands():
    ec = FakeEC(cpu=75)
    c = make(ec)
    c.start(now=1000)
    run_one_cycle(c, ec, 1005)
    before = len(ec.duties())
    run_one_cycle(c, ec, 1010)
    assert len(ec.duties()) == before


def test_hysteresis_holds_duty_on_small_drop():
    ec = FakeEC(cpu=75)
    c = make(ec)
    c.start(now=1000)
    run_one_cycle(c, ec, 1005)
    count = len(ec.duties())
    ec.cpu = 73
    run_one_cycle(c, ec, 1010)
    assert len(ec.duties()) == count


def test_hottest_sensor_overrides_a_cool_chosen_sensor():
    """Driving from the battery sensor must not hold the fans low while the
    APU is at the top of the curve."""
    ec = FakeEC(cpu=90, batt=30)
    c = make(ec, sensor="battery_temp@b")
    c.start(now=1000)
    run_one_cycle(c, ec, 1005)
    assert ec.fans == 100, ec.fans


# --- the races the old tests could not see ----------------------------------


def test_late_reading_after_stop_sends_nothing():
    """The bug: a --thermal result that landed after Stop sent one last duty,
    after --autofanctrl, leaving the fans pinned."""
    ec = FakeEC(cpu=75)
    c = make(ec)
    c.start(now=1000)
    run_one_cycle(c, ec, 1005)            # curve owns the fans at 70%
    ec.cpu = 60
    c.tick(now=1010)                       # read queued
    ec.execute()                           # read executed, result not yet delivered
    c.stop("Stopped by you")               # user stops now
    ec.settle()                            # late result delivered, then restore runs
    assert ec.fans == "auto", f"fans left at {ec.fans}; log={ec.log}"
    assert ec.log[-1] == "--autofanctrl", ec.log
    assert not c.curve_owns_fans


def test_duty_queued_before_stop_is_overridden_by_restore():
    ec = FakeEC(cpu=75)
    c = make(ec)
    c.start(now=1000)
    c.tick(now=1005)
    ec.execute()
    ec.deliver()                           # reading handled, duty now queued
    assert ec.queue, "expected a queued duty"
    c.stop("Stopped by you")
    ec.settle()
    assert ec.fans == "auto", ec.log


def test_close_with_slow_work_queued_still_restores():
    """The bug: closing with a slow job queued meant the restore was discarded
    at shutdown and the app exited with the fans pinned."""
    ec = FakeEC(cpu=75)
    c = make(ec)
    c.start(now=1000)
    run_one_cycle(c, ec, 1005)
    ec.submit("overview:versions", ["--versions"], lambda r: None)
    c.stop("Application closing")          # restore queued behind/around other work
    ec.queue.clear()                       # the queue is shut down; nothing more runs
    assert c.curve_owns_fans
    assert c.shutdown() is True
    assert ec.blocking_restores == 1
    assert ec.fans == "auto"


def test_shutdown_does_nothing_when_curve_never_touched_fans():
    ec = FakeEC()
    c = make(ec)
    c.start(now=1000)                      # started but no reading yet
    assert c.shutdown() is True
    assert ec.blocking_restores == 0


def test_failed_duty_write_is_not_believed():
    """The bug: last_duty was set before the EC answered, so a refused write
    was believed and the deadband stopped any retry."""
    ec = FakeEC(cpu=75)
    c = make(ec)
    c.start(now=1000)
    ec.fail = {"--fansetduty"}
    run_one_cycle(c, ec, 1005)
    assert c.last_duty is None
    ec.fail = set()
    run_one_cycle(c, ec, 1010)
    assert ec.fans == 70 and c.last_duty == 70, (ec.fans, c.last_duty)


def test_duty_write_answered_with_ec_error_is_not_believed():
    """Real framework_tool prints "[ERROR] ..." and still exits 0 when the EC
    refuses a command (seen on hardware with --pdports and --expansion-bay).
    Uses the real Result, so this fails if Result.ok trusts the exit code."""
    from framework_system_tool.fwtool import Result
    ec = FakeEC(cpu=75)
    c = make(ec)
    c.start(now=1000)
    refused = Result(("--fansetduty", "70"), 0, "[ERROR] EC Response Code: InvalidCommand\n", "", 0.0)
    original = ec.execute

    def execute(count=None):
        original(count)
        ec.done = [(cb, refused if getattr(r, "ok", True) and ec.log[-1].startswith("--fansetduty") else r)
                   for cb, r in ec.done]

    ec.execute = execute
    run_one_cycle(c, ec, 1005)
    assert c.last_duty is None, c.last_duty


def test_two_failed_duty_writes_restore_auto():
    ec = FakeEC(cpu=75)
    c = make(ec)
    c.start(now=1000)
    ec.fail = {"--fansetduty"}
    run_one_cycle(c, ec, 1005)
    run_one_cycle(c, ec, 1010)
    assert not c.running
    assert ec.log[-1] == "--autofanctrl", ec.log


# --- watchdogs --------------------------------------------------------------


def test_two_read_failures_restore_auto():
    ec = FakeEC(cpu=75)
    c = make(ec)
    c.start(now=1000)
    run_one_cycle(c, ec, 1005)
    ec.fail = {"--thermal"}
    run_one_cycle(c, ec, 1010)
    assert c.running, "gave up after a single failure"
    run_one_cycle(c, ec, 1015)
    assert not c.running
    assert ec.fans == "auto"


def test_stuck_read_trips_staleness_watchdog():
    """The bug: a read stuck behind other work was silently deduplicated and
    the watchdog, which only checked the timer, never fired."""
    ec = FakeEC(cpu=75)
    c = make(ec)
    c.start(now=1000)
    run_one_cycle(c, ec, 1005)             # fans at 70%, owned
    c.tick(now=1010)                        # read queued but never executed
    for t in range(1011, 1040):             # timer keeps ticking every second
        c.tick(now=t)
    assert not c.running, c.status
    ec.settle()
    assert ec.fans == "auto", ec.log


def test_timer_stall_trips_watchdog():
    ec = FakeEC(cpu=75)
    c = make(ec)
    c.start(now=1000)
    run_one_cycle(c, ec, 1005)
    c.tick(now=1005 + 60)                  # Tk thread was frozen for a minute
    assert not c.running
    ec.settle()
    assert ec.fans == "auto"


def test_one_second_ticks_do_not_trip_watchdog_in_normal_use():
    """The bug: the curve ticked on the page timer, so a 10 s page refresh
    with a 3 s curve fired the watchdog in normal use."""
    ec = FakeEC(cpu=60)
    c = make(ec, interval=3)
    c.start(now=1000)
    for t in range(1001, 1120):
        c.tick(now=t)
        ec.settle()
    assert c.running, c.status


def test_clock_going_backwards_does_not_trip_watchdog():
    ec = FakeEC(cpu=70)
    c = make(ec)
    c.start(now=5000)
    c.tick(now=100)
    assert c.running


def test_exception_in_submit_restores():
    ec = FakeEC(cpu=75)
    c = make(ec)
    c.start(now=1000)
    run_one_cycle(c, ec, 1005)
    real = ec.submit

    def exploding(key, args, cb, **kw):
        if args[0] == "--thermal":
            raise RuntimeError("queue exploded")
        return real(key, args, cb, **kw)

    c.submit = exploding
    c.tick(now=1010)
    assert not c.running
    ec.settle()
    assert ec.fans == "auto"


def test_exception_in_handler_restores():
    ec = FakeEC(cpu=75)
    c = make(ec)
    c.start(now=1000)
    run_one_cycle(c, ec, 1005)
    c._pick_temperature = lambda info: (_ for _ in ()).throw(ValueError("bad"))
    run_one_cycle(c, ec, 1010)
    assert not c.running
    assert ec.fans == "auto"


# --- restores ---------------------------------------------------------------


def test_failed_restore_is_loud_and_retried():
    ec = FakeEC(cpu=75)
    c = make(ec)
    c.start(now=1000)
    run_one_cycle(c, ec, 1005)
    ec.fail = {"--autofanctrl"}
    c.stop("Test")
    ec.settle()
    assert c.curve_owns_fans
    assert any("FAILED" in s for s in c.statuses), c.statuses
    ec.fail = set()
    c.tick(now=1006)                        # too soon to retry
    c.tick(now=1020)                        # retry window passed
    ec.settle()
    assert ec.fans == "auto" and not c.curve_owns_fans


def test_stop_when_not_owning_sends_nothing():
    ec = FakeEC()
    c = make(ec)
    c.stop()
    c.start(now=1000)
    c.stop()
    ec.settle()
    assert "--autofanctrl" not in ec.log, ec.log


def test_tick_while_stopped_does_nothing():
    ec = FakeEC()
    c = make(ec)
    c.tick(now=1000)
    c.tick(now=99999)
    assert ec.log == []


# --- other fan commands go through the controller ---------------------------


def test_manual_command_stops_curve_and_takes_ownership():
    ec = FakeEC(cpu=75)
    c = make(ec)
    c.start(now=1000)
    run_one_cycle(c, ec, 1005)
    results = []
    c.manual(["--fansetduty", "40"], results.append)
    ec.settle()
    run_one_cycle(c, ec, 1010)              # curve must not resume
    assert not c.running
    assert ec.fans == 40, ec.fans
    assert not c.curve_owns_fans, "a deliberate manual setting is the user's"
    assert c.shutdown() and ec.blocking_restores == 0


def test_user_restore_stops_the_curve():
    """The bug: 'Restore automatic now' sent --autofanctrl while the curve kept
    running and pinned the fans again on the next change."""
    ec = FakeEC(cpu=75)
    c = make(ec)
    c.start(now=1000)
    run_one_cycle(c, ec, 1005)
    c.user_restore_auto()
    ec.settle()
    ec.cpu = 85
    run_one_cycle(c, ec, 1010)
    assert not c.running
    assert ec.fans == "auto", ec.log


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
    print("\nALL FAN CURVE TESTS PASSED" if not failures else f"\n{failures} FAILED")
    raise SystemExit(1 if failures else 0)
