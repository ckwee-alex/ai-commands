"""Control Android staging emulators through Orca and the Android SDK."""

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from staging_common import PACKAGE, LauncherError, download, run


DEFAULT_SDK = Path.home() / "Library/Android/sdk"
BOOT_TIMEOUT = 180
ROLLBACK_SNAPSHOT = "moneylion_staging_rollback"
CACHED_SNAPSHOT = "moneylion_staging_cached"
STAGING_ROUTE = "https://staging-mobile.moneylion.io"
# Orca 1.4.264 uses this server to show the Android screen.
SCRCPY_URL = "https://github.com/Genymobile/scrcpy/releases/download/v2.4/scrcpy-server-v2.4"
SCRCPY_SHA256 = "93c272b7438605c055e127f7444064ed78fa9ca49f81156777fd201e79ce7ba3"
SCRCPY_CACHE = Path.home() / "Library/Application Support/orca/scrcpy/scrcpy-server-v2.4.jar"


class InstallConflict(LauncherError):
    """Report when Android cannot update the installed app."""


def find_sdk():
    candidates = [os.getenv("ANDROID_HOME"), os.getenv("ANDROID_SDK_ROOT"), DEFAULT_SDK]
    for location in filter(None, candidates):
        sdk = Path(location).expanduser()
        if (sdk / "platform-tools/adb").is_file() and (sdk / "emulator/emulator").is_file():
            return sdk
    raise LauncherError(f"Android SDK tools were not found. Check {DEFAULT_SDK} or ANDROID_HOME.")


def start_sdk_emulator(sdk, avd):
    adb = sdk / "platform-tools/adb"
    serial = _sdk_emulator_serial(adb, avd)
    with tempfile.TemporaryFile() as log:
        process = None
        if serial is None:
            print(f"Starting {avd} in Android Emulator.", flush=True)
            process = subprocess.Popen(
                [sdk / "emulator/emulator", "-avd", avd], stdin=subprocess.DEVNULL,
                stdout=log, stderr=subprocess.STDOUT, start_new_session=True,
            )
        else:
            print(f"{avd} is already running on {serial}.", flush=True)

        deadline = time.monotonic() + BOOT_TIMEOUT
        while time.monotonic() < deadline:
            if process is not None and process.poll() is not None:
                log.seek(0)
                errors = [line for line in log.read().decode(errors="replace").splitlines() if line.startswith("ERROR")]
                detail = errors[-1] if errors else f"Exit code {process.returncode}."
                raise LauncherError(f"The emulator process for {avd} exited. {detail}")
            if serial is not None and _boot_completed(adb, serial):
                return serial
            time.sleep(1)
            serial = _sdk_emulator_serial(adb, avd)
    raise LauncherError(f"{avd} did not finish booting within {BOOT_TIMEOUT} seconds. Check Android Emulator.")


def _sdk_emulator_serial(adb, avd):
    return next((serial for serial, name in _sdk_emulators(adb) if name == avd), None)


def attach_device(orca, workspace, avd, adb):
    print(f"Starting or attaching to {avd} in Orca.", flush=True)
    try:
        result = orca_emulator(orca, workspace, "attach", avd, timeout=240)
    except LauncherError as error:
        message = str(error).lower()
        if "scrcpy" not in message or not ("certificate" in message or "issuer" in message):
            raise
        print("Orca could not verify the display helper download. Getting the official scrcpy server.", flush=True)
        _cache_scrcpy()
        result = orca_emulator(orca, workspace, "attach", avd, timeout=240)

    serial = result.get("info", {}).get("deviceUdid", "")
    if not re.fullmatch(r"emulator-\d+", serial):
        raise LauncherError("Orca did not return an Android emulator serial.")
    _check_avd_identity([adb, "-s", serial], avd)
    if run([adb, "-s", serial, "shell", "getprop", "sys.boot_completed"]).strip() != "1":
        raise LauncherError(f"{avd} is still starting. Wait for Android to boot and try again.")
    return serial


def _cache_scrcpy():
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


def replace_apk(device, serial, apk, build, installed, *, avd, save_cached=False):
    _check_installed_build(device, avd, installed)
    print(f"Saving a rollback snapshot for build {installed} on {avd}.", flush=True)
    _save_snapshot(device, ROLLBACK_SNAPSHOT)
    _check_installed_build(device, avd, installed)

    print(f"Removing build {installed} from {avd}. This clears MoneyLion's local app data.", flush=True)
    try:
        output = run([*device, "uninstall", PACKAGE], timeout=60)
        if output.strip() != "Success":
            raise LauncherError(f"Android did not confirm that it removed MoneyLion. {output.strip()}")
        install_apk(device, serial, apk, build, None)
        if save_cached:
            save_cached_build_snapshot(device, avd, build)
    except (LauncherError, OSError, subprocess.SubprocessError, KeyboardInterrupt):
        _restore_snapshot(device, avd, installed)
        raise


def _restore_snapshot(device, avd, installed):
    try:
        _check_avd_identity(device, avd)
        _snapshot_command(device, "load", ROLLBACK_SNAPSHOT)
        run([*device, "wait-for-device"], timeout=60)
        _check_installed_build(device, avd, installed)
    except (LauncherError, OSError, subprocess.SubprocessError) as error:
        print(
            f"Could not restore build {installed} on {avd}. Snapshot {ROLLBACK_SNAPSHOT} is available. {error}",
            file=sys.stderr,
        )
    else:
        print(f"Restored build {installed} on {avd} from snapshot {ROLLBACK_SNAPSHOT}.", file=sys.stderr)


def save_cached_build_snapshot(device, avd, build):
    _check_installed_build(device, avd, build)
    _save_snapshot(device, CACHED_SNAPSHOT)
    print(f"Saved snapshot {CACHED_SNAPSHOT} for build {build} on {avd}.", flush=True)


def clear_launcher_snapshots(device, avd, *, keep_cached):
    _check_avd_identity(device, avd)
    snapshots = _snapshot_command(device, "list")
    names = (ROLLBACK_SNAPSHOT,) if keep_cached else (ROLLBACK_SNAPSHOT, CACHED_SNAPSHOT)
    for name in names:
        if _has_snapshot(snapshots, name):
            _snapshot_command(device, "delete", name)
            print(f"Removed snapshot {name} from {avd}.", flush=True)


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
        if _moneylion_is_open(activities):
            return
        time.sleep(1)
    raise LauncherError("Open MoneyLion in the emulator to finish launching it.")


def _moneylion_is_open(activities):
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


def print_emulator_builds(sdk):
    adb = sdk / "platform-tools/adb"
    avds = set(run([sdk / "emulator/emulator", "-list-avds"], timeout=10).splitlines())
    running = list(_sdk_emulators(adb))
    if not avds and not running:
        print("  No Android emulators found.")
    for serial, name in running:
        avds.discard(name)
        if not _boot_completed(adb, serial):
            print(f"  {name} ({serial})  starting or offline")
            continue
        build = _read_installed_build(adb, serial, name)
        version = f", staging debug build {build}" if build is not None else ""
        print(f"  {name} ({serial})  running{version}")
    for avd in sorted(avds):
        print(f"  {avd}  stopped")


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


def running_staging_emulators(adb, devices, *, skip_serial=None):
    for emulator in _booted_android_emulators(devices):
        serial = emulator["id"]
        if serial == skip_serial:
            continue
        build = _read_installed_build(adb, serial, emulator["name"])
        if build is not None:
            yield emulator, build


def _booted_android_emulators(devices):
    return (
        device for device in devices
        if device["backend"] == "android" and device["state"] == "booted"
        and re.fullmatch(r"emulator-\d+", device["id"])
    )


def orca_emulator(orca, workspace, *args, timeout=60):
    reply = subprocess.run(
        [orca, "emulator", *args, "--worktree", "current", "--json"], cwd=workspace, timeout=timeout,
        capture_output=True, text=True,
    )
    try:
        response = json.loads(reply.stdout)
    except json.JSONDecodeError as error:
        raise LauncherError(reply.stderr.strip() or "Orca did not send a valid response. Open Orca and try again.") from error
    if reply.returncode or not response.get("ok"):
        raise LauncherError(response.get("error", {}).get("message", "Orca could not complete the emulator command."))
    return response["result"]


def _sdk_emulators(adb):
    for line in run([adb, "devices"], timeout=10).splitlines():
        match = re.match(r"^(emulator-\d+)\s", line)
        if match is None:
            continue
        serial = match[1]
        try:
            identity = run([adb, "-s", serial, "emu", "avd", "name"], timeout=5).splitlines()
        except subprocess.SubprocessError:
            continue
        if identity:
            yield serial, identity[0]


def _boot_completed(adb, serial):
    try:
        return run([adb, "-s", serial, "shell", "getprop", "sys.boot_completed"], timeout=5).strip() == "1"
    except subprocess.SubprocessError:
        return False


def _read_installed_build(adb, serial, name):
    try:
        return installed_staging_debug_build([adb, "-s", serial])
    except subprocess.SubprocessError:
        print(f"Could not check the staging build on {name}.", file=sys.stderr)
        return None


def _check_avd_identity(device, avd):
    identity = run([*device, "emu", "avd", "name"]).splitlines()
    if not identity or identity[0] != avd:
        raise LauncherError(f"The Android device does not match the requested AVD {avd}.")


def _check_installed_build(device, avd, installed):
    _check_avd_identity(device, avd)
    if installed_staging_debug_build(device) != installed:
        raise LauncherError(f"Android did not report the expected staging debug build {installed} on {avd}.")


def _save_snapshot(device, name):
    _snapshot_command(device, "save", name)
    if not _has_snapshot(_snapshot_command(device, "list"), name):
        raise LauncherError(f"Android Emulator did not list snapshot {name}.")


def _has_snapshot(listing, name):
    return re.search(rf"^\s*\S+\s+{re.escape(name)}\s", listing, re.M) is not None


def _snapshot_command(device, operation, *args):
    output = run([*device, "emu", "avd", "snapshot", operation, *args], timeout=BOOT_TIMEOUT)
    if output.strip().splitlines()[-1:] != ["OK"]:
        target = f"snapshot {args[0]}" if args else "snapshots"
        raise LauncherError(f"Android Emulator could not {operation} {target}. {output.strip()}")
    return output
