"""The application's own updater (selfupdate.py). No display or network needed.

Downloads are tested against file:// URLs, which urllib serves like any other.
"""
import hashlib
import os
import sys
import tempfile
from pathlib import Path

CFG = tempfile.mkdtemp(prefix="fwcfg-")
# Windows reads APPDATA, everything else XDG_CONFIG_HOME. Set both, or the
# test writes to the real user config.
os.environ["XDG_CONFIG_HOME"] = os.environ["APPDATA"] = CFG
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from framework_system_tool import github, updates  # noqa: E402
from framework_system_tool import selfupdate as su  # noqa: E402

# Application normally points this at the allow_network setting. The
# downloads below read file:// URLs, so let them through.
github.allowed = lambda: True

ROOT = Path(__file__).resolve().parent.parent
EXE = "FrameworkSystemTool-Setup-2.3.0.exe"


def _release(tag="v2.3.0", assets=(EXE, "SHA256SUMS"), **extra):
    data = {
        "tag_name": tag,
        "html_url": f"https://github.com/{su.REPO}/releases/tag/{tag}",
        "body": "Notes",
        "draft": False,
        "prerelease": False,
        "assets": [
            {"name": n, "browser_download_url": f"https://github.com/{su.REPO}/releases/download/{tag}/{n}",
             "size": 1234}
            for n in assets
        ],
    }
    data.update(extra)
    return data


# --- versions -----------------------------------------------------------------


def test_parse_version():
    assert su.parse_version("v2.3.0") == (2, 3, 0)
    assert su.parse_version("V2.3.0") == (2, 3, 0)
    assert su.parse_version(" 2.10.1 ") == (2, 10, 1)
    for junk in ("", None, "2.3", "2.3.0-dev", "dev-1a2b3c", "v2.3.0rc1", "latest"):
        assert su.parse_version(junk) is None, junk


def test_is_newer():
    assert su.is_newer((2, 3, 0), "2.2.0")
    assert su.is_newer((2, 10, 0), "2.9.9")
    assert not su.is_newer((2, 2, 0), "2.2.0")
    assert not su.is_newer((2, 1, 9), "2.2.0")
    assert not su.is_newer((2, 3, 0), "0.0.0-dev")  # a dev build never updates


# --- what a release offers ----------------------------------------------------


def test_asset_name():
    assert su.asset_name((2, 3, 0), "win32") == EXE
    assert su.asset_name((2, 3, 0), "linux") is None


def test_parse_sums():
    text = (
        "a" * 64 + "  " + EXE + "\n"
        + "B" * 64 + " *FrameworkSystemTool-2.3.0-linux-x86_64.tar.gz\n"
        + "not a line\n"
    )
    sums = su.parse_sums(text)
    assert sums[EXE] == "a" * 64
    assert sums["FrameworkSystemTool-2.3.0-linux-x86_64.tar.gz"] == "b" * 64
    assert len(sums) == 2


def test_pick_windows_release_is_installable():
    found = su.pick(_release(), "win32")
    assert found and found.version == (2, 3, 0) and found.tag == "v2.3.0"
    assert found.asset_name == EXE and found.asset_url.endswith(EXE) and found.size == 1234
    assert found.sums_url.endswith("SHA256SUMS")
    assert found.installable


def test_pick_capital_v_tag():
    found = su.pick(_release(tag="V2.3.0"), "win32")
    assert found and found.version == (2, 3, 0) and found.installable


def test_pick_without_checksums_is_offered_but_not_installable():
    found = su.pick(_release(assets=(EXE,)), "win32")
    assert found and not found.installable


def test_pick_linux_is_offered_but_not_installable():
    found = su.pick(_release(), "linux")
    assert found and not found.installable and found.page_url.endswith("v2.3.0")


def test_assets_from_elsewhere_are_not_installable():
    rel = _release()
    for asset in rel["assets"]:
        asset["browser_download_url"] = "http://evil.example/" + asset["name"]
    found = su.pick(rel, "win32")
    assert found and not found.installable
    rel = _release()
    rel["assets"][0]["browser_download_url"] = "https://github.com/someone-else/repo/releases/download/v2.3.0/" + EXE
    assert not su.pick(rel, "win32").installable


def test_releases_never_offered():
    for rel in (
        _release(draft=True),
        _release(prerelease=True),
        _release(tag="nightly"),
        {"message": "Not Found"},
        None,
        [],
    ):
        assert su.pick(rel, "win32") is None, rel


# --- checking -------------------------------------------------------------------


def test_check_finds_newer():
    found = su.check(fetch=lambda url: _release(), current="2.2.0", system="win32")
    assert found and found.version == (2, 3, 0)


def test_check_up_to_date():
    assert su.check(fetch=lambda url: _release(tag="v2.2.0"), current="2.2.0", system="win32") is None


def test_check_asks_the_right_repo():
    seen = []
    su.check(fetch=lambda url: seen.append(url) or _release(), current="2.2.0", system="win32")
    assert seen == [f"https://api.github.com/repos/{su.REPO}/releases/latest"], seen


def test_daily_check_due():
    day = 24 * 3600
    assert su.due(last=0, now=1_000_000)
    assert not su.due(last=1_000_000, now=1_000_000 + day - 1)
    assert su.due(last=1_000_000, now=1_000_000 + day)
    assert su.due(last=1_000_000 + day, now=1_000_000)  # clock went backwards


# --- downloading ----------------------------------------------------------------


def _served(payload: bytes):
    folder = Path(tempfile.mkdtemp())
    src = folder / "src.bin"
    src.write_bytes(payload)
    return src.as_uri(), hashlib.sha256(payload).hexdigest()


def test_download_verifies_and_keeps_good_file():
    url, digest = _served(b"installer bytes" * 1000)
    dest = Path(tempfile.mkdtemp()) / EXE
    su.download(url, dest, digest, size=15000)
    assert dest.read_bytes() == b"installer bytes" * 1000


def test_download_with_wrong_hash_is_deleted():
    url, _digest = _served(b"tampered")
    dest = Path(tempfile.mkdtemp()) / EXE
    try:
        su.download(url, dest, "0" * 64, size=0)
    except su.UpdateError:
        assert not dest.exists()
        assert not dest.with_name(dest.name + ".part").exists()
        return
    raise AssertionError("a bad hash was accepted")


def test_download_with_wrong_size_is_deleted():
    url, digest = _served(b"short")
    dest = Path(tempfile.mkdtemp()) / EXE
    try:
        su.download(url, dest, digest, size=999)
    except su.UpdateError:
        assert not dest.exists()
        return
    raise AssertionError("a wrong size was accepted")


def test_fetch_installer_uses_sums_file():
    payload = b"setup" * 500
    folder = Path(tempfile.mkdtemp())
    (folder / EXE).write_bytes(payload)
    (folder / "SHA256SUMS").write_text(f"{hashlib.sha256(payload).hexdigest()}  {EXE}\n")
    found = su.pick(_release(), "win32")
    found.asset_url = (folder / EXE).as_uri()
    found.sums_url = (folder / "SHA256SUMS").as_uri()
    found.size = len(payload)
    dest_dir = Path(tempfile.mkdtemp())
    path = su.fetch_installer(found, dest_dir)
    assert path == dest_dir / EXE and path.read_bytes() == payload


def test_fetch_installer_refuses_file_missing_from_sums():
    folder = Path(tempfile.mkdtemp())
    (folder / EXE).write_bytes(b"x")
    (folder / "SHA256SUMS").write_text("a" * 64 + "  something-else.exe\n")
    found = su.pick(_release(), "win32")
    found.asset_url = (folder / EXE).as_uri()
    found.sums_url = (folder / "SHA256SUMS").as_uri()
    dest_dir = Path(tempfile.mkdtemp())
    try:
        su.fetch_installer(found, dest_dir)
    except su.UpdateError:
        assert not (dest_dir / EXE).exists()
        return
    raise AssertionError("an unlisted file was accepted")


def _link_dir(link: Path, target: Path) -> None:
    if sys.platform == "win32":
        import _winapi
        _winapi.CreateJunction(str(target), str(link))  # no admin needed, unlike a symlink
    else:
        link.symlink_to(target, target_is_directory=True)


def test_clear_downloads_does_not_follow_a_linked_folder():
    root = Path(tempfile.mkdtemp())
    victim = root / "victim"
    victim.mkdir()
    (victim / "important.dat").write_bytes(b"keep")
    _link_dir(root / "updates", victim)
    su.clear_downloads(root / "updates")
    assert (victim / "important.dat").exists()


def test_clear_downloads_skips_linked_entries():
    root = Path(tempfile.mkdtemp())
    victim = root / "victim"
    victim.mkdir()
    (victim / "important.dat").write_bytes(b"keep")
    d = root / "updates"
    d.mkdir()
    _link_dir(d / "inner", victim)
    su.clear_downloads(d)
    assert (victim / "important.dat").exists()


def test_installed_windows_build_downloads_into_the_install_folder():
    exe = Path("C:/Program Files/Framework System Tool/FrameworkSystemTool.exe")
    assert su.updates_dir(frozen=True, system="win32", executable=exe) == exe.parent / "updates"
    # From source nothing installs, so the user's data folder is fine.
    from framework_system_tool.config import app_data_dir
    assert su.updates_dir(frozen=False, system="win32", executable=exe) == app_data_dir() / "updates"


def test_clear_downloads():
    d = Path(tempfile.mkdtemp()) / "updates"
    d.mkdir()
    (d / EXE).write_bytes(b"old")
    (d / "x.part").write_bytes(b"old")
    su.clear_downloads(d)
    assert list(d.iterdir()) == []
    su.clear_downloads(d / "missing")  # no error


# --- where it can install ---------------------------------------------------------


def test_from_source_cannot_install():
    reason = su.why_not_install(frozen=False, system="win32", version="2.2.0")
    assert reason and "source" in reason


def test_frozen_windows_can_install():
    assert su.why_not_install(frozen=True, system="win32", version="2.2.0") is None


def test_linux_cannot_install_but_says_how():
    reason = su.why_not_install(frozen=False, system="linux", version="2.2.0")
    assert reason and "install.sh" in reason
    reason = su.why_not_install(frozen=True, system="linux", version="2.2.0")
    assert reason and "install.sh" in reason


def test_dev_build_cannot_install():
    assert su.why_not_install(frozen=True, system="win32", version="0.0.0-dev")


def _file(payload: bytes) -> tuple[Path, str]:
    path = Path(tempfile.mkdtemp()) / EXE
    path.write_bytes(payload)
    return path, hashlib.sha256(payload).hexdigest()


def test_install_runs_installer_silently_and_detached():
    path, digest = _file(b"genuine")
    launched = []
    su.install(path, digest, launch=launched.append)
    (args,) = launched
    assert args[0] == str(path)
    for flag in ("/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/RELAUNCH=1"):
        assert flag in args, args


def test_install_rehashes_before_launch():
    path, digest = _file(b"genuine")
    path.write_bytes(b"swapped after the check")
    launched = []
    try:
        su.install(path, digest, launch=launched.append)
    except su.UpdateError:
        assert launched == [] and not path.exists()
        return
    raise AssertionError("a swapped installer was launched")


# --- packaging pieces the updater relies on -------------------------------------


def test_installer_restarts_app_only_for_the_updater():
    iss = (ROOT / "packaging" / "installer.iss").read_text(encoding="utf-8")
    assert "Check: ShouldRelaunch" in iss
    assert "{param:RELAUNCH|0}" in iss  # only the updater's own silent install restarts the app
    assert '{app}\\updates' in iss  # uninstall removes leftover downloads


def test_release_publishes_checksums():
    wf = (ROOT / ".github" / "workflows" / "build.yml").read_text(encoding="utf-8")
    assert "SHA256SUMS" in wf


# --- github client --------------------------------------------------------------


class _HTTPFail(Exception):
    def __init__(self, code):
        super().__init__(f"HTTP {code}")
        self.code = code


def _raises(fn):
    try:
        fn()
    except github.GitHubError as exc:
        return str(exc)
    raise AssertionError("expected GitHubError")


def test_network_refused_until_allowed():
    src = Path(tempfile.mkdtemp()) / "x.bin"
    src.write_bytes(b"data")
    dest = Path(tempfile.mkdtemp()) / "out" / "x.bin"
    github.allowed = lambda: False
    try:
        assert "Network use is off" in _raises(lambda: github.open_url(src.as_uri()))
        try:
            su.download(src.as_uri(), dest, hashlib.sha256(b"data").hexdigest())
            raise AssertionError("download ran with the network off")
        except su.UpdateError:
            pass
        assert not dest.exists()
        assert updates.fetch_latest_tool_release().error.startswith("Network use is off")
        try:
            su.check(current="2.2.0", system="win32")
            raise AssertionError("check ran with the network off")
        except su.UpdateError as exc:
            assert "Network use is off" in str(exc)
    finally:
        github.allowed = lambda: True


def test_latest_release_maps_http_errors():
    def failing(code):
        def fetch(url):
            raise _HTTPFail(code)
        return fetch

    assert "rate limit" in _raises(lambda: github.latest_release("a/b", failing(403)))
    assert "No published release" in _raises(lambda: github.latest_release("a/b", failing(404)))
    assert "Could not reach" in _raises(lambda: github.latest_release("a/b", failing(500)))


def test_latest_release_rejects_non_object():
    assert "unexpected" in _raises(lambda: github.latest_release("a/b", lambda url: ["not", "a", "release"]))


def test_tool_release_asks_framework_repo():
    seen = []
    release = updates.fetch_latest_tool_release(
        lambda url: seen.append(url) or {"tag_name": "v0.6.5", "html_url": "https://x", "published_at": "2026-11-02T10:00:00Z"}
    )
    assert seen == ["https://api.github.com/repos/FrameworkComputer/framework-system/releases/latest"], seen
    assert (release.tag, release.url, release.published, release.error) == ("v0.6.5", "https://x", "2026-11-02", "")


def test_tool_release_reports_errors():
    def fetch(url):
        raise _HTTPFail(403)

    assert "rate limit" in updates.fetch_latest_tool_release(fetch).error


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
            except Exception as exc:  # noqa: BLE001
                failures += 1
                print(f"  ERROR {name}: {exc!r}")
    print("\nALL UPDATE TESTS PASSED" if not failures else f"\n{failures} FAILED")
    raise SystemExit(1 if failures else 0)
