"""Firmware and tool currency checks.

Checking whether the BIOS and framework_tool are current is a chore nobody
does often enough. The tool version can be resolved properly through GitHub's
release API. BIOS cannot: Framework publish those on knowledge base pages with
no machine-readable index, so this reports the installed version and links to
the right page rather than pretending to know what is current.

Network access is opt-in and never blocks the UI.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass

log = logging.getLogger(__name__)

RELEASES_API = "https://api.github.com/repos/FrameworkComputer/framework-system/releases/latest"
RELEASES_PAGE = "https://github.com/FrameworkComputer/framework-system/releases"
BIOS_GUIDE = "https://knowledgebase.frame.work/bios-and-driver-releases-r1XmdaKAke"

USER_AGENT = "framework-system-tool (https://mtthwbrd.com)"
TIMEOUT = 8.0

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


def fetch_latest_tool_release() -> ToolRelease:
    request = urllib.request.Request(
        RELEASES_API,
        headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        # An unauthenticated client gets 60 requests an hour from one address.
        if exc.code == 403:
            return ToolRelease(error="GitHub rate limit reached. Try again later.")
        return ToolRelease(error=f"GitHub returned {exc.code}.")
    except (urllib.error.URLError, TimeoutError) as exc:
        return ToolRelease(error=f"Could not reach GitHub: {exc.reason if hasattr(exc, 'reason') else exc}")
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        return ToolRelease(error=f"Unexpected response: {exc}")

    return ToolRelease(
        tag=str(payload.get("tag_name") or ""),
        name=str(payload.get("name") or ""),
        url=str(payload.get("html_url") or RELEASES_PAGE),
        published=str(payload.get("published_at") or "")[:10],
    )


def check_async(callback: Callable[[ToolRelease], None]) -> None:
    """Run the check off the UI thread. The callback receives the result.

    The caller is responsible for marshalling back onto the Tk thread.
    """

    def worker() -> None:
        try:
            callback(fetch_latest_tool_release())
        except Exception as exc:  # noqa: BLE001 - a failed check must not crash anything
            log.debug("Update check failed: %s", exc)
            callback(ToolRelease(error=str(exc)))

    threading.Thread(target=worker, name="update-check", daemon=True).start()
