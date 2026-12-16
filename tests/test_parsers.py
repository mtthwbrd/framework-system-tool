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
