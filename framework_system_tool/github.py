"""The one GitHub client: release lookups for this application and for framework_tool.

Network use is opt-in. Nothing here touches the network unless allowed()
returns true; Application points it at the allow_network setting, and until
then it refuses. Every call blocks, so callers run it off the Tk thread with
Application.run_background.
"""

from __future__ import annotations

import json
import logging
import urllib.request
from collections.abc import Callable

log = logging.getLogger(__name__)

USER_AGENT = "framework-system-tool"
TIMEOUT = 10.0

# Replaced by Application with a look at the allow_network setting.
allowed: Callable[[], bool] = lambda: False  # noqa: E731


class GitHubError(Exception):
    """A failure worded for the user."""


def open_url(url: str, accept: str = "application/octet-stream"):
    if not allowed():
        raise GitHubError("Network use is off. Allow it in Settings.")
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": accept})
    return urllib.request.urlopen(request, timeout=TIMEOUT)  # noqa: S310 - fixed https or test file URLs


def fetch_json(url: str) -> object:
    with open_url(url, "application/vnd.github+json") as response:
        return json.loads(response.read().decode("utf-8"))


def latest_release(repo: str, fetch: Callable[[str], object] = fetch_json) -> dict:
    """The latest published release of owner/name. Raises GitHubError."""
    try:
        release = fetch(f"https://api.github.com/repos/{repo}/releases/latest")
    except GitHubError:
        raise
    except Exception as exc:  # noqa: BLE001 - any failure is "could not check"
        log.info("GitHub request for %s failed: %s", repo, exc)
        code = getattr(exc, "code", None)
        if code == 404:
            raise GitHubError("No published release was found on GitHub.") from exc
        if code == 403:
            # An unauthenticated client gets 60 requests an hour from one address.
            raise GitHubError("GitHub rate limit reached. Try again later.") from exc
        raise GitHubError("Could not reach GitHub.") from exc
    if not isinstance(release, dict):
        raise GitHubError("GitHub sent an unexpected response.")
    return release
