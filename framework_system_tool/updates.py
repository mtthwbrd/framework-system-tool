"""Firmware and tool currency checks.

Checking whether the BIOS and framework_tool are current is a chore nobody
does often enough. The tool version can be resolved properly through GitHub's
release API. BIOS cannot: Framework publish those on knowledge base pages with
no machine-readable index, so this reports the installed version and links to
the right page rather than pretending to know what is current.

Network access is opt-in (github.py refuses otherwise) and blocks, so the
Report page runs it with Application.run_background.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass

from . import github

TOOL_REPO = "FrameworkComputer/framework-system"
RELEASES_PAGE = f"https://github.com/{TOOL_REPO}/releases"
BIOS_GUIDE = "https://knowledgebase.frame.work/bios-and-driver-releases-r1XmdaKAke"

_VERSION = re.compile(r"(\d+)\.(\d+)(?:\.(\d+))?")


def parse_version(text: str | None) -> tuple[int, ...] | None:
    if not text:
        return None
    match = _VERSION.search(text)
    if not match:
        return None
    return tuple(int(g) for g in match.groups() if g is not None)


def compare(installed: str | None, latest: str | None) -> str:
    """Human verdict on two version strings."""
    a, b = parse_version(installed), parse_version(latest)
    if a is None or b is None:
        return "unknown"
    # Pad so 0.6 and 0.6.5 compare sensibly.
    length = max(len(a), len(b))
    a = a + (0,) * (length - len(a))
    b = b + (0,) * (length - len(b))
    if a < b:
        return "outdated"
    if a > b:
        return "ahead"
    return "current"


@dataclass
class ToolRelease:
    tag: str = ""
    name: str = ""
    url: str = RELEASES_PAGE
    published: str = ""
    error: str = ""


def fetch_latest_tool_release(fetch: Callable[[str], object] = github.fetch_json) -> ToolRelease:
    try:
        payload = github.latest_release(TOOL_REPO, fetch)
    except github.GitHubError as exc:
        return ToolRelease(error=str(exc))
    return ToolRelease(
        tag=str(payload.get("tag_name") or ""),
        name=str(payload.get("name") or ""),
        url=str(payload.get("html_url") or RELEASES_PAGE),
        published=str(payload.get("published_at") or "")[:10],
    )
