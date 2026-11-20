#!/usr/bin/env python3.15
"""Open the latest or a selected MoneyLion staging debug build in Orca."""

import argparse
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import fcntl
import hashlib
from html.parser import HTMLParser
from io import BytesIO
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlsplit
from zipfile import BadZipFile, ZipFile


REPO = "MoneyLion/mobile-app"
BRANCH = "master"
ARTIFACT = "ota-links-android-test"
REFRESH_WORKFLOW = "regenerate-ota-link.yml"
APK_NAME = "app-beta-debug.apk"
APK_CACHE = Path.home() / "Library/Caches/MoneyLion/android-staging"
APK_CACHE_LIMIT = 3
PACKAGE = "com.moneylion.beta"
STAGING_ROUTE = "https://staging-mobile.moneylion.io"
STAGING_AVD = "MoneyLion_Staging"
DEFAULT_AVD = "Medium_Phone_API_37.0"
DEFAULT_WORKSPACE = Path.home() / "Documents/Projects/mobile-app"
DEFAULT_SDK = Path.home() / "Library/Android/sdk"
ORCA_BUNDLE_CLI = Path("/Applications/Orca.app/Contents/Resources/bin/orca")
OTA_HOST = "mobile-app-cicd-ota.moneylion.com"
CORPORATE_CA_BUNDLE = Path("/usr/local/gen-certs/gen-ca-bundle.crt")

# Orca 1.4.264 uses this server to show the Android screen.
SCRCPY_URL = "https://github.com/Genymobile/scrcpy/releases/download/v2.4/scrcpy-server-v2.4"
SCRCPY_SHA256 = "93c272b7438605c055e127f7444064ed78fa9ca49f81156777fd201e79ce7ba3"
SCRCPY_CACHE = Path.home() / "Library/Application Support/orca/scrcpy/scrcpy-server-v2.4.jar"


class LauncherError(Exception):
    """Report an error that the user can act on."""


class InstallConflict(LauncherError):
    """Report when Android cannot update the installed app."""


@dataclass(frozen=True)
class PublishedBuild:
    number: int
    artifact_id: int
    run_id: int
    original_run_id: int
    install_url: str = field(repr=False)
    expires_at: datetime | None

    def has_live_link(self, now):
        return self.expires_at is not None and self.expires_at > now and is_ota_url(self.install_url)


def run(command, *, cwd=None, timeout=60):
    return subprocess.run(
        command, cwd=cwd, timeout=timeout, check=True, capture_output=True, text=True
    ).stdout


def download(url, path, *, timeout):
    command = [
        "curl", "--fail", "--silent", "--location", "--proto", "=https",
        "--proto-redir", "=https", "--connect-timeout", "15", "--max-time",
        str(timeout), "--retry", "2", "--retry-max-time", "60", "--output",
        path, "--write-out", "%{http_code}",
    ]
    result = subprocess.run([*command, url], capture_output=True, text=True)
    if result.returncode == 60 and CORPORATE_CA_BUNDLE.is_file():
        result = subprocess.run(
            [*command, "--cacert", CORPORATE_CA_BUNDLE, url], capture_output=True, text=True
        )
    if result.returncode:
        # Keep signed URLs out of error messages.
        status = result.stdout.strip()
        if status.isdigit() and status != "000":
            detail = f"HTTP {status}"
        else:
            detail = f"curl exit {result.returncode}"
        raise LauncherError(f"Download of {path.name} failed ({detail}).")


def find_sdk():
    candidates = [os.getenv("ANDROID_HOME"), os.getenv("ANDROID_SDK_ROOT"), DEFAULT_SDK]
    for location in filter(None, candidates):
        sdk = Path(location).expanduser()
        if (sdk / "platform-tools/adb").is_file() and (sdk / "emulator/emulator").is_file():
            return sdk
    raise LauncherError(f"Android SDK tools were not found. Check {DEFAULT_SDK} or ANDROID_HOME.")


def github_json(path, *args):
    return json.loads(run([
        "gh", "api", "--hostname", "github.com", "--method", "GET", f"repos/{REPO}/{path}", *args,
    ], timeout=20))


def github_entries(path, key, *filters):
    pages = github_json(path, "--paginate", "--slurp", "-F", "per_page=100", *filters)
    return (entry for page in pages for entry in page[key])


def active_artifacts(path, *filters):
    now = datetime.now(timezone.utc)
    for artifact in github_entries(path, "artifacts", *filters):
        if not artifact["expired"] and datetime.fromisoformat(artifact["expires_at"]) > now:
            yield artifact


def is_ota_url(url):
    parsed = urlsplit(url)
    return parsed.scheme == "https" and parsed.netloc == OTA_HOST


class DebugApkLink(HTMLParser):
    url = None

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            href = dict(attrs).get("href") or ""
            if is_ota_url(href) and urlsplit(href).path.endswith(f"/{APK_NAME}"):
                self.url = href


def read_published_build(artifact, run_id):
    artifact_id = int(artifact["id"])
    result = subprocess.run(
        ["gh", "api", "--hostname", "github.com", f"repos/{REPO}/actions/artifacts/{artifact_id}/zip"],
        timeout=20, check=True, capture_output=True,
    )
    with ZipFile(BytesIO(result.stdout)) as bundle:
        metadata = json.loads(bundle.read("ota-links.json"))
    if (
        metadata.get("platform") != "android"
        or metadata.get("build_type") != "test"
        or metadata.get("include_debug") is not True
    ):
        return None
    if str(metadata.get("run_id")) != str(run_id):
        raise LauncherError(f"The Android build details do not match GitHub Actions run {run_id}.")
    number = str(metadata.get("build_number"))
    if not number.isdecimal() or int(number) < 1:
        return None
    expires_at = metadata.get("expires_at")
    return PublishedBuild(
        int(number), artifact_id, run_id, int(metadata.get("original_publish_run_id") or run_id),
        metadata.get("install_url") or "", datetime.fromisoformat(expires_at) if expires_at else None,
    )


def original_builds():
    for artifact in active_artifacts("actions/artifacts", "-f", f"name={ARTIFACT}"):
        workflow = artifact.get("workflow_run") or {}
        if workflow.get("head_branch") != BRANCH:
            continue
        build = read_published_build(artifact, workflow["id"])
        if build is not None:
            yield build


def regenerated_builds(now):
    # GitHub keeps the link details for one day. Include runs that started the day before.
    since = (now - timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
    runs = github_entries(
        f"actions/workflows/{REFRESH_WORKFLOW}/runs", "workflow_runs",
        "-f", f"branch={BRANCH}", "-f", f"created=>={since}",
    )
    for workflow in runs:
        for artifact in active_artifacts(f"actions/runs/{workflow['id']}/artifacts"):
            if not artifact["name"].startswith("ota-links-android-"):
                continue
            build = read_published_build(artifact, workflow["id"])
            if build is None:
                continue
            original = github_json(f"actions/runs/{build.original_run_id}")
            if (
                original["head_branch"] == BRANCH and original["path"] == ".github/workflows/test.yml"
                and original["run_number"] == build.number
            ):
                yield build


def published_builds():
    if not shutil.which("gh"):
        raise LauncherError("Install GitHub CLI (gh) and sign in to check for published builds.")
    now = datetime.now(timezone.utc)
    candidates = sorted(
        [*original_builds(), *regenerated_builds(now)],
        key=lambda build: (build.number, build.has_live_link(now), build.artifact_id), reverse=True,
    )
    builds = {}
    for build in candidates:
        builds.setdefault(build.number, build)
    return list(builds.values())


def run_url(run_id):
    return f"https://github.com/{REPO}/actions/runs/{run_id}"


def refresh_link_help(run_id=None):
    source = run_url(run_id) if run_id else "the original Test run URL"
    return (
        f"If the APK is still stored, use {source} in Regenerate OTA install link. "
        f"https://github.com/{REPO}/actions/workflows/{REFRESH_WORKFLOW}"
    )


def published_build(build=None):
    for candidate in published_builds():
        if build is None or candidate.number == build:
            print(f"GitHub Actions run {run_url(candidate.run_id)}", flush=True)
            return candidate
    missing = "the latest build" if build is None else f"build {build}"
    raise LauncherError(
        f"GitHub has no recent Android staging debug details for {missing}. "
        f"Use --list-builds to see the local builds. {refresh_link_help()}"
    )


def usable_cached_apk(apk, build, sdk):
    if apk.is_symlink() or not apk.is_file():
        return False
    try:
        verify_apk(apk, build, sdk)
    except (BadZipFile, LauncherError, subprocess.CalledProcessError):
        return False
    print(f"Using the cached APK for build {build}.", flush=True)
    return True


def cached_apks(folder):
    if folder.is_symlink() or not folder.is_dir():
        return []
    entries = []
    for apk in folder.glob(f"*-{APK_NAME}"):
        match = re.fullmatch(rf"([0-9]+)-{re.escape(APK_NAME)}", apk.name)
        if match and not apk.is_symlink() and apk.is_file():
            entries.append((int(match[1]), apk))
    return sorted(entries, reverse=True)


def find_cached_build(build, sdk):
    candidates = cached_apks(APK_CACHE / str(build))
    # For older cache files, check the build number inside the APK.
    if android_build_tools(sdk):
        candidates.extend(cached_apks(APK_CACHE))
    for _, apk in candidates:
        if usable_cached_apk(apk, build, sdk):
            return apk
    return None


def cached_build_dirs():
    return [
        folder for folder in APK_CACHE.glob("*")
        if re.fullmatch(r"[0-9]+", folder.name) and not folder.is_symlink() and folder.is_dir()
    ]


def cached_build_entries(sdk, build_dirs, *, verified_apks=None):
    verified_apks = verified_apks or {}
    entries = [
        (int(folder.name), artifact_id, apk)
        for folder in build_dirs
        for artifact_id, apk in cached_apks(folder)
    ]
    old_files = cached_apks(APK_CACHE)
    tools = android_build_tools(sdk) if old_files and sdk is not None else None
    for artifact_id, apk in old_files:
        build = verified_apks.get(apk)
        if build is None and tools is not None:
            try:
                build = apk_build_number(apk, tools)
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
                pass
        entries.append((build or 0, artifact_id, apk))
    return sorted(
        entries, key=lambda entry: (entry[0], entry[2] in verified_apks, entry[1]), reverse=True,
    )


def prune_apk_cache(sdk, *, verified_apks=None):
    build_dirs = cached_build_dirs()
    kept = set()
    for build, artifact_id, apk in cached_build_entries(sdk, build_dirs, verified_apks=verified_apks):
        key = ("build", build) if build else ("artifact", artifact_id)
        if key in kept or len(kept) == APK_CACHE_LIMIT:
            apk.unlink(missing_ok=True)
        else:
            kept.add(key)
    for folder in build_dirs:
        if not any(folder.iterdir()):
            folder.rmdir()


@contextmanager
def locked_launch(sdk):
    APK_CACHE.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (APK_CACHE / ".lock").open("a") as lock:
        # Run one launch at a time so two runs cannot stop each other's emulators.
        fcntl.flock(lock, fcntl.LOCK_EX)
        verified_apks = {}
        try:
            yield verified_apks
        finally:
            try:
                prune_apk_cache(sdk, verified_apks=verified_apks)
            except OSError as error:
                print(f"Could not clean the APK cache. {error}", file=sys.stderr)


def apk_for_build(build, sdk, published=None):
    cached = find_cached_build(build, sdk)
    if cached is not None:
        return cached
    return download_apk(published or published_build(build), sdk)


def download_apk(build, sdk):
    if not build.has_live_link(datetime.now(timezone.utc)):
        raise LauncherError(
            f"Build {build.number} has no active download link. {refresh_link_help(build.original_run_id)}"
        )

    print(f"Downloading MoneyLion staging debug build {build.number}.", flush=True)
    cache_dir = APK_CACHE / str(build.number)
    cache_dir.mkdir(exist_ok=True)
    cached = cache_dir / f"{build.artifact_id}-{APK_NAME}"
    with tempfile.TemporaryDirectory(prefix="download-", dir=cache_dir) as temporary:
        folder = Path(temporary)
        page = folder / "install.html"
        download(build.install_url, page, timeout=30)
        parser = DebugApkLink()
        parser.feed(page.read_text(encoding="utf-8"))
        if not parser.url:
            raise LauncherError(f"The install page has no {APK_NAME} link.")

        apk = folder / APK_NAME
        download(parser.url, apk, timeout=600)
        print(f"Downloaded {apk.stat().st_size // (1024 * 1024)} MiB.", flush=True)
        verify_apk(apk, build.number, sdk)
        apk.replace(cached)
    return cached


def android_build_tools(sdk):
    tools = [
        folder for folder in (sdk / "build-tools").glob("*")
        if (folder / "aapt").is_file() and (folder / "apksigner").is_file()
    ]
    return max(tools, key=lambda folder: tuple(map(int, re.findall(r"\d+", folder.name))), default=None)


def apk_build_number(apk, tools):
    badging = run([tools / "aapt", "dump", "badging", apk]).splitlines()
    package = next((line for line in badging if line.startswith("package:")), "")
    version = re.search(r"\bversionCode='([0-9]+)'", package)
    if version and f"name='{PACKAGE}'" in package and "application-debuggable" in badging:
        return int(version[1])
    return None


def verify_apk(apk, build, sdk):
    with ZipFile(apk) as archive:
        names = archive.namelist()
        if "AndroidManifest.xml" not in names or not any(name.startswith("lib/arm64-v8a/") for name in names):
            raise LauncherError("The APK must include an Android manifest and ARM64 libraries.")

    tools = android_build_tools(sdk)
    if tools is None:
        print("Android will check the APK signature during installation.", flush=True)
        return
    if apk_build_number(apk, tools) != build:
        raise LauncherError(f"The APK is not the expected debuggable {PACKAGE} build {build}.")
    run([tools / "apksigner", "verify", apk], timeout=90)
    print("Verified the APK package, build number, and file signature.", flush=True)


def cache_scrcpy():
    folder = SCRCPY_CACHE.parent
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="scrcpy-", dir=folder) as temporary:
        server = Path(temporary) / SCRCPY_CACHE.name
        download(SCRCPY_URL, server, timeout=40)
        if hashlib.sha256(server.read_bytes()).hexdigest() != SCRCPY_SHA256:
            raise LauncherError("The scrcpy download does not match the expected SHA-256 hash.")
        try:
            os.link(server, SCRCPY_CACHE)
        except FileExistsError:
            if SCRCPY_CACHE.read_bytes() != server.read_bytes():
                raise LauncherError(f"Orca already has a different file at {SCRCPY_CACHE}.")


def orca_emulator(orca, workspace, *args, timeout=60):
    reply = subprocess.run(
        [orca, "emulator", *args, "--json"], cwd=workspace, timeout=timeout,
        capture_output=True, text=True,
    )
    try:
        response = json.loads(reply.stdout)
    except json.JSONDecodeError as error:
        raise LauncherError(reply.stderr.strip() or "Orca did not send a valid response. Open Orca and try again.") from error
    if reply.returncode or not response.get("ok"):
        raise LauncherError(response.get("error", {}).get("message", "Orca could not complete the emulator command."))
    return response["result"]


def attach_device(orca, workspace, avd, adb):
    print(f"Starting or attaching to {avd} in Orca.", flush=True)
    try:
        result = orca_emulator(orca, workspace, "attach", avd, timeout=240)
    except LauncherError as error:
        message = str(error).lower()
        if "scrcpy" not in message or not ("certificate" in message or "issuer" in message):
            raise
        print("Orca could not verify the display helper download. Getting the official scrcpy server.", flush=True)
        cache_scrcpy()
        result = orca_emulator(orca, workspace, "attach", avd, timeout=240)

    serial = result.get("info", {}).get("deviceUdid", "")
    if not re.fullmatch(r"emulator-\d+", serial):
        raise LauncherError("Orca did not return an Android emulator serial.")
    identity = run([adb, "-s", serial, "emu", "avd", "name"]).splitlines()
    if not identity or identity[0] != avd:
        raise LauncherError(f"The Android device does not match the requested AVD {avd}.")
    if run([adb, "-s", serial, "shell", "getprop", "sys.boot_completed"]).strip() != "1":
        raise LauncherError(f"{avd} is still starting. Wait for Android to boot and try again.")
    return serial


def installed_staging_debug_build(device):
    package = run([*device, "shell", "dumpsys", "package", PACKAGE])
    version = re.search(r"^\s*versionCode=(\d+)\b", package, re.M)
    debug_flag = re.search(r"^\s*pkgFlags=\[[^\]\n]*\bDEBUGGABLE\b", package, re.M)
    if not version or not debug_flag:
        return None

    for resource, expected in (("API_ENV", "STAGING"), ("MOBILE_API_ROUTE", STAGING_ROUTE)):
        try:
            value = run([
                *device, "shell", "cmd", "overlay", "lookup", PACKAGE, f"{PACKAGE}:string/{resource}",
            ])
        except subprocess.CalledProcessError as error:
            if "failed to get the resource" in (error.stderr or "") + (error.stdout or ""):
                return None
            raise
        if value.strip() != expected:
            return None
    return int(version[1])


def booted_android_emulators(devices):
    return (
        device for device in devices
        if device["backend"] == "android" and device["state"] == "booted"
        and re.fullmatch(r"emulator-\d+", device["id"])
    )


def running_staging_emulators(adb, devices, *, skip_serial=None):
    for emulator in booted_android_emulators(devices):
        serial = emulator["id"]
        if serial == skip_serial:
            continue
        try:
            build = installed_staging_debug_build([adb, "-s", serial])
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
            print(f"Could not check the staging build on {emulator['name']}.", file=sys.stderr)
            continue
        if build is not None:
            yield emulator, build


def choose_avd(adb, devices, avds, build, *, prefer_staging):
    configured = [emulator for emulator in devices if emulator["name"] in avds]
    running = list(running_staging_emulators(adb, configured))
    if build is None and running:
        return max(running, key=lambda entry: entry[1])[0]["name"]
    for emulator, installed in running:
        if installed == build:
            return emulator["name"]
    if STAGING_AVD in avds and (prefer_staging or DEFAULT_AVD not in avds):
        return STAGING_AVD
    return DEFAULT_AVD


def print_emulator_builds(orca, workspace, sdk):
    devices = orca_emulator(orca, workspace, "devices", timeout=10)
    avds = set(run([sdk / "emulator/emulator", "-list-avds"], timeout=10).splitlines())
    installed = {emulator["id"]: build for emulator, build in running_staging_emulators(
        sdk / "platform-tools/adb", devices,
    )}
    running = list(booted_android_emulators(devices))
    if not avds and not running:
        print("  No Android emulators found.")
    for emulator in running:
        name, serial = emulator["name"], emulator["id"]
        avds.discard(name)
        build = installed.get(serial)
        version = f", staging debug build {build}" if build is not None else ""
        print(f"  {name} ({serial})  running{version}")
    for avd in sorted(avds):
        print(f"  {avd}  stopped")


def list_builds(orca, workspace):
    print("Android emulators")
    sdk = None
    try:
        sdk = find_sdk()
        print_emulator_builds(orca, workspace, sdk)
    except (LauncherError, OSError, subprocess.SubprocessError) as error:
        print(f"  Emulator status unavailable. {error}")

    print("\nCached APKs")
    cached = cached_build_entries(sdk, cached_build_dirs())
    if not cached:
        print(f"  No cached APKs in {APK_CACHE}.")
    for build, _, apk in cached:
        label = f"Build {build}" if build else "Unknown build"
        print(f"  {label}  {apk}")

    print("\nGitHub staging debug builds", flush=True)
    try:
        published = published_builds()
    except (LauncherError, BadZipFile, OSError, subprocess.SubprocessError, KeyError, ValueError):
        print("  GitHub builds unavailable. Check your connection and run gh auth status.")
        return
    if not published:
        print("  No recent build details found.")
    now = datetime.now(timezone.utc)
    for build in published:
        link = "no available link"
        if build.expires_at is not None:
            expiry = build.expires_at.astimezone(timezone.utc)
            if build.has_live_link(now):
                link = f"link expires {expiry:%Y-%m-%d %H:%M UTC}"
            elif expiry <= now:
                link = f"link expired {expiry:%Y-%m-%d %H:%M UTC}"
        print(f"  Build {build.number}  {link}  {run_url(build.run_id)}")


def stop_other_staging_emulators(orca, workspace, adb, serial, build):
    devices = orca_emulator(orca, workspace, "devices")
    stopped_all = True
    for emulator, installed in running_staging_emulators(adb, devices, skip_serial=serial):
        if installed > build:
            continue
        name = emulator["name"]
        other_serial = emulator["id"]
        try:
            orca_emulator(orca, workspace, "shutdown", "--device", other_serial)
            run([adb, "-s", other_serial, "wait-for-disconnect"], timeout=30)
        except (LauncherError, OSError, subprocess.SubprocessError) as error:
            print(f"Could not stop {name}. {error}", file=sys.stderr)
            stopped_all = False
        else:
            print(f"Stopped {name} with build {installed}. Its app data is saved.", flush=True)
    return stopped_all


def install_apk(device, serial, apk, build, installed):
    print(f"Installing build {build} on {serial}.", flush=True)
    try:
        run([*device, "install", "-r", "-t", apk], timeout=300)
    except subprocess.CalledProcessError as error:
        output = (error.stderr or "") + (error.stdout or "")
        if "INSTALL_FAILED_UPDATE_INCOMPATIBLE" in output:
            reason = "The installed app uses a different signing key."
        elif "INSTALL_FAILED_VERSION_DOWNGRADE" in output:
            reason = "This build number is lower than the installed build number."
        else:
            raise
        current = f" over build {installed}" if installed is not None else ""
        raise InstallConflict(f"Android cannot install build {build}{current}. {reason}") from error
    if installed_staging_debug_build(device) != build:
        raise LauncherError(f"Android did not report the expected staging debug build {build}.")


def launcher_command(workspace, *options):
    command = [str(Path(__file__).resolve()), *options]
    if workspace != DEFAULT_WORKSPACE:
        command.extend(("--workspace", str(workspace)))
    return shlex.join(command)


def print_install_help(workspace, adb, devices, serial, avd, build, installed):
    for emulator, version in running_staging_emulators(adb, devices, skip_serial=serial):
        if version == build:
            name = emulator["name"]
            print(f"Build {build} is already installed on {name}. Run", file=sys.stderr)
            print(f"  {launcher_command(workspace, '--build', str(build), '--avd', name)}", file=sys.stderr)
            break
    else:
        print("Use --avd with a clean virtual device to install the selected build.", file=sys.stderr)
    if installed is not None:
        print(f"To open build {installed} again on {avd}, run", file=sys.stderr)
        print(f"  {launcher_command(workspace, '--installed', '--avd', avd)}", file=sys.stderr)


def moneylion_is_open(activities):
    resumed = re.findall(r"(?:topResumedActivity|mResumedActivity)=([^\n]+)", activities)
    for activity in resumed:
        if f" {PACKAGE}/" in activity:
            return True
        # The sign-in page can open in a browser tab in the MoneyLion task.
        task = re.search(r" t(\d+)\b", activity)
        if task and re.search(
            rf"^\s*\* Task\{{[^\n]* #{task[1]} [^\n]*\bA=(?:\d+:)?{re.escape(PACKAGE)}(?=\s|\}})",
            activities, re.M,
        ):
            return True
    return False


def launch_installed(orca, workspace, device, serial):
    activity_output = run([
        *device, "shell", "cmd", "package", "resolve-activity", "--brief", "--user", "current",
        "-a", "android.intent.action.MAIN", "-c", "android.intent.category.LAUNCHER", "-p", PACKAGE,
    ])
    activity = re.search(rf"^{re.escape(PACKAGE)}/([A-Za-z0-9_.$]+)$", activity_output, re.M)
    if activity is None:
        raise LauncherError("Android could not find the MoneyLion launch activity.")
    orca_emulator(orca, workspace, "launch", PACKAGE, "--device", serial, "--activity", activity[1])
    for _ in range(15):
        activities = run([*device, "shell", "dumpsys", "activity", "activities"], timeout=10)
        if moneylion_is_open(activities):
            return
        time.sleep(1)
    raise LauncherError("Open MoneyLion in the emulator to finish launching it.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--avd", help="Choose an Android virtual device by name."
    )
    parser.add_argument(
        "--workspace", type=Path, default=DEFAULT_WORKSPACE,
        help="Path to the mobile-app workspace. The default is %(default)s.",
    )
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument(
        "--installed", action="store_true", help="Open the installed staging debug build without checking GitHub.",
    )
    selection.add_argument(
        "--build", type=int, metavar="NUMBER", help="Open this build number. The default is the latest published build.",
    )
    selection.add_argument(
        "--list-builds", action="store_true", help="Show running emulators, cached APKs, and download links.",
    )
    args = parser.parse_args()
    if args.build is not None and args.build < 1:
        parser.error("--build needs a positive build number")
    workspace = args.workspace.expanduser().resolve()
    avd = args.avd
    use_latest = args.build is None and not args.installed
    stopped_all = True

    try:
        if sys.platform != "darwin":
            raise LauncherError("This launcher uses the macOS Android SDK and Orca.")
        orca = os.getenv("ORCA_CLI_COMMAND") or (str(ORCA_BUNDLE_CLI) if ORCA_BUNDLE_CLI.is_file() else "orca")
        if args.list_builds:
            list_builds(orca, workspace)
            return 0
        if not workspace.is_dir():
            raise LauncherError(f"Workspace folder not found at {workspace}. Set --workspace to the mobile-app folder.")
        sdk = find_sdk()
        adb = sdk / "platform-tools/adb"
        avds = run([sdk / "emulator/emulator", "-list-avds"]).splitlines()
        with locked_launch(sdk) as verified_apks:
            devices = orca_emulator(orca, workspace, "devices")
            build = args.build
            published = None
            if use_latest:
                published = published_build()
                build = published.number
            if avd is None:
                avd = choose_avd(adb, devices, avds, build, prefer_staging=use_latest or args.installed)
            if avd not in avds:
                raise LauncherError(f"Android did not find {avd}. Use --avd with an existing device name.")

            serial = attach_device(orca, workspace, avd, adb)
            device = [adb, "-s", serial]
            installed = installed_staging_debug_build(device)
            if args.installed:
                if installed is None:
                    raise LauncherError(
                        "The AVD has no hosted staging debug build. Run the launcher without --installed."
                    )
                build = installed
            if installed == build:
                print(f"Using installed staging debug build {build} on {serial}.", flush=True)
            else:
                apk = apk_for_build(build, sdk, published)
                verified_apks[apk] = build
                install_apk(device, serial, apk, build, installed)
            launch_installed(orca, workspace, device, serial)
            if use_latest:
                try:
                    stopped_all = stop_other_staging_emulators(orca, workspace, adb, serial, build)
                except (LauncherError, OSError, subprocess.TimeoutExpired) as error:
                    print(f"Could not check the other running emulators. {error}", file=sys.stderr)
                    stopped_all = False
    except InstallConflict as error:
        print(f"Could not update MoneyLion on {avd}. {error}", file=sys.stderr)
        print_install_help(workspace, adb, devices, serial, avd, build, installed)
        return 1
    except subprocess.CalledProcessError as error:
        tool = Path(error.cmd[0]).name
        detail = error.stderr or (error.stdout if isinstance(error.stdout, str) else "")
        if isinstance(detail, bytes):
            detail = detail.decode(errors="replace")
        print(f"{tool} failed. {detail.strip()}", file=sys.stderr)
        return 1
    except subprocess.TimeoutExpired as error:
        print(f"{Path(error.cmd[0]).name} took too long. Check the connection or emulator and try again.", file=sys.stderr)
        return 1
    except (LauncherError, BadZipFile, OSError, KeyError, ValueError) as error:
        print(f"Could not start MoneyLion. {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Stopped by the user.", file=sys.stderr)
        return 130

    print(f"Build {build} is open on {avd}. In Orca, use + → Mobile Emulator to view it.")
    return 0 if stopped_all else 1


if __name__ == "__main__":
    sys.exit(main())
