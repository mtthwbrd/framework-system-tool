#!/usr/bin/env python3
import os
import sys
import time
a = sys.argv[1:]
# Test hooks: FWTOOL_MOCK_LOG records every call, FWTOOL_MOCK_SLOW makes
# --versions take that many seconds (to put slow work in the queue).
if os.environ.get("FWTOOL_MOCK_LOG"):
    with open(os.environ["FWTOOL_MOCK_LOG"], "a", encoding="utf-8") as fh:
        fh.write(" ".join(a) + "\n")
if "--versions" in a and os.environ.get("FWTOOL_MOCK_SLOW"):
    time.sleep(float(os.environ["FWTOOL_MOCK_SLOW"]))
# FWTOOL_MOCK_REAL=<dir> serves output captured on real hardware
# (tests/real_output/<os>/), named after the arguments without dashes and
# --driver: "--power -vv" is power_vv.txt. Missing files fall through to the
# built-in samples below.
if os.environ.get("FWTOOL_MOCK_REAL"):
    real_args, skip = [], False
    for arg in a:
        if skip:
            skip = False
        elif arg == "--driver":
            skip = True
        elif not arg.startswith("--driver="):
            real_args.append(arg.lstrip("-"))
    capture = os.path.join(os.environ["FWTOOL_MOCK_REAL"], "_".join(real_args or ["help"]) + ".txt")
    if os.path.isfile(capture):
        with open(capture, encoding="utf-8") as fh:
            sys.stdout.write(fh.read())
        sys.exit(0)
def has(f): return f in a
if not a or has("--help"):
    print("""Swiss army knife for Framework laptops

Usage: framework_tool [OPTIONS]

Options:
  -v, --verbose...
      --versions
      --version
      --esrt
      --power
      --thermal
      --thermalget
      --sensors
      --fansetduty [<FANSETDUTY>...]
      --fansetrpm [<FANSETRPM>...]
      --autofanctrl
      --pdports
      --pd-info
      --dp-hdmi-info
      --audio-card-info
      --privacy
      --intrusion
      --inputdeck
      --inputdeck-mode <INPUTDECK_MODE>
      --charge-limit [<CHARGE_LIMIT>]
      --charge-current-limit <CHARGE_CURRENT_LIMIT>...
      --charge-rate-limit <CHARGE_RATE_LIMIT>...
      --fp-led-level [<FP_LED_LEVEL>]
      --fp-brightness [<FP_BRIGHTNESS>]
      --kblight [<KBLIGHT>]
      --tablet-mode <TABLET_MODE>
      --touchscreen-enable <TOUCHSCREEN_ENABLE>
      --console <CONSOLE>
      --driver <DRIVER>
  -h, --help""")
elif has("--version"):
    print("framework_tool 0.6.5")
elif has("--versions"):
    print("""Mainboard Hardware
  Type:           Laptop 13 (AMD Ryzen 7040 Series)
  Revision:       MassProduction
UEFI BIOS
  Version:        03.16
  Release Date:   03/10/2025
EC Firmware
  Build version:  lotus-3.16-abc1234 2025-04-01 09:12:00 build@fw
  Current image:  RO
PD Controllers
  Right (01):       0.0.0E (MainFw)
  Left  (23):       0.0.0E (MainFw)
Touchpad
  Firmware Version: v0E07""")
elif has("--power"):
    print("""Battery Cutoff:     Not cut off
Charger Status
  AC is:            connected
  Charger Voltage:  17800mV
  Charger Current:  2740mA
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
  Battery charging""")
elif has("--charge-limit"):
    print("Minimum charge limit: 0%"); print("Maximum charge limit: 80%")
elif has("--thermal"):
    print("""  local_f75397@4c: 36 C
  cpu_f75303@4d:   37 C
  battery_temp@b:  32 C
  ddr_f75303@4d:   35 C
  peci-temp:       42 C
  APU Fan:            0 RPM
  AP Throttle Status
    Soft:        false
    Hard:        false""")
elif has("--thermalget"):
    print("""sensor  warn  high  halt   fan_off fan_max   name
  0        -    88     98     40      75     local_f75397@4c
  1        -    88     98     40      78     cpu_f75303@4d""")
elif has("--privacy"):
    print("Privacy Slider\n  Camera Switch:     On\n  Microphone Switch: Off")
elif has("--kblight"):
    print("Keyboard backlight: 5%")
elif has("--fp-led-level"):
    print("Fingerprint LED Brightness\n  Requested:  Low\n  Brightness: 15%")
elif has("--kblight") or has("--autofanctrl") or has("--fansetduty") or has("--fansetrpm"):
    pass
elif has("--fp-brightness"):
    print("Fingerprint LED Brightness\n  Requested:  Auto\n  Brightness: 55%")
elif has("--pdports"):
    print("""USB-C Port 0:
  PD Contract:   Yes
  Power Role:    Sink
  Negotiated:    20.000 V, 3250 mA, 65.0 W
  CC Polarity:   CC2""")
elif has("--inputdeck"):
    print("Input Deck\n  Chassis Closed:      true\n  Touchpad:            Present (7)")
elif has("--sensors"):
    print("ALS:   76 Lux")
elif has("--console"):
    print("[53694.741000 Battery 62% (Display 61.1 %) / 3h:18 to empty]")
else:
    print("Unsupported in mock", file=sys.stderr); sys.exit(1)
