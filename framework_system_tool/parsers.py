"""Parsers for framework_tool output.

Framework state plainly that the command line offers no stable interface and
is meant for manual use, so nothing here assumes a fixed schema. Output is
indentation-structured "Key: Value" text, which parses into a generic tree.
Panels then look up keys by fuzzy match, and every panel keeps the raw text
one click away so a format change degrades to "the value went blank" rather
than "the app broke".
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# --- Generic outline parsing ------------------------------------------------


@dataclass
class Node:
    key: str
    value: str = ""
    depth: int = 0
    children: list[Node] = field(default_factory=list)

    def walk(self):
        yield self
        for child in self.children:
            yield from child.walk()


def parse_outline(text: str) -> list[Node]:
    """Turn indentation-structured output into a node tree.

    Handles three line shapes seen in framework_tool output:
      "Key:            Value"   -> key/value pair
      "Section Name"            -> parent with no value
      "                58.96 Wh"-> continuation, attached as a valueless child
    """
    roots: list[Node] = []
    # Stack of (indent, node). Root level is indent -1.
    stack: list[tuple[int, Node | None]] = [(-1, None)]

    for raw in text.splitlines():
        if not raw.strip():
            continue
        indent = len(raw) - len(raw.lstrip())
        stripped = raw.strip()

        key, _, value = stripped.partition(":")
        if _:
            key, value = key.strip(), value.strip()
        else:
            key, value = stripped, ""

        node = Node(key=key, value=value, depth=indent)

        while stack and stack[-1][0] >= indent:
            stack.pop()
        parent = stack[-1][1] if stack else None
        if parent is None:
            roots.append(node)
        else:
            parent.children.append(node)
        stack.append((indent, node))

    return roots


def flatten(nodes: list[Node]) -> dict[str, str]:
    """Flat lookup of normalised key -> value.

    Later duplicates win, which matters for repeated keys such as "AC is",
    where the Battery Status block is the more useful of the two.
    """
    out: dict[str, str] = {}
    for root in nodes:
        for node in root.walk():
            if node.key:
                out[normalise(node.key)] = node.value
    return out


def normalise(key: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", key.lower()).strip()


def find(flat: dict[str, str], *candidates: str, contains: bool = True) -> str | None:
    """Look up the first matching key, exact first then substring."""
    for candidate in candidates:
        norm = normalise(candidate)
        if norm in flat:
            return flat[norm]
    if not contains:
        return None
    for candidate in candidates:
        norm = normalise(candidate)
        for key, value in flat.items():
            if norm in key:
                return value
    return None


def has_flag_line(text: str, phrase: str) -> bool:
    """True if a bare status line is present, e.g. 'Battery discharging'."""
    needle = normalise(phrase)
    return any(normalise(line) == needle for line in text.splitlines())


# --- Numeric extraction -----------------------------------------------------

_NUM = re.compile(r"(-?\d+(?:\.\d+)?)")


def number(value: str | None) -> float | None:
    if not value:
        return None
    match = _NUM.search(value)
    return float(match.group(1)) if match else None


def percent(value: str | None) -> int | None:
    n = number(value)
    return int(round(n)) if n is not None else None


# --- Command-specific extraction -------------------------------------------


@dataclass
class PowerInfo:
    ac_connected: bool | None = None
    charging: bool | None = None
    charge_level: int | None = None
    lfcc_mah: float | None = None
    design_mah: float | None = None
    capacity_mah: float | None = None
    capacity_wh: float | None = None
    design_wh: float | None = None
    cycle_count: int | None = None
    voltage_v: float | None = None
    rate_ma: float | None = None
    charger_voltage_mv: float | None = None
    charger_current_ma: float | None = None
    manufacturer: str | None = None
    model: str | None = None
    serial: str | None = None
    chemistry: str | None = None
    raw: str = ""

    @property
    def health_percent(self) -> float | None:
        """Last full charge capacity as a share of design capacity."""
        if self.lfcc_mah and self.design_mah:
            return 100.0 * self.lfcc_mah / self.design_mah
        return None


def parse_power(text: str) -> PowerInfo:
    """Parse `--power -vv`.

    Verbose output nests Charger Status and Battery Status blocks, each with
    its own "AC is" line. The flat map keeps the last one, which is the
    battery's view and the one worth showing.
    """
    info = PowerInfo(raw=text)
    flat = flatten(parse_outline(text))

    ac = find(flat, "AC is")
    if ac:
        info.ac_connected = "not" not in ac.lower()

    if has_flag_line(text, "Battery charging"):
        info.charging = True
    elif has_flag_line(text, "Battery discharging"):
        info.charging = False

    info.charge_level = percent(find(flat, "Charge level", "Battery SoC"))
    info.lfcc_mah = number(find(flat, "Battery LFCC"))
    info.design_mah = number(find(flat, "Design Capacity"))
    info.capacity_mah = number(find(flat, "Battery Capacity"))
    info.cycle_count = percent(find(flat, "Cycle Count"))
    info.voltage_v = number(find(flat, "Present Voltage"))
    info.rate_ma = number(find(flat, "Present Rate"))
    info.charger_voltage_mv = number(find(flat, "Charger Voltage"))
    info.charger_current_ma = number(find(flat, "Charger Current"))
    info.manufacturer = find(flat, "Manufacturer")
    info.model = find(flat, "Model Number")
    info.serial = find(flat, "Serial Number")
    info.chemistry = find(flat, "Battery Type")

    # Wh figures appear as unlabelled continuation lines under the mAh value,
    # so pick them out positionally instead of by key.
    for root in parse_outline(text):
        for node in root.walk():
            if normalise(node.key).startswith("battery capacity"):
                for child in node.children:
                    if "wh" in child.key.lower():
                        info.capacity_wh = number(child.key)
            if normalise(node.key).startswith("design capacity"):
                for child in node.children:
                    if "wh" in child.key.lower():
                        info.design_wh = number(child.key)
    return info


@dataclass
class ThermalInfo:
    sensors: list[tuple[str, float]] = field(default_factory=list)
    fans: list[tuple[str, int]] = field(default_factory=list)
    throttle_soft: bool | None = None
    throttle_hard: bool | None = None
    raw: str = ""

    @property
    def hottest(self) -> tuple[str, float] | None:
        return max(self.sensors, key=lambda s: s[1]) if self.sensors else None


# Accepts "36 C", "36C" and "36 °C". Firmware or tool builds that print the
# degree sign previously produced no sensors at all.
_TEMP_LINE = re.compile(r"^\s*(?P<name>[^:]+):\s*(?P<val>-?\d+(?:\.\d+)?)\s*°?\s*C\b")
_FAN_LINE = re.compile(r"^\s*(?P<name>[^:]+):\s*(?P<val>\d+)\s*RPM\b", re.IGNORECASE)


def parse_thermal(text: str) -> ThermalInfo:
    """Parse `--thermal`. Sensor names come from the EC firmware and vary by
    board, so they are read as-is rather than matched against a known list."""
    info = ThermalInfo(raw=text)
    for line in text.splitlines():
        fan = _FAN_LINE.match(line)
        if fan:
            info.fans.append((fan.group("name").strip(), int(fan.group("val"))))
            continue
        temp = _TEMP_LINE.match(line)
        if temp:
            info.sensors.append((temp.group("name").strip(), float(temp.group("val"))))

    flat = flatten(parse_outline(text))
    soft = find(flat, "Soft", contains=False)
    hard = find(flat, "Hard", contains=False)
    if soft:
        info.throttle_soft = soft.strip().lower() == "true"
    if hard:
        info.throttle_hard = hard.strip().lower() == "true"
    return info


@dataclass
class VersionInfo:
    board_type: str | None = None
    board_revision: str | None = None
    bios_version: str | None = None
    bios_date: str | None = None
    ec_build: str | None = None
    ec_image: str | None = None
    raw: str = ""


def parse_versions(text: str) -> VersionInfo:
    info = VersionInfo(raw=text)
    for root in parse_outline(text):
        head = normalise(root.key)
        if head.startswith("mainboard hardware"):
            for child in root.children:
                if normalise(child.key) == "type":
                    info.board_type = child.value
                elif normalise(child.key) == "revision":
                    info.board_revision = child.value
        elif "bios" in head:
            for child in root.children:
                if normalise(child.key) == "version":
                    info.bios_version = child.value
                elif "release date" in normalise(child.key):
                    info.bios_date = child.value
        elif head.startswith("ec firmware"):
            for child in root.children:
                if "build version" in normalise(child.key):
                    info.ec_build = child.value
                elif "current image" in normalise(child.key):
                    info.ec_image = child.value
    return info


def parse_charge_limit(text: str) -> tuple[int | None, int | None]:
    """Return (minimum, maximum) charge limit percentages.

    The wording of `--charge-limit` output has changed between releases, and
    min and max may share a line ("Minimum 0%, Maximum 80%"). So pair each
    percentage with the nearest min/max keyword before it, and fall back to
    the last bare percentage for a single-value form ("Charge limit: 80%").
    """
    minimum = maximum = None
    bare: list[int] = []
    token = re.compile(r"(?P<word>\bmin\w*|\bmax\w*)|(?P<val>\d+)\s*%", re.IGNORECASE)
    for line in text.splitlines():
        keyword = ""
        for match in token.finditer(line):
            if match.group("word"):
                keyword = match.group("word").lower()
                continue
            val = int(match.group("val"))
            if keyword.startswith("min"):
                minimum = val
            elif keyword.startswith("max"):
                maximum = val
            else:
                bare.append(val)
            keyword = ""
    if maximum is None and bare:
        maximum = bare[-1]
    return minimum, maximum


def parse_privacy(text: str) -> tuple[str | None, str | None]:
    flat = flatten(parse_outline(text))
    camera = find(flat, "Camera Switch", "Camera")
    mic = find(flat, "Microphone Switch", "Microphone")
    return camera, mic


def parse_help_flags(text: str) -> set[str]:
    """Extract supported long flags from `--help` output.

    This is what gates the UI. A panel whose flag is missing is disabled with
    a reason rather than failing at click time.
    """
    flags: set[str] = set()
    for line in text.splitlines():
        for match in re.finditer(r"(?<![\w-])--([a-z][a-z0-9-]*)", line):
            flags.add(match.group(1))
    return flags


# --- Real-hardware helpers --------------------------------------------------
# framework_tool reports many EC refusals as an "[ERROR] ..." line and still
# exits 0 (seen on a Framework 13 AMD with --pdports and --expansion-bay), so
# the exit code alone cannot say whether a call worked.

_ERROR_LINE = re.compile(r"^\s*\[ERROR\]\s*(?P<msg>.*)$")
# A "key: value" line, which is what a read that returned data contains.
_DATA_LINE = re.compile(r"^\s*[^\[\s][^:]*:\s*\S")


def ec_error(text: str) -> str | None:
    """The first "[ERROR] ..." message in text, without the prefix, or None."""
    for line in text.splitlines():
        match = _ERROR_LINE.match(line)
        if match:
            return match.group("msg").strip()
    return None


def output_failed(text: str) -> bool:
    """True when the output is an error and nothing else.

    An error line beside real data (one controller of several timing out)
    still shows the data, so only output with no "key: value" lines fails.
    """
    if ec_error(text) is None:
        return False
    return not any(_DATA_LINE.match(line) for line in text.splitlines() if not _ERROR_LINE.match(line))


def summarise_error_output(text: str) -> tuple[str, bool] | None:
    """A short status for a card whose query returned no data.

    Returns (message, is_problem), or None when the output is ordinary data.
    "No ... detected" and empty output mean nothing is connected, which is
    not a fault; an EC that does not know the command is reported as such.
    """
    if not text.strip():
        return "None connected", False
    if not output_failed(text):
        return None
    message = ec_error(text) or ""
    lowered = message.lower()
    if "invalidcommand" in lowered.replace(" ", "") or "invalid command" in lowered:
        return "Not supported by this EC", True
    if lowered.startswith("no ") and "detected" in lowered:
        return "None connected", False
    return message, True


def tool_version(text: str) -> str:
    """The version number from `--version`.

    0.6.7 prints a "Tool Version Information" heading with "Version: x.y.z"
    under it; older builds printed "framework_tool x.y.z" on one line.
    """
    match = re.search(r"^\s*Version:\s*(\S+)", text, re.M | re.I)
    if match:
        return match.group(1)
    match = re.search(r"\b(\d+\.\d+\.\d+\S*)", text)
    if match:
        return match.group(1)
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return lines[0] if lines else ""


def privacy_engaged(value: str | None) -> bool | None:
    """True when a privacy switch has cut its device off.

    0.6.7 says "Connected"/"Disconnected" (legend: Black = Device Connected,
    Red = Device Disconnected). Older wording was "On"/"Off". None when the
    wording is not recognised, so the page can show it neutrally.
    """
    if not value:
        return None
    v = value.strip().lower()
    if v.startswith("disconnect") or v in {"off", "disabled"} or v.startswith("disabl"):
        return True
    if v.startswith("connect") or v in {"on", "enabled"} or v.startswith("enabl"):
        return False
    return None


def board_size(board: str | None) -> int | None:
    """12, 13 or 16 from a board name such as "Laptop 13 (AMD Ryzen 7040Series)"."""
    if not board:
        return None
    match = re.search(r"\bLaptop\s+(\d+)\b", board)
    return int(match.group(1)) if match else None


def throttle_summary(info: ThermalInfo) -> tuple[str, bool]:
    """(text, throttling) for the AP throttle state; the EC may say Unknown."""
    if info.throttle_soft is None and info.throttle_hard is None:
        return "Not reported", False
    flags = [name for name, on in (("soft", info.throttle_soft), ("hard", info.throttle_hard)) if on]
    return (", ".join(flags), True) if flags else ("None", False)

