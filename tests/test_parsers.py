"""Parser tests against the sample output published in Framework's EXAMPLES.md.

No display or framework_tool needed:  python tests/test_parsers.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from framework_system_tool.parsers import (  # noqa: E402
    parse_charge_limit,
    parse_help_flags,
    parse_outline,
    parse_power,
    parse_privacy,
    parse_thermal,
    parse_versions,
)

REAL = Path(__file__).resolve().parent / "real_output" / "fedora"


def real(name: str) -> str:
    return (REAL / f"{name}.txt").read_text(encoding="utf-8")

POWER = """Battery Cutoff:     Not cut off
Charger Status
  AC is:            connected
  Charger Voltage:  17800mV
  Charger Current:  2740mA
                    0.70C
  Chg Input Current:3084mA
  Battery SoC:      92%
Battery Status
  AC is:            connected
  Battery is:       connected
  Battery LFCC:     3713 mAh (Last Full Charge Capacity)
  Battery Capacity: 3387 mAh
                    60.146 Wh
  Charge level:     91%
  Manufacturer:     NVT
  Model Number:     FRANGWA
  Serial Number:    038F
  Battery Type:     LION
  Present Voltage:  14.821 V
  Present Rate:     943 mA
  Design Capacity:  3915 mAh
                    60.604 Wh
  Design Voltage:   15.480 V
  Cycle Count:      64
  Battery charging
"""

THERMAL = """  local_f75397@4c: 36 C
  cpu_f75303@4d:   37 C
  battery_temp@b:  32 C
  ddr_f75303@4d:   35 C
  peci-temp:       42 C
  APU Fan:            0 RPM
  AP Throttle Status
    Soft:        false
    Hard:        false
"""

VERSIONS = """Mainboard Hardware
  Type:           Laptop 13 (AMD Ryzen 7040 Series)
  Revision:       MassProduction
UEFI BIOS
  Version:        03.16
  Release Date:   03/10/2025
EC Firmware
  Build version:  lilac-3.0.0-1541dc6 2025-05-05 11:31:24 zoid@localhost
  Current image:  RO
PD Controllers
  Right (01):       0.0.0E (MainFw)
  Left  (23):       0.0.0E (MainFw)
Touchpad
  Firmware Version: v0E07
"""

HELP = """      --charge-limit [<CHARGE_LIMIT>]
          Get or set max charge limit
      --fp-led-level [<FP_LED_LEVEL>]
  -v, --verbose...
      --thermal
"""


def test_power():
    p = parse_power(POWER)
    assert p.ac_connected is True
    assert p.charging is True
    assert p.charge_level == 91
    assert p.lfcc_mah == 3713
    assert p.design_mah == 3915
    # Wh figures are unlabelled continuation lines under the mAh value.
    assert p.capacity_wh == 60.146
    assert p.design_wh == 60.604
    assert p.cycle_count == 64
    assert p.manufacturer == "NVT"
    assert p.chemistry == "LION"
    assert round(p.health_percent, 1) == 94.8


def test_thermal():
    t = parse_thermal(THERMAL)
    assert len(t.sensors) == 5
    assert t.fans == [("APU Fan", 0)]
    assert t.throttle_soft is False
    assert t.throttle_hard is False
    assert t.hottest == ("peci-temp", 42.0)


def test_thermal_degree_sign_and_crlf():
    t = parse_thermal("  cpu_f75303@4d: 37 \u00b0C\r\n  ddr: 35C\r\n  APU Fan:  2100 RPM\r\n")
    assert [n for n, _v in t.sensors] == ["cpu_f75303@4d", "ddr"], t.sensors
    assert t.fans == [("APU Fan", 2100)], t.fans


def test_versions():
    v = parse_versions(VERSIONS)
    assert v.board_type == "Laptop 13 (AMD Ryzen 7040 Series)"
    assert v.board_revision == "MassProduction"
    assert v.bios_version == "03.16"
    assert v.bios_date == "03/10/2025"
    assert v.ec_image == "RO"
    assert v.ec_build.startswith("lilac-3.0.0")


def test_charge_limit():
    # Wording has changed between tool releases, so all three must parse.
    assert parse_charge_limit("Minimum charge limit: 0%\nMaximum charge limit: 80%") == (0, 80)
    assert parse_charge_limit("Charge limit: 80%") == (None, 80)
    assert parse_charge_limit("Max charge limit: 100%") == (None, 100)
    # Min and max on one line, in either order.
    assert parse_charge_limit("Minimum 0%, Maximum 80%") == (0, 80)
    assert parse_charge_limit("Maximum: 85%  Minimum: 20%") == (20, 85)
    assert parse_charge_limit("ChargeLimit: 60 %") == (None, 60)


def test_privacy():
    assert parse_privacy(
        "Privacy Slider\n  Camera Switch:     On\n  Microphone Switch: Off\n"
    ) == ("On", "Off")


def test_help_flags():
    flags = parse_help_flags(HELP)
    assert {"charge-limit", "fp-led-level", "verbose", "thermal"} <= flags
    assert "expansion-bay" not in flags


def test_outline_continuation():
    roots = parse_outline("Battery Capacity: 3387 mAh\n                  60.146 Wh\n")
    assert roots[0].children[0].key == "60.146 Wh"



# --- Real output: Framework 13 AMD, Fedora 44, framework_tool 0.6.7 ----------
# Captured through the pkexec wrapper; every one exited 0.


def test_real_power():
    info = parse_power(real("power_vv"))
    assert info.ac_connected is False and info.charging is False
    assert (info.lfcc_mah, info.design_mah, info.cycle_count) == (3321, 3915, 407)
    assert info.serial == "REDACTED"
    assert round(info.health_percent, 1) == 84.8


def test_real_thermal_unknown_throttle_is_not_reported():
    from framework_system_tool.parsers import throttle_summary
    info = parse_thermal(real("thermal"))
    assert [n for n, _v in info.sensors] == ["local_f75303@4d", "cpu_f75303@4d", "ddr_f75303@4d", "cpu@4c"]
    assert info.fans == [("APU Fan", 2580)]
    assert info.throttle_soft is None and info.throttle_hard is None
    assert throttle_summary(info) == ("Not reported", False)
    assert throttle_summary(parse_thermal(THERMAL)) == ("None", False)


def test_real_versions_and_board_size():
    from framework_system_tool.parsers import board_size
    info = parse_versions(real("versions"))
    assert info.bios_version == "03.20" and info.ec_image == "RO"
    assert board_size(info.board_type) == 13
    assert board_size("Laptop 16 (AMD Ryzen 7040 Series)") == 16
    assert board_size("Laptop 12 (13th Gen Intel Core)") == 12
    assert board_size("Standard PC (Q35 + ICH9, 2009)") is None
    assert board_size(None) is None


def test_tool_version_reads_the_version_line():
    from framework_system_tool.parsers import tool_version
    assert tool_version(real("version")) == "0.6.7"
    assert tool_version("framework_tool 0.6.5\n") == "0.6.5"
    assert tool_version("") == ""


def test_real_charge_limit_and_privacy():
    from framework_system_tool.parsers import privacy_engaged
    assert parse_charge_limit(real("charge-limit")) == (0, 100)
    camera, mic = parse_privacy(real("privacy"))
    assert (camera, mic) == ("Disconnected", "Disconnected")
    # "Red = Device Disconnected": the slider is engaged and cuts the device off.
    assert privacy_engaged("Disconnected") is True
    assert privacy_engaged("Connected") is False
    # Older wording, from Framework's EXAMPLES.md.
    assert privacy_engaged("Off") is True and privacy_engaged("On") is False
    assert privacy_engaged("something new") is None


def test_ec_error_lines_with_exit_code_zero():
    from framework_system_tool.fwtool import Result
    from framework_system_tool.parsers import ec_error
    assert ec_error(real("pdports")) == "EC Response Code: InvalidCommand"
    assert ec_error(real("expansion-bay")) == "Response(InvalidCommand)"
    assert ec_error(real("audio-card-info")) == "No Framework Audio Cards detected"
    assert ec_error(real("power_vv")) is None
    # The EC console logs "err" mid-line; only a leading [ERROR] counts.
    assert ec_error(real("console_recent")) is None

    def res(text):
        return Result(("--x",), 0, text, "", 0.0)
    assert not res(real("pdports")).ok
    assert not res(real("expansion-bay")).ok
    assert not res("[ERROR] EC Response Code: InvalidCommand\n").ok
    assert res(real("power_vv")).ok and res("").ok
    # An error line next to real data is shown but does not fail the read.
    assert res("Mainboard Hardware\n  Type:  Laptop 13\n[ERROR] PD controller timeout\n").ok


def test_error_output_summary_for_cards():
    from framework_system_tool.parsers import summarise_error_output
    assert summarise_error_output(real("pdports")) == ("Not supported by this EC", True)
    assert summarise_error_output(real("expansion-bay")) == ("Not supported by this EC", True)
    assert summarise_error_output(real("audio-card-info")) == ("None connected", False)
    assert summarise_error_output(real("dp-hdmi-info")) == ("None connected", False)
    assert summarise_error_output("[ERROR] Something else broke\n") == ("Something else broke", True)
    assert summarise_error_output(real("pd-info")) is None


def test_mock_serves_real_output():
    import os
    import subprocess
    mock = Path(__file__).resolve().parent / "mock_framework_tool.py"
    env = dict(os.environ, FWTOOL_MOCK_REAL=str(REAL))
    out = subprocess.run([sys.executable, str(mock), "--driver", "portio", "--power", "-vv"],
                         capture_output=True, text=True, env=env, timeout=20)
    assert out.returncode == 0 and out.stdout == real("power_vv"), out
    out = subprocess.run([sys.executable, str(mock), "--console", "recent"],
                         capture_output=True, text=True, env=env, timeout=20)
    assert out.stdout == real("console_recent")


def test_board_only_queries():
    from framework_system_tool.fwtool import query_applies
    assert not query_applies("--stylus-battery", 13)
    assert query_applies("--stylus-battery", 12)
    assert not query_applies("expansion-bay", 13) and query_applies("expansion-bay", 16)
    assert query_applies("--stylus-battery", None)
    assert query_applies("--power", 13)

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
    print("\nALL PARSER TESTS PASSED" if not failures else f"\n{failures} FAILED")
    raise SystemExit(1 if failures else 0)
