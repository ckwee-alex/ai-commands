# Run MoneyLion staging on Android

Use `run-staging-android.py` to open MoneyLion staging debug builds in Orca or start Android Emulator separately.

## Set up

- Use macOS and [Python 3.15](../README.md#setup).
- To open MoneyLion, open the local `mobile-app` workspace in Orca.
- Install `adb` and `emulator` in the Android SDK. Use an Android virtual device (AVD) that supports ARM64. The launcher checks `ANDROID_HOME`, `ANDROID_SDK_ROOT`, and `~/Library/Android/sdk` in that order.
- To look up published builds, install GitHub CLI with access to Actions in `MoneyLion/mobile-app`. Run `gh auth status`. Use `gh auth login` and authorize single sign-on if required.

## Run the launcher

Run the launcher from the repository root.

```sh
./android-staging/run-staging-android.py
```

| Option | Result |
|---|---|
| No option | Check for updates and open MoneyLion. |
| `--build NUMBER` | Open the specified build. Save a snapshot if the launcher uses its cached APK. |
| `--installed` | Open the installed staging debug build without a GitHub lookup. |
| `--list-builds` | List AVDs, cached APKs, and published builds with their GitHub run links and download status. |

The default command checks the latest published staging debug build on GitHub `master`. When the link is active, it checks these options in order.

1. Use the highest usable cached build if it is newer than the published build and any build on the selected AVD.
2. Use the installed build if its build number is the same as or higher than the published build number.
3. Use the latest published build. Check the cache before downloading the APK.

If the link is unavailable or the download fails, the launcher selects the highest usable cached build. If the cache has no usable APK, it opens the installed staging debug build if present. A renewed link keeps its original build number.

When the default command opens the latest published build, it checks if the link is still active. If the link is active, the launcher stops other emulators with the same or an older staging debug build. Each emulator keeps its app data.

Use `--avd NAME` to select an AVD. The default is `MoneyLion_Staging`. For Orca launches, use `--workspace PATH` to select a workspace. The default is `~/Documents/Projects/mobile-app`.

To view the app, select **+ → Mobile Emulator** in Orca. If Orca asks for a device, select the AVD. Sign in with a staging test account.

### Use a cached build

Run `--list-builds` to find the build numbers in the APK cache. To use build 807 from the cache, run this command.

```sh
./android-staging/run-staging-android.py --build 807
```

`--build` checks the cache for the requested build. If it needs to install the build and the cache has no usable APK, it downloads the APK. Whenever the launcher uses a cached APK, it saves `moneylion_staging_cached` after Android confirms the selected build.

## Start Android Emulator separately

Run this command from the repository root.

```sh
./android-staging/run-staging-android.py --emulator-only
```

The command starts the AVD in an Android Emulator window and waits for Android to boot. If the AVD is already running, the command reports its serial. If Orca started the AVD in the background, shut it down first to open a new Android Emulator window.

## APKs

The launcher uses `~/Library/Caches/MoneyLion/android-staging/<build-number>/` for new APKs.
It keeps one APK for each of the three highest build numbers with satisfactory check results.
It also keeps APKs with unknown build numbers or checks that it cannot complete.
The launcher can keep more than three APKs in these conditions.

The launcher checks the APK for an Android manifest and ARM64 libraries. If the Android SDK Build-Tools include `aapt` and `apksigner`, it also checks the package, build number, debug flag, and signature. `apksigner` requires Java.

To download an APK by hand, open the GitHub Actions run the launcher prints. Follow the Android install link and select **Install Debug**. [Published builds on GitHub](https://github.com/MoneyLion/mobile-app/actions/workflows/test.yml?query=branch%3Amaster)

To find the installed APK inside Android, replace `emulator-5554` with the serial from `--list-builds`. Use the `adb` path for your SDK.

```sh
"$HOME/Library/Android/sdk/platform-tools/adb" -s emulator-5554 \
  shell pm path com.moneylion.beta
```

## Troubleshoot

| Symptom | Action |
|---|---|
| `GitHub builds unavailable` | Check your connection and run `gh auth status`. Run `--list-builds` to see local builds. |
| `OTA link details unavailable`, `link expired`, or HTTP 403 | Check the build status with `--list-builds`. If the APK is still stored, run the renewal workflow on `master` with the original **Test** run URL. Run the launcher again after the workflow completes. [Regenerate OTA install link](https://github.com/MoneyLion/mobile-app/actions/workflows/regenerate-ota-link.yml) |
| `APK retention expired` | Use a new **Test** build. |
| Orca cannot attach to the AVD | Check that Orca is open and the AVD exists. If Android is still starting, wait for it to boot and retry. [Orca Android guide](https://github.com/stablyai/orca/blob/main/skill-guides/orca-emulator-android.md) |
| Orca reports a scrcpy certificate error | The launcher downloads the scrcpy 2.4 server, checks its SHA-256 hash, and retries the attach. [scrcpy 2.4 release](https://github.com/Genymobile/scrcpy/releases/tag/v2.4) |
| A download fails with `curl exit 60` | Check that the company CA bundle exists at `/usr/local/gen-certs/gen-ca-bundle.crt`. The launcher retries certificate verification with that bundle when it is available. |
| `INSTALL_FAILED_VERSION_DOWNGRADE` | Follow the command the launcher prints to reopen the installed build. If the requested APK is in the cache, run `--build NUMBER` again on the same AVD. [Switch builds](#switch-builds-on-the-same-avd) |

### Switch builds on the same AVD

When a staging debug build is already installed, the launcher uses a clean install to switch to a newer build or a different cached build. It verifies the APK with Android SDK Build-Tools. It saves the temporary `moneylion_staging_rollback` snapshot on the selected AVD. Then it uninstalls MoneyLion to clear its local app data and installs the selected APK. Sign in again after the clean install.

After the launcher installs a downloaded APK, it removes both launcher snapshots. After it uses a cached APK, it removes the rollback snapshot and keeps the cached snapshot. The default command also removes both snapshots when it reopens the latest published build with an active link.

If the launcher cannot save the rollback snapshot, it stops before it uninstalls MoneyLion. If the replacement fails, the launcher tries to restore the snapshot. It then checks the previous build. [Android snapshot guide](https://developer.android.com/studio/run/emulator-snapshots)

### MoneyLion cannot connect on the company network

If the staging AVD needs the company CA, copy the company-issued certificate to it. Use your SDK path and the serial from `--list-builds`.

```sh
"$HOME/Library/Android/sdk/platform-tools/adb" -s emulator-5554 \
  push "$HOME/Downloads/NLOK.SSLPrivate.cer" /sdcard/Download/
```

In Android Settings, search for **Install a certificate**. Select **CA certificate**, select the copied file, and restart MoneyLion. [Android debug certificate settings](https://github.com/MoneyLion/mobile-app/blob/master/android/app/src/debug/res/xml/network_security_config.xml#L3-L17)

## Diagrams and guide

- Find which module handles each dependency in the [architecture diagram](diagrams/architecture.svg).
- Follow the launch by operation in the [sequence diagram](diagrams/sequence.svg).
- Edit either diagram in the [OpenFlowKit document](diagrams/android-staging.openflow.json).
- Explore launch scenarios and look up Android tool terms in the [interactive explainer](android-staging-explained.html).
