# Run MoneyLion staging on Android

Use `run-staging-android.py` to open the latest MoneyLion staging debug build or choose a build number.

## Requirements

- macOS with Python 3.15. [Python setup](../README.md#setup)
- Orca with a local `mobile-app` workspace.
- Android SDK with `adb` and `emulator`. Use an Android virtual device (AVD) that supports ARM64.
- GitHub CLI with access to Actions in `MoneyLion/mobile-app` to check for new builds.

The launcher checks `ANDROID_HOME`, `ANDROID_SDK_ROOT`, and `~/Library/Android/sdk` in that order.

## Run the launcher

1. Open the `mobile-app` workspace in Orca.
2. Run `gh auth status`. If you need to sign in, run `gh auth login`. If your organization requires single sign-on, authorize your GitHub CLI session.
3. From the `ai-commands` repository root, run the launcher.

   ```sh
   ./mobile/run-staging-android.py
   ```

4. In Orca, select **+ → Mobile Emulator**. If Orca asks for a device, select the AVD. Confirm that MoneyLion opens.

The default workspace is `~/Documents/Projects/mobile-app`. Set `--workspace` or `--avd` to choose a different workspace or AVD.

```sh
./mobile/run-staging-android.py --workspace "$HOME/work/mobile-app" --avd My_Android_Device
```

## Build selection and installation

Run the launcher without `--build` or `--installed` to use the newest published Android debug build on `master`. The launcher checks GitHub first. It opens the installed app if the build number and staging debug settings match.

For the newest build, the launcher first looks for a running AVD with that build. Otherwise it uses `MoneyLion_Staging` if it exists, or `Medium_Phone_API_37.0`.

To choose a build, add `--build` and the build number. The default AVD for `--build` and `--installed` is `Medium_Phone_API_37.0`.

```sh
./mobile/run-staging-android.py --build 780
```

The launcher checks the emulator, the Mac cache, and GitHub in that order. An installed build or cached APK can still be used after its download link expires. See the **Test** runs for build numbers and available debug downloads. [Android staging builds on GitHub](https://github.com/MoneyLion/mobile-app/actions/workflows/test.yml?query=branch%3Amaster)

To open the installed staging debug build without checking GitHub, run this command.

```sh
./mobile/run-staging-android.py --installed
```

When the launcher uses a published build, it prints the GitHub Actions run link. To download the APK by hand, open that run. Select **Install on Android → Install Debug** in the run summary.

The launcher checks the APK for an Android manifest and ARM64 libraries. When SDK Build-Tools provides `aapt` and `apksigner`, the launcher checks the package, build number, debug flag, and signature. The `apksigner` command requires Java.

The launcher asks Android for the first screen of `com.moneylion.beta`. It opens that screen in Orca and checks that the app is in front. Use a staging test account to sign in.

When the launcher picks the newest build, it shuts down other emulators running the same or an older MoneyLion staging debug build. It does this after MoneyLion opens. Each emulator keeps its app data when it shuts down.

## Where to find the app and APKs

- Android installs the app inside the AVD. On this Mac, `Medium_Phone_API_37.0` stores its virtual disk in `~/.android/avd/Medium_Phone.avd`. To see the APK path inside Android, run this command with the serial that the launcher prints.

  ```sh
  "$HOME/Library/Android/sdk/platform-tools/adb" -s emulator-5554 \
    shell pm path com.moneylion.beta
  ```

- The launcher saves APKs under `~/Library/Caches/MoneyLion/android-staging/<build-number>/`. It keeps one APK for each of the three highest build numbers in the cache. Each APK can use about 550 MiB. If you choose an older build, the launcher can install it and then remove its APK from the cache. The installed app lives inside the emulator.

## Troubleshoot

- **No active build.** Use `--installed` to open the staging debug build on your emulator. For a new build, wait for a **Test** run on `master` to publish a debug APK.
- **HTTP 403 on download.** Check the install link expiry in the printed run summary. If the link has expired, wait for a newer build.
- **Orca cannot attach to the AVD.** Check that Orca is open and the AVD exists. If Android is still starting, wait for it to boot. Run the launcher again. [Orca Android guide](https://github.com/stablyai/orca/blob/main/skill-guides/orca-emulator-android.md)
- **Orca reports a `scrcpy` certificate error.** The launcher downloads the official `scrcpy` 2.4 server, checks its SHA-256 hash, and tries again. When `curl` reports a certificate error, the launcher uses `/usr/local/gen-certs/gen-ca-bundle.crt` if the file exists. [scrcpy 2.4 release](https://github.com/Genymobile/scrcpy/releases/tag/v2.4)
- **`INSTALL_FAILED_UPDATE_INCOMPATIBLE`.** Android requires the same signing key for an in-place update. Use `--installed` to keep using the current staging debug build. To install the new build and keep the app data on this AVD, use `--avd` with a clean device. Uninstalling the app removes its local data. [Android signing guide](https://developer.android.com/studio/publish/app-signing#considerations)
- **`INSTALL_FAILED_VERSION_DOWNGRADE`.** Use `--build` with `--avd` to open the older build on a clean device. This keeps the newer build and its data on the original device.

### MoneyLion cannot connect on the company network

If the staging AVD needs the company CA, copy the company-issued certificate to it. Use the `adb` path for your SDK and the emulator serial that the launcher prints. This example uses the default SDK path and `emulator-5554`.

```sh
"$HOME/Library/Android/sdk/platform-tools/adb" -s emulator-5554 \
  push "$HOME/Downloads/NLOK.SSLPrivate.cer" /sdcard/Download/
```

In Android Settings, search for **Install a certificate**. Select **CA certificate**. Select the copied file. Restart MoneyLion. [Android debug certificate settings](https://github.com/MoneyLion/mobile-app/blob/master/android/app/src/debug/res/xml/network_security_config.xml#L3-L17)
