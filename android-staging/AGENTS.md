# Android staging

## Verify build and snapshot changes

If a live test would clear app data outside the user's request, use offline fixtures.

1. Test the default command with a fresh download. Test `--build NUMBER` with a cached APK while its GitHub link is active. Check the installed build and the [snapshot rules](README.md#switch-builds-on-the-same-avd).
2. Simulate a GitHub lookup failure and an APK download failure. Check that the default command selects the highest usable cached build and saves its snapshot. Simulate a failed replacement and verify that the launcher restores the previous build.
3. For a live check, get the AVD serial and installed build from `--list-builds`. Run `adb -s SERIAL emu avd snapshot list` with the SDK's `adb`. Record the build number, APK source, and launcher snapshot names. Check the [APK cache limit](README.md#apks).
4. Report which paths passed live checks.

## Verify sign-in

1. Open MoneyLion with the [staging launcher](README.md#run-the-launcher). Use `--installed` to check the build already on the emulator.
2. Sign in with a staging QA account. If the app asks how to send a verification code, select **Email** and tap **Send me a code**. Enter `0000` and tap **Verify**.
3. If the app asks you to set a passcode, enter `0000`. Enter it again to confirm.
4. If the app asks to enable notifications, tap **Not now**.
5. Confirm that the signed-in app opens and shows **Accounts** or **Discover**. Record the build number and the last screen you reached.
