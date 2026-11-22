#!/usr/bin/env python3.15
"""Open the latest or a selected MoneyLion staging debug build in Orca."""

import argparse
import os
import shlex
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from zipfile import BadZipFile

from staging_apks import APK_CACHE, apk_for_build, cached_builds, locked_launch
from staging_builds import published_build, published_builds, run_url
from staging_common import LauncherError, run
from staging_emulator import (
    InstallConflict,
    attach_device,
    find_sdk,
    install_apk,
    installed_staging_debug_build,
    launch_installed,
    orca_emulator,
    print_emulator_builds,
    running_staging_emulators,
    stop_other_staging_emulators,
)


DEFAULT_AVD = "MoneyLion_Staging"
DEFAULT_WORKSPACE = Path.home() / "Documents/Projects/mobile-app"
ORCA_BUNDLE_CLI = Path("/Applications/Orca.app/Contents/Resources/bin/orca")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--avd", default=DEFAULT_AVD, help="Choose an Android virtual device by name. The default is %(default)s."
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
            _list_builds(orca, workspace)
            return 0
        if not workspace.is_dir():
            raise LauncherError(f"Workspace folder not found at {workspace}. Set --workspace to the mobile-app folder.")
        sdk = find_sdk()
        adb = sdk / "platform-tools/adb"
        avds = run([sdk / "emulator/emulator", "-list-avds"]).splitlines()
        if avd not in avds:
            raise LauncherError(f"Android did not find {avd}. Use --avd with an existing device name.")
        with locked_launch(sdk) as verified_apks:
            devices = orca_emulator(orca, workspace, "devices")
            build = args.build
            published = None
            if use_latest:
                published = published_build()
                build = published.number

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
                try:
                    install_apk(device, serial, apk, build, installed)
                except InstallConflict as error:
                    print(f"Could not update MoneyLion on {avd}. {error}", file=sys.stderr)
                    _print_install_help(workspace, adb, devices, serial, avd, build, installed)
                    return 1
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


def _list_builds(orca, workspace):
    print("Android emulators")
    sdk = None
    try:
        sdk = find_sdk()
        print_emulator_builds(orca, workspace, sdk)
    except (LauncherError, OSError, subprocess.SubprocessError) as error:
        print(f"  Emulator status unavailable. {error}")

    print("\nCached APKs")
    cached = cached_builds(sdk)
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


def _print_install_help(workspace, adb, devices, serial, avd, build, installed):
    if installed is not None:
        print(f"To open build {installed} again on {avd}, run", file=sys.stderr)
        print(f"  {_launcher_command(workspace, '--installed', '--avd', avd)}", file=sys.stderr)
    for emulator, version in running_staging_emulators(adb, devices, skip_serial=serial):
        if version == build:
            name = emulator["name"]
            print(f"Build {build} is already installed on {name}. Run", file=sys.stderr)
            print(f"  {_launcher_command(workspace, '--build', str(build), '--avd', name)}", file=sys.stderr)
            break
    else:
        print(
            f"To install build {build} on {avd}, first uninstall MoneyLion in Android Settings. "
            "This clears its local app data.", file=sys.stderr,
        )


def _launcher_command(workspace, *options):
    command = [str(Path(__file__).resolve()), *options]
    if workspace != DEFAULT_WORKSPACE:
        command.extend(("--workspace", str(workspace)))
    return shlex.join(command)


if __name__ == "__main__":
    sys.exit(main())
