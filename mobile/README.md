# Run MoneyLion staging on Android

Use `run-staging-android.py` to list, install, and open MoneyLion staging debug builds in Orca.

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

The default mode selects the highest build number in the recent GitHub build details for `master`. A renewed link keeps the original build number.

| Option | Build | AVD when you omit `--avd` |
|---|---|---|
| Default | Highest published build number | A running AVD with that build, then `MoneyLion_Staging`, then `Medium_Phone_API_37.0` |
| `--build NUMBER` | The specified build | A running AVD with that build, then `Medium_Phone_API_37.0`, then `MoneyLion_Staging` |
| `--installed` | The installed staging debug build | The running AVD with the highest installed build, then `MoneyLion_Staging`, then `Medium_Phone_API_37.0` |

To open a specific build, add `--build` and the build number.

```sh
./mobile/run-staging-android.py --build 780
```

The launcher uses the installed app if it matches the selected build. If it needs an APK, it looks in the Mac cache before it downloads the file. The installed app and the cached APK stay available after the link expires. [Android staging builds on GitHub](https://github.com/MoneyLion/mobile-app/actions/workflows/test.yml?query=branch%3Amaster)

To open an installed staging debug build without GitHub access, use `--installed`.

```sh
./mobile/run-staging-android.py --installed
```

When the launcher uses a published build, it prints the GitHub Actions run link. To download the APK by hand, open that run and follow its Android install link. Select **Install Debug** on the install page.

The launcher checks the APK for an Android manifest and ARM64 libraries. When SDK Build-Tools provides `aapt` and `apksigner`, the launcher checks the package, build number, debug flag, and signature. The `apksigner` command requires Java.

The launcher opens MoneyLion in Orca. It checks that MoneyLion or its sign-in tab is in front. Use a staging test account to sign in.

When the launcher picks the newest build, it shuts down other emulators running the same or an older MoneyLion staging debug build. It does this after MoneyLion opens. Each emulator keeps its app data when it shuts down.

## List builds

```sh
./mobile/run-staging-android.py --list-builds
```

The list shows installed builds, cached APK paths, and recent GitHub builds. It shows link expiry times in UTC. If GitHub is unavailable, the list shows the local results.

## Where to find the app and APKs

- Android installs the app inside the AVD. On this Mac, `Medium_Phone_API_37.0` stores its virtual disk in `~/.android/avd/Medium_Phone.avd`. To see the APK path inside Android, run this command with the serial that the launcher prints.

  ```sh
  "$HOME/Library/Android/sdk/platform-tools/adb" -s emulator-5554 \
    shell pm path com.moneylion.beta
  ```

- The launcher saves APKs under `~/Library/Caches/MoneyLion/android-staging/<build-number>/`. It keeps one APK for each of the three highest build numbers. For the selected build, it gives priority to the APK that passed verification. Each APK can use about 550 MiB. If you choose an older build, cleanup can remove its APK after installation.

## Troubleshoot

- **GitHub has no recent build details.** Run `--list-builds` to find an installed or cached build. Use `--installed` to open the installed build or `--build NUMBER` to use a cached APK.
- **Expired link or HTTP 403.** Check the link expiry with `--list-builds`. If you need to download the APK and it is still stored, use the original **Test** run URL in **Regenerate OTA install link** on `master`. When the workflow finishes, run the launcher again with `--build NUMBER`. [Regenerate OTA install link](https://github.com/MoneyLion/mobile-app/actions/workflows/regenerate-ota-link.yml)
- **Orca cannot attach to the AVD.** Check that Orca is open and the AVD exists. If Android is still starting, wait for it to boot. Run the launcher again. [Orca Android guide](https://github.com/stablyai/orca/blob/main/skill-guides/orca-emulator-android.md)
- **Orca reports a `scrcpy` certificate error.** The launcher downloads the official `scrcpy` 2.4 server, checks its SHA-256 hash, and tries again. When `curl` reports a certificate error, the launcher uses `/usr/local/gen-certs/gen-ca-bundle.crt` if the file exists. [scrcpy 2.4 release](https://github.com/Genymobile/scrcpy/releases/tag/v2.4)
- **`INSTALL_FAILED_UPDATE_INCOMPATIBLE`.** Android requires the same signing key for an in-place update. The launcher shows a command to reopen the installed build. If another running AVD has the requested build, it shows a command to open that AVD too. To install on a clean device, use `--avd` with its name. This keeps the app data on the original AVD. [Android signing guide](https://developer.android.com/studio/publish/app-signing#considerations)
- **`INSTALL_FAILED_VERSION_DOWNGRADE`.** Use `--build` with `--avd` to open the older build on a clean device. This keeps the newer build and its data on the original device.

### MoneyLion cannot connect on the company network

If the staging AVD needs the company CA, copy the company-issued certificate to it. Use the `adb` path for your SDK and the emulator serial that the launcher prints. This example uses the default SDK path and `emulator-5554`.

```sh
"$HOME/Library/Android/sdk/platform-tools/adb" -s emulator-5554 \
  push "$HOME/Downloads/NLOK.SSLPrivate.cer" /sdcard/Download/
```

In Android Settings, search for **Install a certificate**. Select **CA certificate**. Select the copied file. Restart MoneyLion. [Android debug certificate settings](https://github.com/MoneyLion/mobile-app/blob/master/android/app/src/debug/res/xml/network_security_config.xml#L3-L17)
