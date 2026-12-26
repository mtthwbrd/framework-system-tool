"""Diagnostics bundle.

Collecting this by hand for a forum post or a support ticket means running a
dozen commands and pasting the output. One button is better.

Everything here is read-only. Serial numbers are redacted by default, because
the most likely destination for this file is a public forum thread.
"""

from __future__ import annotations

import platform
import re
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path

from . import __version__, sysinfo

# (flag arguments, section heading). Read-only queries only: nothing here
# writes to the EC, so a diagnostics run is always safe to press.
QUERIES: list[tuple[list[str], str]] = [
    (["--version"], "Tool version"),
    (["--versions"], "Firmware versions"),
    (["--features"], "Firmware feature support"),
    (["--esrt"], "UEFI ESRT"),
    (["--power", "-vv"], "Battery and charger"),
    (["--charge-limit"], "Charge limit"),
    (["--thermal"], "Temperatures and fans"),
    (["--thermalget"], "Thermal thresholds"),
    (["--sensors"], "Ambient sensors"),
    (["--pdports"], "USB-C ports"),
    (["--pd-info"], "PD controllers"),
    (["--dp-hdmi-info"], "DisplayPort and HDMI cards"),
    (["--audio-card-info"], "Audio card"),
    (["--inputdeck"], "Input deck"),
    (["--expansion-bay"], "Expansion bay"),
    (["--privacy"], "Privacy switches"),
    (["--intrusion"], "Intrusion switches"),
    (["--stylus-battery"], "Stylus"),
]

# Serial-like values. Deliberately broad: a false positive costs a redacted
# field, a false negative publishes a serial number.
_SERIAL_KEYS = re.compile(
    r"^(\s*)((?:[A-Za-z0-9 /]*)(?:serial|serial number|sn|uuid|service tag)\s*:\s*)(.+)$",
    re.IGNORECASE,
)


def redact(text: str) -> str:
    """Replace serial-like values, keeping the key and a length hint."""
    out = []
    for line in text.splitlines():
        match = _SERIAL_KEYS.match(line)
        if match:
            indent, key, value = match.groups()
            stripped = value.strip()
            if stripped and stripped.lower() not in ("n/a", "none", "unknown", "-"):
                out.append(f"{indent}{key}[redacted, {len(stripped)} characters]")
                continue
        out.append(line)
    return "\n".join(out)


@dataclass
class Section:
    heading: str
    command: str
    body: str
    ok: bool


def host_sections() -> list[Section]:
    sections = []

    lines = [f"{key}: {value}" for key, value in sysinfo.system_summary().items()]
    sections.append(Section("Operating system", "", "\n".join(lines), True))

    identity = sysinfo.firmware_identity()
    sections.append(
        Section(
            "Board identity (SMBIOS)",
            "",
            "\n".join(f"{k}: {v}" for k, v in identity.items()) or "No SMBIOS data available",
            bool(identity),
        )
    )

    gpus = sysinfo.gpu_info()
    gpu_lines = []
    for gpu in gpus:
        gpu_lines.append(gpu.name)
        if gpu.driver:
            gpu_lines.append(f"  Driver: {gpu.driver}")
        for key, value in gpu.extra.items():
            gpu_lines.append(f"  {key}: {value}")
    sections.append(
        Section("Graphics", "", "\n".join(gpu_lines) or "No adapters reported", bool(gpus))
    )

    disks = sysinfo.disk_rows()
    disk_lines = [
        f"{device}  {mount}  {fstype}  {total} total, {free} free ({usage} used)"
        for device, mount, fstype, total, _used, free, usage in disks
    ]
    sections.append(Section("Storage", "", "\n".join(disk_lines) or "None", bool(disks)))

    return sections


def build_markdown(
    sections: list[Section],
    tool_path: str,
    ec_access: bool,
    redact_serials: bool = True,
) -> str:
    stamp = time.strftime("%Y-%m-%d %H:%M:%S %Z")
    parts = [
        "# Framework diagnostics",
        "",
        f"Collected {stamp} by Framework System Tool {__version__}.",
        f"Host platform: {platform.platform()}",
        f"framework_tool: {tool_path or 'not found'}",
        f"EC access: {'yes' if ec_access else 'no'}",
    ]
    if redact_serials:
        parts.append("")
        parts.append("Serial numbers have been redacted.")
    if not ec_access:
        parts.append("")
        parts.append(
            "> Collected without EC access, so embedded controller sections are "
            "likely to be empty or to show errors."
        )
    parts.append("")

    for section in sections:
        parts.append(f"## {section.heading}")
        parts.append("")
        if section.command:
            parts.append(f"`{section.command}`")
            parts.append("")
        body = redact(section.body) if redact_serials else section.body
        body = body.strip() or "No output."
        parts.append("```")
        parts.append(body)
        parts.append("```")
        parts.append("")

    return "\n".join(parts)


def write_bundle(
    destination: Path,
    markdown: str,
    extra_files: list[Path] | None = None,
) -> Path:
    """Write a zip containing the report and any supporting files."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("diagnostics.md", markdown)
        for path in extra_files or []:
            try:
                if path.is_file():
                    archive.write(path, arcname=f"logs/{path.name}")
            except OSError:
                continue
    return destination
