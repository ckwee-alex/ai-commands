"""Download, verify, and cache Android staging APKs."""

import fcntl
import re
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from enum import Enum, auto
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit
from zipfile import BadZipFile, ZipFile

from staging_builds import is_ota_url, published_build
from staging_common import PACKAGE, LauncherError, download, run


APK_NAME = "app-beta-debug.apk"
APK_CACHE = Path.home() / "Library/Caches/MoneyLion/android-staging"
APK_CACHE_LIMIT = 3
_INCOMPLETE_APKS = ContextVar("incomplete_apks", default=None)
_APK_CHECK_ERRORS = (BadZipFile, LauncherError, OSError, subprocess.SubprocessError, UnicodeError, NotImplementedError)


class _DebugApkLink(HTMLParser):
    url = None

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            href = dict(attrs).get("href") or ""
            if is_ota_url(href) and urlsplit(href).path.endswith(f"/{APK_NAME}"):
                self.url = href


class _ApkCheck(Enum):
    USABLE = auto()
    INVALID = auto()
    INCOMPLETE = auto()


class _InvalidApk(LauncherError):
    """An APK has a defect."""


def apk_for_build(build, sdk, published=None):
    """Return the APK path and whether the APK came from the cache."""
    cached = cached_apk_for_build(build, sdk)
    if cached is not None:
        return cached, True
    return _download_apk(published or published_build(build), sdk), False


def cached_apk_for_build(build, sdk):
    candidates = _cached_apks(APK_CACHE / str(build))
    # For older cache files, check the build number inside the APK.
    if _android_build_tools(sdk):
        candidates.extend(_cached_apks(APK_CACHE))
    for _, apk in candidates:
        if _usable_cached_apk(apk, build, sdk):
            return apk
    return None


def _download_apk(build, sdk):
    now = datetime.now(timezone.utc)
    if not build.has_live_link(now):
        raise LauncherError(build.unavailable_download_help(now))

    print(f"Downloading MoneyLion staging debug build {build.number}.", flush=True)
    cache_dir = APK_CACHE / str(build.number)
    cache_dir.mkdir(exist_ok=True)
    cached = cache_dir / f"{build.artifact_id}-{APK_NAME}"
    with tempfile.TemporaryDirectory(prefix="download-", dir=cache_dir) as temporary:
        folder = Path(temporary)
        page = folder / "install.html"
        download(build.install_url, page, timeout=30)
        parser = _DebugApkLink()
        parser.feed(page.read_text(encoding="utf-8"))
        if not parser.url:
            raise LauncherError(f"The install page has no {APK_NAME} link.")

        apk = folder / APK_NAME
        download(parser.url, apk, timeout=600)
        print(f"Downloaded {apk.stat().st_size // (1024 * 1024)} MiB.", flush=True)
        verify_apk(apk, build.number, sdk)
        apk.replace(cached)
        _record_apk_check(cached, _ApkCheck.USABLE)
    return cached


@contextmanager
def locked_launch(sdk):
    APK_CACHE.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (APK_CACHE / ".lock").open("a") as lock:
        # Run one launch at a time so two runs cannot stop each other's emulators.
        fcntl.flock(lock, fcntl.LOCK_EX)
        verified_apks = {}
        token = _INCOMPLETE_APKS.set(set())
        try:
            yield verified_apks
        finally:
            try:
                _prune_apk_cache(sdk, verified_apks=verified_apks)
            except OSError as error:
                print(f"Could not clean the APK cache. {error}", file=sys.stderr)
            finally:
                _INCOMPLETE_APKS.reset(token)


def _prune_apk_cache(sdk, *, verified_apks=None):
    build_dirs = _cached_build_dirs()
    verified_apks = verified_apks or {}
    entries = _cached_build_entries(sdk, build_dirs, verified_apks=verified_apks)
    incomplete_apks = _INCOMPLETE_APKS.get() or ()
    for apk in _apks_to_remove(entries, sdk, verified_apks, incomplete_apks):
        apk.unlink(missing_ok=True)
    for folder in build_dirs:
        if not any(folder.iterdir()):
            folder.rmdir()


def _apks_to_remove(entries, sdk, verified_apks, incomplete_apks):
    apks_by_build = {}
    for build, _, apk in entries:
        if build and apk not in incomplete_apks:
            apks_by_build.setdefault(build, []).append(apk)

    remove = []
    usable_builds = 0
    for index, (build, apks) in enumerate(apks_by_build.items()):
        if usable_builds == APK_CACHE_LIMIT:
            remove.extend(apks)
            continue
        possible_builds = usable_builds + len(apks_by_build) - index
        if len(apks) == 1 and possible_builds <= APK_CACHE_LIMIT:
            continue

        kept_usable_apk = False
        for apk in apks:
            result = _check_cached_apk(apk, build, sdk, verified_apks)
            if result is _ApkCheck.INCOMPLETE:
                continue
            if result is _ApkCheck.INVALID or kept_usable_apk:
                remove.append(apk)
            else:
                kept_usable_apk = True
                usable_builds += 1
    return remove


def _check_cached_apk(apk, build, sdk, verified_apks):
    if verified_apks.get(apk) == build:
        return _ApkCheck.USABLE
    try:
        _verify_apk(apk, build, sdk)
    except _APK_CHECK_ERRORS as error:
        return _apk_check_failure(error)
    return _ApkCheck.USABLE


def cached_builds(sdk):
    return _cached_build_entries(sdk, _cached_build_dirs())


def newest_cached_apk(sdk, minimum_build):
    for build, _, apk in cached_builds(sdk):
        if build < minimum_build:
            break
        if _usable_cached_apk(apk, build, sdk):
            return build, apk
    return None


def _cached_build_entries(sdk, build_dirs, *, verified_apks=None):
    verified_apks = verified_apks or {}
    entries = [
        (int(folder.name), artifact_id, apk)
        for folder in build_dirs
        for artifact_id, apk in _cached_apks(folder)
    ]
    old_files = _cached_apks(APK_CACHE)
    tools = _android_build_tools(sdk) if old_files and sdk is not None else None
    for artifact_id, apk in old_files:
        build = verified_apks.get(apk)
        if build is None and tools is not None:
            try:
                build = _apk_build_number(apk, tools)
            except (OSError, subprocess.SubprocessError, UnicodeError):
                _record_apk_check(apk, _ApkCheck.INCOMPLETE)
        entries.append((build or 0, artifact_id, apk))
    return sorted(
        entries, key=lambda entry: (entry[0], entry[2] in verified_apks, entry[1]), reverse=True,
    )


def _cached_build_dirs():
    return [
        folder for folder in APK_CACHE.glob("*")
        if re.fullmatch(r"[0-9]+", folder.name) and not folder.is_symlink() and folder.is_dir()
    ]


def _cached_apks(folder):
    if folder.is_symlink() or not folder.is_dir():
        return []
    entries = []
    for apk in folder.glob(f"*-{APK_NAME}"):
        match = re.fullmatch(rf"([0-9]+)-{re.escape(APK_NAME)}", apk.name)
        if match and not apk.is_symlink() and apk.is_file():
            entries.append((int(match[1]), apk))
    return sorted(entries, reverse=True)


def _usable_cached_apk(apk, build, sdk):
    if apk.is_symlink() or not apk.is_file():
        return False
    try:
        verify_apk(apk, build, sdk)
    except _APK_CHECK_ERRORS:
        return False
    print(f"Using the cached APK for build {build}.", flush=True)
    return True


def verify_apk(apk, build, sdk, *, require_signature=False):
    try:
        checked_signature = _verify_apk(apk, build, sdk, require_signature=require_signature)
    except _APK_CHECK_ERRORS as error:
        _record_apk_check(apk, _apk_check_failure(error))
        raise
    _record_apk_check(apk, _ApkCheck.USABLE)
    if checked_signature:
        print("Verified the APK package, build number, and file signature.", flush=True)
    else:
        print("Android will check the APK signature during installation.", flush=True)


def _verify_apk(apk, build, sdk, *, require_signature=False):
    try:
        with ZipFile(apk) as archive:
            names = archive.namelist()
    except UnicodeDecodeError as error:
        raise _InvalidApk("The APK contains an incorrect ZIP filename.") from error
    if "AndroidManifest.xml" not in names or not any(name.startswith("lib/arm64-v8a/") for name in names):
        raise _InvalidApk("The APK must include an Android manifest and ARM64 libraries.")

    tools = _android_build_tools(sdk)
    if tools is None:
        if require_signature:
            raise LauncherError("Install Android SDK Build-Tools to verify the APK before replacing MoneyLion.")
        return False
    if _apk_build_number(apk, tools) != build:
        raise _InvalidApk(f"The APK is not the expected debuggable {PACKAGE} build {build}.")
    run([tools / "apksigner", "verify", apk], timeout=90)
    return True


def _android_build_tools(sdk):
    tools = [
        folder for folder in (sdk / "build-tools").glob("*")
        if (folder / "aapt").is_file() and (folder / "apksigner").is_file()
    ]
    return max(tools, key=lambda folder: tuple(map(int, re.findall(r"\d+", folder.name))), default=None)


def _apk_build_number(apk, tools):
    badging = run([tools / "aapt", "dump", "badging", apk]).splitlines()
    package = next((line for line in badging if line.startswith("package:")), "")
    version = re.search(r"\bversionCode='([0-9]+)'", package)
    if version and f"name='{PACKAGE}'" in package and "application-debuggable" in badging:
        return int(version[1])
    return None


def _apk_check_failure(error):
    if isinstance(error, (BadZipFile, _InvalidApk)):
        return _ApkCheck.INVALID
    if isinstance(error, subprocess.CalledProcessError):
        if Path(error.cmd[0]).name == "apksigner" and "DOES NOT VERIFY" in (error.stderr or "").splitlines():
            return _ApkCheck.INVALID
    return _ApkCheck.INCOMPLETE


def _record_apk_check(apk, result):
    incomplete_apks = _INCOMPLETE_APKS.get()
    if incomplete_apks is None:
        return
    if result is _ApkCheck.INCOMPLETE:
        incomplete_apks.add(apk)
    elif result is _ApkCheck.USABLE:
        incomplete_apks.discard(apk)
