"""Updating Framework System Tool itself from its GitHub releases.

Separate from updates.py, which checks framework_tool's releases.

What is offered: the latest release, if its tag is vX.Y.Z (or VX.Y.Z) and
newer than this build. Drafts, prereleases and anything else are ignored.

What can install itself: only the installed Windows build. The release must
carry the Setup exe and a SHA256SUMS file that lists it, both served from this
repository's release downloads, and the download must match that hash and the
size GitHub reports, or it is deleted. Nothing is downloaded until the user
clicks.

The app runs elevated, so the installer is staged where only administrators
can write (an updates folder in the install directory under Program Files)
and hashed again just before it is launched. Staged in %APPDATA%, any
unelevated program running as the user could swap it after the check and have
it run as administrator. For the same reason clear_downloads() never follows a
link or junction. The installer runs silently once the app has
closed through its normal exit path (see Application.install_update), so the
fan curve's restore and the settings save happen first. installer.iss starts
the app again after a silent install.

Linux installs with pipx from a checkout (packaging/linux/install.sh), so
there is no single file to swap: it is told what is new and how to update.

Everything here that touches the network blocks, so callers run it off the Tk
thread with Application.run_background.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import stat
import subprocess
import sys
import time
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from . import __version__
from .config import app_data_dir

log = logging.getLogger(__name__)

REPO = "mtthwbrd/framework-system-tool"
LATEST_URL = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES_PAGE = f"https://github.com/{REPO}/releases"
# Assets are only fetched from this repository's own release downloads, over https.
ASSET_PREFIX = f"https://github.com/{REPO}/releases/download/"
SUMS = "SHA256SUMS"
USER_AGENT = "framework-system-tool"
TIMEOUT = 10.0
CHECK_EVERY = 24 * 3600
LINUX_HOW = "To update, run git pull in your checkout, then packaging/linux/install.sh."

_TAG = re.compile(r"^[vV]?(\d+)\.(\d+)\.(\d+)$")


class UpdateError(Exception):
    """A failure worth showing to the user as it stands."""


@dataclass
class Found:
    version: tuple[int, int, int]
    tag: str
    page_url: str
    notes: str = ""
    asset_name: str = ""
    asset_url: str = ""
    size: int = 0
    sums_url: str = ""
    # Filled in by fetch_installer() from SHA256SUMS, checked again by install().
    sha256: str = ""

    @property
    def label(self) -> str:
        return ".".join(str(n) for n in self.version)

    @property
    def installable(self) -> bool:
        """The release carries everything a verified install needs."""
        return bool(self.asset_url and self.sums_url)


def parse_version(text: str | None) -> tuple[int, int, int] | None:
    """'v2.3.0', 'V2.3.0' or '2.3.0' to (2, 3, 0). None for dev builds and anything else."""
    match = _TAG.match(str(text or "").strip())
    return tuple(int(g) for g in match.groups()) if match else None  # type: ignore[return-value]


def is_newer(candidate: tuple[int, int, int] | None, current: str = __version__) -> bool:
    now = parse_version(current)
    return now is not None and candidate is not None and candidate > now


def asset_name(version: tuple[int, int, int], system: str = sys.platform) -> str | None:
    """The file this computer would install, as CI names it. None where nothing installs."""
    if system == "win32":
        return f"FrameworkSystemTool-Setup-{'.'.join(map(str, version))}.exe"
    return None


def parse_sums(text: str) -> dict[str, str]:
    """sha256sum output ('<hex>  <name>' or '<hex> *<name>') to {name: hex}."""
    out: dict[str, str] = {}
    for line in text.splitlines():
        parts = line.strip().split(None, 1)
        if len(parts) == 2 and re.fullmatch(r"[0-9a-fA-F]{64}", parts[0]):
            out[parts[1].lstrip("*").strip()] = parts[0].lower()
    return out


def pick(release: object, system: str = sys.platform) -> Found | None:
    """From the GitHub API's release JSON, what is on offer for this computer."""
    if not isinstance(release, dict) or release.get("draft") or release.get("prerelease"):
        return None
    tag = str(release.get("tag_name") or "")
    version = parse_version(tag)
    if version is None:
        return None
    found = Found(
        version=version,
        tag=tag,
        page_url=str(release.get("html_url") or f"{RELEASES_PAGE}/tag/{tag}"),
        notes=str(release.get("body") or ""),
    )
    assets = {
        a.get("name"): a for a in release.get("assets") or [] if isinstance(a, dict)
    }
    name = asset_name(version, system)
    if name and name in assets and SUMS in assets:
        asset_url = str(assets[name].get("browser_download_url") or "")
        sums_url = str(assets[SUMS].get("browser_download_url") or "")
        if asset_url.startswith(ASSET_PREFIX) and sums_url.startswith(ASSET_PREFIX):
            found.asset_name = name
            found.asset_url = asset_url
            found.size = int(assets[name].get("size") or 0)
            found.sums_url = sums_url
    return found


def due(last: float, now: float | None = None) -> bool:
    """Whether the once-a-day check should run. A clock that went backwards counts as due."""
    now = time.time() if now is None else now
    return not (0 < now - last < CHECK_EVERY)


def why_not_install(
    frozen: bool | None = None, system: str = sys.platform, version: str = __version__
) -> str | None:
    """None if this copy can install an update itself, else what to tell the user."""
    frozen = getattr(sys, "frozen", False) if frozen is None else frozen
    if system.startswith("linux"):
        return LINUX_HOW
    if parse_version(version) is None:
        return "This is a development build, so it does not update itself."
    if not frozen:
        return "Running from source: git pull gets the latest."
    if system != "win32":
        return "Updating is not supported on this system. Use the releases page."
    return None


# --- network ---------------------------------------------------------------------


def _open(url: str, accept: str = "application/octet-stream"):
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": accept})
    return urllib.request.urlopen(request, timeout=TIMEOUT)  # noqa: S310 - fixed https or test file URLs


def fetch_json(url: str) -> object:
    with _open(url, "application/vnd.github+json") as response:
        return json.loads(response.read().decode("utf-8"))


def check(
    fetch: Callable[[str], object] = fetch_json,
    current: str = __version__,
    system: str = sys.platform,
) -> Found | None:
    """The newer release on offer, or None if up to date. Raises UpdateError."""
    try:
        release = fetch(LATEST_URL)
    except Exception as exc:  # noqa: BLE001 - any failure is "could not check"
        log.info("Update check failed: %s", exc)
        code = getattr(exc, "code", None)
        if code == 404:
            raise UpdateError("No published release was found on GitHub.") from exc
        if code == 403:
            raise UpdateError("GitHub rate limit reached. Try again later.") from exc
        raise UpdateError("Could not reach GitHub.") from exc
    found = pick(release, system)
    return found if found and is_newer(found.version, current) else None


def download(url: str, dest: Path, sha256: str, size: int = 0) -> Path:
    """Stream url to dest, hashing as it goes. On any mismatch nothing is left behind."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    if _is_link(dest.parent):
        raise UpdateError("The download folder is a link, so nothing was downloaded.")
    part = dest.with_name(dest.name + ".part")
    digest = hashlib.sha256()
    written = 0
    try:
        with _open(url) as response, part.open("wb") as fh:
            while chunk := response.read(1 << 16):
                digest.update(chunk)
                fh.write(chunk)
                written += len(chunk)
    except Exception as exc:
        part.unlink(missing_ok=True)
        raise UpdateError("The download failed.") from exc
    if digest.hexdigest() != sha256.lower() or (size and written != size):
        part.unlink(missing_ok=True)
        log.warning("Update download rejected: %s bytes, sha256 %s", written, digest.hexdigest())
        raise UpdateError("The download did not match its checksum, so it was deleted.")
    part.replace(dest)
    return dest


def fetch_installer(found: Found, folder: Path | None = None) -> Path:
    """Download and verify the installer for found. Returns its path. Raises UpdateError."""
    if not found.installable:
        raise UpdateError("This release cannot be installed automatically.")
    try:
        with _open(found.sums_url) as response:
            sums = parse_sums(response.read().decode("utf-8", "replace"))
    except Exception as exc:  # noqa: BLE001
        raise UpdateError("Could not fetch the release checksums.") from exc
    want = sums.get(found.asset_name)
    if not want:
        raise UpdateError("The release checksums do not list the installer, so it was not downloaded.")
    path = download(found.asset_url, (folder or updates_dir()) / found.asset_name, want, found.size)
    found.sha256 = want
    return path


def updates_dir(
    frozen: bool | None = None, system: str = sys.platform, executable: Path | None = None
) -> Path:
    """Where downloads are staged. Admin-only for the installed Windows build; see the module docstring."""
    frozen = getattr(sys, "frozen", False) if frozen is None else frozen
    if frozen and system == "win32":
        return Path(executable or sys.executable).parent / "updates"
    return app_data_dir() / "updates"


def _is_link(path: Path) -> bool:
    """A symlink or, on Windows, any reparse point such as a junction."""
    try:
        st = os.lstat(path)
    except OSError:
        return False
    reparse = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0) & reparse)


def clear_downloads(folder: Path | None = None) -> None:
    """Remove installers left from an update that has been installed or abandoned.

    Never follows a link: the elevated app would otherwise delete files
    wherever an unelevated program pointed the folder.
    """
    folder = folder or updates_dir()
    if _is_link(folder) or not folder.is_dir():
        return
    for item in folder.iterdir():
        if _is_link(item) or not item.is_file():
            continue
        try:
            item.unlink()
        except OSError:
            pass


# --- installing ---------------------------------------------------------------------


def _detached(args: list[str]) -> None:
    """Start a process that outlives this one."""
    flags = 0
    if sys.platform == "win32":
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    subprocess.Popen(args, creationflags=flags, close_fds=True)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(1 << 16):
            digest.update(chunk)
    return digest.hexdigest()


def install(path: Path, sha256: str, launch: Callable[[list[str]], None] = _detached) -> None:
    """Run the downloaded installer silently. Call only once the app has closed.

    Hashed again first: the file was verified before the user confirmed and
    the app closed. The app runs elevated (uac_admin), so the installer
    inherits that and does not prompt. /RELAUNCH=1 tells installer.iss to start
    the app again; other silent installs do not. Inno keeps the user's earlier
    task choices on upgrade.
    """
    try:
        ok = _sha256(path) == sha256.lower()
    except OSError:
        ok = False
    if not ok:
        path.unlink(missing_ok=True)
        raise UpdateError("The installer changed after it was checked, so it was deleted.")
    launch([str(path), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/RELAUNCH=1"])
