# Run MoneyLion staging on Android

Use `run-staging-android.py` to list, install, and open MoneyLion staging debug builds in Orca.

## Set up

- Use macOS and [Python 3.15](../README.md#setup).
- Open the local `mobile-app` workspace in Orca.
- Install `adb` and `emulator` in the Android SDK. Use an Android virtual device (AVD) that supports ARM64. The launcher checks `ANDROID_HOME`, `ANDROID_SDK_ROOT`, and `~/Library/Android/sdk` in that order.
- To look up published builds, install GitHub CLI with access to Actions in `MoneyLion/mobile-app`. Run `gh auth status`. Use `gh auth login` and authorize single sign-on if required.

## Run the launcher

From the repository root, run:

```sh
./android-staging/run-staging-android.py
```

| Option | Result |
|---|---|
| No option | Open the highest build number in the recent published build details for `master`. A renewed link keeps its original build number. |
| `--build NUMBER` | Open the specified build. |
| `--installed` | Open the installed staging debug build without a GitHub lookup. |
| `--list-builds` | List AVDs, cached APKs, and published builds with link expiry times in UTC. |

Use `--workspace PATH` or `--avd NAME` to override the defaults, `~/Documents/Projects/mobile-app` and `MoneyLion_Staging`.

To view the app, select **+ → Mobile Emulator** in Orca. If Orca asks for a device, select the AVD. Sign in with a staging test account.

In default mode, the launcher stops other emulators that run the same or an older staging debug build after MoneyLion opens. Each emulator keeps its app data.

## APKs

The launcher reuses a matching installed build. If it needs to install the build, it checks the local APK cache before it downloads a file. The cache at `~/Library/Caches/MoneyLion/android-staging/<build-number>/` keeps one APK for each of the three highest cached build numbers.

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
| GitHub is unavailable or has no recent build details | Run `--list-builds` to see local results. Use `--installed` for an installed build or `--build NUMBER` for a cached APK. If GitHub is unavailable, check your connection and run `gh auth status`. |
| OTA link expired or the download returned HTTP 403 | Check the link expiry with `--list-builds`. If the link expired and the APK is still stored, run the renewal workflow on `master` with the original **Test** run URL. When it finishes, retry with `--build NUMBER`. [Regenerate OTA install link](https://github.com/MoneyLion/mobile-app/actions/workflows/regenerate-ota-link.yml) |
| Orca cannot attach to the AVD | Check that Orca is open and the AVD exists. If Android is still starting, wait for it to boot and retry. [Orca Android guide](https://github.com/stablyai/orca/blob/main/skill-guides/orca-emulator-android.md) |
| Orca reports a scrcpy certificate error | The launcher downloads the scrcpy 2.4 server, checks its SHA-256 hash, and retries the attach. [scrcpy 2.4 release](https://github.com/Genymobile/scrcpy/releases/tag/v2.4) |
| A download fails with `curl exit 60` | Check that the company CA bundle exists at `/usr/local/gen-certs/gen-ca-bundle.crt`. The launcher retries certificate verification with that bundle when it is available. |
| `INSTALL_FAILED_UPDATE_INCOMPATIBLE` or `INSTALL_FAILED_VERSION_DOWNGRADE` | Follow the command the launcher prints to reopen the installed build or switch to an AVD that has the requested build. To keep local app data, install the requested build on a different AVD. To use the same AVD, uninstall MoneyLion in Android Settings and retry. Uninstalling clears that app's local data. [Android signing guide](https://developer.android.com/studio/publish/app-signing#considerations) |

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
