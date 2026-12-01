#!/usr/bin/env python3.15
"""Open MoneyLion staging in Orca or start Android Emulator separately."""

import argparse
import os
import shlex
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from zipfile import BadZipFile

from staging_apks import (
    APK_CACHE,
    apk_for_build,
    cached_apk_for_build,
    cached_builds,
    locked_launch,
    newest_cached_apk,
    verify_apk,
)
from staging_builds import published_builds, run_url
from staging_common import LauncherError, run
from staging_emulator import (
    InstallConflict,
    attach_device,
    clear_launcher_snapshots,
    find_sdk,
    install_apk,
    installed_staging_debug_build,
    launch_installed,
    orca_emulator,
    print_emulator_builds,
    replace_apk,
    running_staging_emulators,
    save_cached_build_snapshot,
    start_sdk_emulator,
    stop_other_staging_emulators,
)


DEFAULT_AVD = "MoneyLion_Staging"
DEFAULT_WORKSPACE = Path.home() / "Documents/Projects/mobile-app"
ORCA_BUNDLE_CLI = Path("/Applications/Orca.app/Contents/Resources/bin/orca")
GITHUB_UNAVAILABLE = "GitHub builds unavailable. Check your connection and run gh auth status."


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
        "--build", type=int, metavar="NUMBER",
        help="Open this build number. Save a snapshot if the launcher uses its cached APK.",
    )
    selection.add_argument(
        "--list-builds", action="store_true", help="Show emulators, cached APKs, and GitHub build and link status.",
    )
    selection.add_argument(
        "--emulator-only", action="store_true", help="Start the AVD in a standalone Android Emulator window.",
    )
    args = parser.parse_args()
    if args.build is not None and args.build < 1:
        parser.error("--build needs a positive build number")
    avd = args.avd
    use_latest = args.build is None and not args.installed
    stopped_all = True

    try:
        if sys.platform != "darwin":
            raise LauncherError("This launcher uses the Android SDK on macOS.")
        if args.list_builds:
            _list_builds()
            return 0
        sdk = find_sdk()
        avds = run([sdk / "emulator/emulator", "-list-avds"]).splitlines()
        if avd not in avds:
            raise LauncherError(f"Android did not find {avd}. Use --avd with an existing device name.")
        if args.emulator_only:
            serial = start_sdk_emulator(sdk, avd)
            print(f"{avd} is ready on {serial}.")
            return 0

        workspace = args.workspace.expanduser().resolve()
        if not workspace.is_dir():
            raise LauncherError(f"Workspace folder not found at {workspace}. Set --workspace to the mobile-app folder.")
        orca = os.getenv("ORCA_CLI_COMMAND") or (str(ORCA_BUNDLE_CLI) if ORCA_BUNDLE_CLI.is_file() else "orca")
        adb = sdk / "platform-tools/adb"
        with locked_launch(sdk) as verified_apks:
            devices = orca_emulator(orca, workspace, "devices")
            published = _github_builds() if use_latest else None

            serial = attach_device(orca, workspace, avd, adb)
            device = [adb, "-s", serial]
            installed = installed_staging_debug_build(device)
            if use_latest:
                build, apk, source = _select_latest_build(sdk, installed, published)
            elif args.installed:
                if installed is None:
                    raise LauncherError(
                        "The AVD has no hosted staging debug build. Run the launcher without --installed."
                    )
                build, apk, source = installed, None, "installed"
            else:
                build, apk, source = _select_requested_build(args.build, sdk, installed)

            save_cached = source == "cached"
            needs_install = installed != build
            replacing = needs_install and installed is not None and (save_cached or build > installed)
            if apk is not None:
                verified_apks[apk] = build
            if not needs_install:
                print(f"Using installed staging debug build {build} on {serial}.", flush=True)
            else:
                try:
                    if replacing:
                        verify_apk(apk, build, sdk, require_signature=True)
                        replace_apk(device, serial, apk, build, installed, avd=avd, save_cached=save_cached)
                    else:
                        install_apk(device, serial, apk, build, installed)
                except InstallConflict as error:
                    print(f"Could not update MoneyLion on {avd}. {error}", file=sys.stderr)
                    _print_install_help(workspace, adb, devices, serial, avd, build, installed)
                    return 1

            if save_cached and not replacing:
                save_cached_build_snapshot(device, avd, build)
            if save_cached or source == "published":
                clear_launcher_snapshots(device, avd, keep_cached=save_cached)
            launch_installed(orca, workspace, device, serial)
            if use_latest and published and build == published[0].number and published[0].has_live_link(
                datetime.now(timezone.utc),
            ):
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
        app = "Android Emulator" if args.emulator_only else "MoneyLion"
        print(f"Could not start {app}. {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Stopped by the user.", file=sys.stderr)
        return 130

    print(f"Build {build} is open on {avd}. In Orca, use + → Mobile Emulator to view it.")
    return 0 if stopped_all else 1


def _select_latest_build(sdk, installed, published):
    now = datetime.now(timezone.utc)
    latest = published[0] if published else None
    if latest is not None and latest.has_live_link(now):
        newer_cache = newest_cached_apk(sdk, max(latest.number, installed or 0) + 1)
        if newer_cache is not None:
            build, apk = newer_cache
            return build, apk, "cached"
        if installed is not None and installed >= latest.number:
            source = "published" if installed == latest.number else "installed"
            return installed, None, source
        print(f"GitHub Actions run {run_url(latest.run_id)}", flush=True)
        try:
            apk, from_cache = apk_for_build(latest.number, sdk, latest)
        except (LauncherError, BadZipFile, OSError, subprocess.SubprocessError, ValueError) as error:
            reason = f"Could not get GitHub build {latest.number}. {error}"
        else:
            return latest.number, apk, "cached" if from_cache else "published"
    elif latest is not None:
        reason = latest.unavailable_download_help(now)
    elif published is None:
        reason = GITHUB_UNAVAILABLE
    else:
        reason = "No staging debug build found in the recent GitHub Test runs."

    cached = newest_cached_apk(sdk, 1)
    if cached is not None:
        build, apk = cached
        print(f"Opening cached build {build}. {reason}", file=sys.stderr)
        return build, apk, "cached"
    if installed is not None:
        print(f"Opening installed build {installed}. {reason}", file=sys.stderr)
        return installed, None, "installed"
    raise LauncherError(f"{reason} No installed staging debug build or usable cached APK is available.")


def _select_requested_build(build, sdk, installed):
    if installed == build:
        apk = cached_apk_for_build(build, sdk)
        return build, apk, "cached" if apk is not None else "installed"
    apk, from_cache = apk_for_build(build, sdk)
    return build, apk, "cached" if from_cache else "published"


def _list_builds():
    print("Android emulators")
    sdk = None
    try:
        sdk = find_sdk()
        print_emulator_builds(sdk)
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
    published = _github_builds()
    if published is None:
        print(f"  {GITHUB_UNAVAILABLE}")
        return
    if not published:
        print("  No staging debug build found in the recent GitHub Test runs.")
    now = datetime.now(timezone.utc)
    for build in published:
        link = "no available link"
        if build.artifact_id is None:
            link = "OTA link details unavailable"
        elif build.apk_expired(now):
            link = "APK retention expired"
        elif build.expires_at is not None:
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


def _github_builds():
    try:
        return published_builds()
    except (LauncherError, BadZipFile, OSError, subprocess.SubprocessError, KeyError, ValueError):
        return None


if __name__ == "__main__":
    sys.exit(main())
