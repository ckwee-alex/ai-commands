#!/usr/bin/env python3.15
"""Open the latest or a selected MoneyLion staging debug build in Orca."""

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import hashlib
from html.parser import HTMLParser
from io import BytesIO
import json
import os
from pathlib import Path
import re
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


def available_artifacts():
    pages = json.loads(run([
        "gh", "api", "--hostname", "github.com", "--method", "GET", "--paginate",
        "--slurp", f"repos/{REPO}/actions/artifacts", "-f", f"name={ARTIFACT}",
        "-F", "per_page=100",
    ]))
    now = datetime.now(timezone.utc)
    available = []
    for page in pages:
        for artifact in page["artifacts"]:
            workflow = artifact.get("workflow_run") or {}
            if artifact["expired"] or workflow.get("head_branch") != BRANCH:
                continue
            if datetime.fromisoformat(artifact["expires_at"]) > now:
                available.append(artifact)
    return sorted(available, key=lambda artifact: artifact["created_at"], reverse=True)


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


def build_metadata(artifact):
    artifact_id = int(artifact["id"])
    result = subprocess.run(
        ["gh", "api", "--hostname", "github.com", f"repos/{REPO}/actions/artifacts/{artifact_id}/zip"],
        timeout=60, check=True, capture_output=True,
    )
    with ZipFile(BytesIO(result.stdout)) as bundle:
        metadata = json.loads(bundle.read("ota-links.json"))
    run_id = str(artifact["workflow_run"]["id"])
    if (
        metadata.get("platform") != "android"
        or metadata.get("build_type") != "test"
        or str(metadata.get("run_id")) != run_id
    ):
        raise LauncherError("This artifact does not describe an Android staging Test run.")
    return metadata


def published_build(build=None):
    if not shutil.which("gh"):
        raise LauncherError("Install GitHub CLI (gh) and sign in to check for published builds.")
    for artifact in available_artifacts():
        metadata = build_metadata(artifact)
        if metadata.get("include_debug") is not True:
            continue
        if build is None or int(metadata["build_number"]) == build:
            run_id = artifact["workflow_run"]["id"]
            print(f"GitHub Actions run https://github.com/{REPO}/actions/runs/{run_id}", flush=True)
            return artifact, metadata
    if build is not None:
        raise LauncherError(f"Build {build} is unavailable. Choose an installed, cached, or published build.")
    raise LauncherError(f"No active Android debug download for {BRANCH}. Use --installed or choose a cached build.")


def usable_cached_apk(apk, build, sdk):
    if apk.is_symlink() or not apk.is_file():
        return False
    try:
        verify_apk(apk, build, sdk)
    except (BadZipFile, LauncherError):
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


def prune_apk_cache(sdk):
    build_dirs = [
        folder for folder in APK_CACHE.iterdir()
        if re.fullmatch(r"[0-9]+", folder.name) and not folder.is_symlink() and folder.is_dir()
    ]
    entries = []
    for folder in build_dirs:
        entries.extend((int(folder.name), artifact_id, apk) for artifact_id, apk in cached_apks(folder))

    old_files = cached_apks(APK_CACHE)
    tools = android_build_tools(sdk) if old_files else None
    for artifact_id, apk in old_files:
        build = None
        if tools is not None:
            try:
                build = apk_build_number(apk, tools)
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
                pass
        entries.append((build or 0, artifact_id, apk))

    kept = set()
    for build, artifact_id, apk in sorted(entries, key=lambda entry: entry[:2], reverse=True):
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
        try:
            yield
        finally:
            try:
                prune_apk_cache(sdk)
            except OSError as error:
                print(f"Could not clean the APK cache. {error}", file=sys.stderr)


def cached_apk(artifact, metadata, sdk):
    build = int(metadata["build_number"])
    cache_dir = APK_CACHE / str(build)
    name = f"{int(artifact['id'])}-{APK_NAME}"
    for cached in (cache_dir / name, APK_CACHE / name):
        if usable_cached_apk(cached, build, sdk):
            return cached

    expires_at = metadata.get("expires_at")
    if not expires_at or datetime.fromisoformat(expires_at) <= datetime.now(timezone.utc):
        raise LauncherError("The signed install link has expired. Use a newer Test run when it is available.")
    if not is_ota_url(metadata["install_url"]):
        raise LauncherError(f"The signed install page must use {OTA_HOST} over HTTPS.")

    print(f"Downloading MoneyLion staging debug build {build}.", flush=True)
    cache_dir.mkdir(exist_ok=True)
    cached = cache_dir / name
    with tempfile.TemporaryDirectory(prefix="download-", dir=cache_dir) as temporary:
        folder = Path(temporary)
        page = folder / "install.html"
        download(metadata["install_url"], page, timeout=30)
        parser = DebugApkLink()
        parser.feed(page.read_text(encoding="utf-8"))
        if not parser.url:
            raise LauncherError(f"The install page has no {APK_NAME} link.")

        apk = folder / APK_NAME
        download(parser.url, apk, timeout=600)
        print(f"Downloaded {apk.stat().st_size // (1024 * 1024)} MiB.", flush=True)
        verify_apk(apk, build, sdk)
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
    print("Verified the APK package, build number, and signature.", flush=True)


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


def running_staging_emulators(adb, devices, *, skip_serial=None):
    for emulator in devices:
        serial = emulator["id"]
        if (
            emulator["backend"] != "android" or emulator["state"] != "booted"
            or serial == skip_serial or not re.fullmatch(r"emulator-\d+", serial)
        ):
            continue
        try:
            build = installed_staging_debug_build([adb, "-s", serial])
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
            print(f"Could not check the staging build on {emulator['name']}.", file=sys.stderr)
            continue
        if build is not None:
            yield emulator, build


def latest_build_avd(adb, devices, avds, build):
    for emulator, installed in running_staging_emulators(adb, devices):
        if installed == build and emulator["name"] in avds:
            return emulator["name"]
    return STAGING_AVD if STAGING_AVD in avds else DEFAULT_AVD


def stop_other_staging_emulators(orca, workspace, adb, serial, build):
    devices = orca_emulator(orca, workspace, "devices")
    stopped_all = True
    for emulator, installed in running_staging_emulators(adb, devices, skip_serial=serial):
        if installed > build:
            continue
        name = emulator["name"]
        try:
            orca_emulator(orca, workspace, "shutdown", "--device", emulator["id"])
        except (LauncherError, OSError, subprocess.TimeoutExpired) as error:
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
        hint = "Use --avd with a clean virtual device to install the selected build."
        if installed is not None:
            hint = f"Run with --installed to open build {installed}. {hint}"
        raise LauncherError(f"Android rejected build {build}. {reason} {hint}") from error
    if installed_staging_debug_build(device) != build:
        raise LauncherError(f"Android did not report the expected staging debug build {build}.")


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
        if re.search(rf"(?:topResumedActivity|mResumedActivity)=.*{re.escape(PACKAGE)}/", activities):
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
    args = parser.parse_args()
    if args.build is not None and args.build < 1:
        parser.error("--build needs a positive build number")
    workspace = args.workspace.expanduser().resolve()
    avd = args.avd or DEFAULT_AVD
    use_latest = args.build is None and not args.installed
    stopped_all = True

    try:
        if sys.platform != "darwin":
            raise LauncherError("This launcher uses the macOS Android SDK and Orca.")
        if not workspace.is_dir():
            raise LauncherError(f"Workspace folder not found at {workspace}. Set --workspace to the mobile-app folder.")
        orca = os.getenv("ORCA_CLI_COMMAND") or (str(ORCA_BUNDLE_CLI) if ORCA_BUNDLE_CLI.is_file() else "orca")
        sdk = find_sdk()
        adb = sdk / "platform-tools/adb"
        avds = run([sdk / "emulator/emulator", "-list-avds"]).splitlines()
        with locked_launch(sdk):
            devices = orca_emulator(orca, workspace, "devices")
            build = args.build
            artifact = metadata = None
            if use_latest:
                artifact, metadata = published_build()
                build = int(metadata["build_number"])
                if args.avd is None:
                    avd = latest_build_avd(adb, devices, avds, build)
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
                apk = find_cached_build(build, sdk) if args.build is not None else None
                if apk is None:
                    if artifact is None:
                        artifact, metadata = published_build(build)
                    apk = cached_apk(artifact, metadata, sdk)
                install_apk(device, serial, apk, build, installed)
            launch_installed(orca, workspace, device, serial)
            if use_latest:
                try:
                    stopped_all = stop_other_staging_emulators(orca, workspace, adb, serial, build)
                except (LauncherError, OSError, subprocess.TimeoutExpired) as error:
                    print(f"Could not check the other running emulators. {error}", file=sys.stderr)
                    stopped_all = False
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
