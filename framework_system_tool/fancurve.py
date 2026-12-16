"""Fan curve control.

This is the only feature here that can leave the machine in a worse state than
it found it. A manual fan duty persists in the EC until something clears it,
so if this code stops with the fans pinned at 20%, they stay at 20% until the
machine is power cycled.

The rules, each of which exists because an earlier version broke it:

  * Ownership is tracked, not inferred. `curve_owns_fans` is set the moment
    the curve sends a duty and cleared only when --autofanctrl is confirmed.
    Every exit path keys off it.
  * Every callback carries the generation it was issued under. A reading that
    lands after Stop belongs to a finished run and is ignored. (It used to
    send one last duty, after the restore, so the fans stayed pinned.)
  * The watchdog measures the age of the last *completed* temperature read,
    not whether the timer is ticking. A read stuck behind other work, or a
    worker blocked on a hung process, now trips it.
  * A second watchdog measures gaps between ticks, which catches a stalled Tk
    thread once it recovers.
  * A duty is believed only once the EC accepted it.
  * A restore that fails is retried on every tick and again at exit, and the
    status stays loud until one succeeds.
  * Any other fan command (manual duty, Return to automatic, a profile) goes
    through here and stops the curve first, so two things never fight over
    the fans.
  * At exit the application shuts the command queue down and calls
    `restore_blocking()`, which runs --autofanctrl directly with the same
    path, driver and privilege helper as every other call. Queued work is no
    longer able to swallow it.

None of that survives a hard power loss. The EC's own over-temperature
protection does, and nothing here can disable it: it still throttles and
still halts the machine regardless of the requested duty.
"""

from __future__ import annotations

import atexit
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field

log = logging.getLogger(__name__)

# A curve point is (temperature in Celsius, duty in percent).
Point = tuple[float, float]

DEFAULT_CURVE: list[Point] = [(45.0, 0.0), (55.0, 25.0), (65.0, 45.0), (75.0, 70.0), (85.0, 100.0)]

MIN_INTERVAL = 3.0
DEFAULT_INTERVAL = 5.0
# Below this, changes are not worth a command to the EC.
DUTY_DEADBAND = 4.0
# Falling temperature must drop this far below the rising threshold before the
# duty comes back down, so the fan does not oscillate around a curve point.
HYSTERESIS_C = 3.0
# How many intervals without a fresh reading, or without a tick, before
# control is handed back to the EC.
MAX_MISSED_INTERVALS = 3
# Between retries of a restore that failed.
RESTORE_RETRY_S = 10.0

# Queue keys and priority. Fan traffic uses the safety lane so it never waits
# behind slow reads such as --versions.
KEY_READ = "fancurve:read"
KEY_AUTO = "fancurve:auto"
PRIORITY = 0


def interpolate(curve: list[Point], temperature: float) -> float:
    """Duty for a temperature, linear between points, clamped at both ends."""
    if not curve:
        return 0.0
    points = sorted(curve)
    if temperature <= points[0][0]:
        return points[0][1]
    if temperature >= points[-1][0]:
        return points[-1][1]
    for (t0, d0), (t1, d1) in zip(points, points[1:], strict=False):
        if t0 <= temperature <= t1:
            if t1 == t0:
                return d1
            ratio = (temperature - t0) / (t1 - t0)
            return d0 + ratio * (d1 - d0)
    return points[-1][1]


def validate(curve: list[Point]) -> tuple[bool, str]:
    if len(curve) < 2:
        return False, "A curve needs at least two points."
    points = sorted(curve)
    for temp, duty in points:
        if not 0 <= temp <= 120:
            return False, f"Temperature {temp} is outside 0 to 120 C."
        if not 0 <= duty <= 100:
            return False, f"Duty {duty} is outside 0 to 100%."
    duties = [d for _t, d in points]
    if duties != sorted(duties):
        return False, "Duty must not fall as temperature rises."
    if points[-1][1] < 60:
        return False, "The top of the curve should be at least 60% so the fans can respond."
    return True, ""


Submit = Callable[..., bool]


@dataclass
class FanCurveController:
    """Drives fan duty from measured temperature.

    No thread of its own. The application calls `tick()` from a dedicated Tk
    timer about once a second, independent of the page refresh timers, and
    all EC traffic goes through the shared command queue.

    submit(key, args, callback, priority=...) -> bool   queue a command
    restore_blocking() -> bool                            run --autofanctrl now,
                                                          bypassing the queue
    """

    submit: Submit
    restore_blocking: Callable[[], bool] = lambda: False
    on_state_change: Callable[[str], None] = lambda _msg: None

    curve: list[Point] = field(default_factory=lambda: list(DEFAULT_CURVE))
    interval: float = DEFAULT_INTERVAL
    sensor: str = ""  # empty means hottest sensor

    running: bool = False
    # True from the moment the curve sends a duty until --autofanctrl is
    # confirmed. This, not `running`, is what every exit path checks.
    curve_owns_fans: bool = False
    generation: int = 0

    last_temperature: float | None = None
    last_duty: float | None = None
    status: str = "Stopped"

    _last_tick: float = 0.0
    _last_read_request: float = 0.0
    _last_good_read: float = 0.0
    _last_restore_attempt: float = 0.0
    _read_failures: int = 0
    _write_failures: int = 0
    _restore_failed: bool = False

    def __post_init__(self) -> None:
        self.interval = max(MIN_INTERVAL, float(self.interval))
        atexit.register(self._atexit_restore)

    # -- lifecycle

    def start(self, now: float | None = None) -> tuple[bool, str]:
        ok, message = validate(self.curve)
        if not ok:
            return False, message
        now = time.monotonic() if now is None else now
        self.interval = max(MIN_INTERVAL, float(self.interval))
        self.generation += 1
        self.running = True
        self._last_tick = now
        self._last_read_request = 0.0
        # Count the start as a good reading so the staleness watchdog gives
        # the first read a full window to arrive.
        self._last_good_read = now
        self._read_failures = 0
        self._write_failures = 0
        self.last_duty = None
        self._set_status("Starting")
        return True, ""

    def stop(self, reason: str = "Stopped") -> None:
        """Stop the curve and, if it changed the fans, hand them back to the EC."""
        was_running = self.running
        self.running = False
        # Anything still in flight from this run is now stale.
        self.generation += 1
        self.last_duty = None
        if self.curve_owns_fans:
            self.restore_auto(reason)
        elif was_running:
            self._set_status(reason)

    def restore_auto(self, reason: str, now: float | None = None) -> None:
        """Queue --autofanctrl. Safe to call repeatedly."""
        self.running = False
        self.generation += 1
        # Stamped with the controller's own tick time, so retries and tests
        # share one clock.
        self._last_restore_attempt = self._last_tick if now is None else now

        def done(result) -> None:
            if getattr(result, "ok", False):
                self.curve_owns_fans = False
                self._restore_failed = False
                self._set_status(f"{reason}. Automatic fan control restored.")
            else:
                self._restore_failed = True
                self._set_status(
                    f"{reason}, but restoring automatic fan control FAILED and will be retried. "
                    "If this persists, run: framework_tool --autofanctrl"
                )

        # False means a restore is already queued, which does the same job.
        self.submit(KEY_AUTO, ["--autofanctrl"], done, priority=PRIORITY)

    def manual(self, args: list[str], callback: Callable) -> bool:
        """Run a user fan command (manual duty or RPM, or a profile's fan step).

        Stops the curve first so the two cannot fight. The user then owns the
        fans: a deliberate manual setting is meant to persist, so exit does
        not undo it.
        """
        if self.running:
            self.running = False
            self.generation += 1
            self.last_duty = None
            self._set_status("Stopped: a manual fan setting took over")

        def done(result) -> None:
            if getattr(result, "ok", False):
                self.curve_owns_fans = False
                self._restore_failed = False
            callback(result)

        key = "fancurve:manual:" + "-".join(args)
        return self.submit(key, args, done, priority=PRIORITY)

    def user_restore_auto(self) -> None:
        """Return to automatic, from the user."""
        self.running = False
        self.generation += 1
        self.last_duty = None
        # Claim ownership so a failure is retried and covered at exit.
        self.curve_owns_fans = True
        self.restore_auto("Returned to automatic by you")

    def shutdown(self) -> bool:
        """Final restore at application exit. The command queue must already
        be shut down. Returns True if the fans are known to be on automatic."""
        self.running = False
        self.generation += 1
        if not self.curve_owns_fans:
            return True
        log.warning("Restoring automatic fan control at exit")
        ok = False
        try:
            ok = bool(self.restore_blocking())
        except Exception:  # noqa: BLE001
            log.exception("Fan restore at exit raised")
        if ok:
            self.curve_owns_fans = False
        else:
            log.error("Could not restore automatic fan control at exit. Run: framework_tool --autofanctrl")
        return ok

    def _atexit_restore(self) -> None:
        # Normally shutdown() has already run and this does nothing. It covers
        # an exit that skipped the window's close handler.
        if self.curve_owns_fans:
            self.shutdown()

    # -- control loop

    def tick(self, now: float | None = None) -> None:
        """Called about once a second from the application's fan timer."""
        now = time.monotonic() if now is None else now
        gap = now - self._last_tick
        self._last_tick = now

        # A restore that failed is retried until it works, curve running or not.
        if not self.running:
            if self.curve_owns_fans and self._restore_failed and now - self._last_restore_attempt >= RESTORE_RETRY_S:
                self.restore_auto("Retrying")
            return

        limit = self.interval * MAX_MISSED_INTERVALS
        if gap > limit:
            # The Tk thread stalled. Whatever the fans are doing was decided
            # on a reading of unknown age.
            log.warning("Fan curve timer stalled for %.1fs", gap)
            self.restore_auto("Control loop stalled")
            return
        if gap < 0:
            # Clock stepped backwards (suspend, NTP). Restart the windows.
            self._last_good_read = now
            self._last_read_request = 0.0
            return
        if now - self._last_good_read > limit:
            # No completed reading for too long: stuck behind other work, a
            # hung process, or repeated failures we never heard back from.
            log.warning("No fresh temperature for %.1fs", now - self._last_good_read)
            self.restore_auto("Lost temperature readings")
            return

        if now - self._last_read_request < self.interval:
            return
        self._last_read_request = now
        generation = self.generation
        try:
            # A False return means the previous read is still outstanding.
            # Nothing to do: the staleness check above is what catches it.
            self.submit(KEY_READ, ["--thermal"], lambda r: self._on_thermal(r, generation), priority=PRIORITY)
        except Exception as exc:  # noqa: BLE001
            log.exception("Fan curve submit failed")
            self.restore_auto(f"Control loop error: {exc}")

    def _on_thermal(self, result, generation: int) -> None:
        if generation != self.generation or not self.running:
            return  # from a run that has since stopped
        try:
            self._handle_thermal(result, generation)
        except Exception as exc:  # noqa: BLE001
            log.exception("Fan curve reading handler failed")
            self.restore_auto(f"Control loop error: {exc}")

    def _handle_thermal(self, result, generation: int) -> None:
        from .parsers import parse_thermal

        if not getattr(result, "ok", False):
            self._read_failures += 1
            if self._read_failures >= 2:
                self.restore_auto("Temperature read failed twice")
            else:
                self._set_status("Temperature read failed, retrying")
            return

        info = parse_thermal(result.text)
        temperature = self._pick_temperature(info)
        if temperature is None:
            self._read_failures += 1
            if self._read_failures >= 2:
                self.restore_auto("No usable temperature sensor")
            return

        self._read_failures = 0
        # The latest tick time, rather than the clock, so tests can drive time.
        self._last_good_read = self._last_tick
        self.last_temperature = temperature
        target = interpolate(self.curve, temperature)

        # Driving from one chosen sensor must not starve the hottest part of
        # the machine. If anything reaches the top of the curve, run flat out.
        hottest = info.hottest
        top_temp = max(t for t, _d in self.curve)
        if hottest and hottest[1] >= top_temp:
            target = 100.0

        if self.last_duty is not None:
            change = target - self.last_duty
            if abs(change) < DUTY_DEADBAND:
                self._set_status(self._describe(temperature, self.last_duty))
                return
            if change < 0 and not self._hysteresis_clear(temperature):
                self._set_status(self._describe(temperature, self.last_duty) + ", holding")
                return

        duty = int(round(target))
        # Ownership starts when the command is sent, not when it is confirmed:
        # if the result is lost, the fans may already have changed.
        self.curve_owns_fans = True

        def done(cmd_result) -> None:
            if generation != self.generation:
                return
            if getattr(cmd_result, "ok", False):
                self.last_duty = float(duty)
                self._write_failures = 0
                self._set_status(self._describe(temperature, duty))
            else:
                # Do not believe a duty the EC refused. Clearing it forces a
                # resend on the next reading instead of a deadband skip.
                self.last_duty = None
                self._write_failures += 1
                if self._write_failures >= 2:
                    self.restore_auto("Could not set fan duty twice")
                else:
                    self._set_status("Setting fan duty failed, retrying")

        self.submit(f"fancurve:duty:{duty}", ["--fansetduty", str(duty)], done, priority=PRIORITY)

    def _hysteresis_clear(self, temperature: float) -> bool:
        """True when the temperature has fallen far enough to reduce duty."""
        if self.last_duty is None:
            return True
        # The temperature the current duty corresponds to on the way up; the
        # reading must be meaningfully below it before stepping down.
        for temp, duty in sorted(self.curve):
            if duty >= self.last_duty:
                return temperature < temp - HYSTERESIS_C
        return True

    def _pick_temperature(self, info) -> float | None:
        if self.sensor:
            for name, value in info.sensors:
                if name == self.sensor:
                    return value
            return None
        hottest = info.hottest
        return hottest[1] if hottest else None

    def _describe(self, temperature: float, duty: float) -> str:
        source = self.sensor or "hottest sensor"
        return f"Running. {source} {temperature:.0f} C, fans {duty:.0f}%"

    def _set_status(self, message: str) -> None:
        self.status = message
        try:
            self.on_state_change(message)
        except Exception:  # noqa: BLE001
            log.debug("Fan curve status callback failed", exc_info=True)
