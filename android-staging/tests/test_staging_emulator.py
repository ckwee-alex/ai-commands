import io
import os
import subprocess
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

import staging_emulator as android
from staging_common import LauncherError
from .staging_test_support import emulator


class StandaloneEmulatorTests(unittest.TestCase):
    def setUp(self):
        self.sdk = Path("/test-sdk")
        self.avd = "MoneyLion_Staging"
        self.serial = "emulator-5554"
        self.devices = f"List of devices attached\n{self.serial}\tdevice\n"
        self.identity = f"{self.avd}\nOK\n"
        self.adb = self.enterContext(patch.object(android, "run"))
        self.start = self.enterContext(patch.object(subprocess, "Popen"))
        self.clock = self.enterContext(patch.object(android, "time"))
        self.enterContext(redirect_stdout(io.StringIO()))

    def test_reuses_the_requested_running_avd(self):
        self.adb.side_effect = [
            f"List of devices attached\nemulator-5556\tdevice\n{self.serial}\tdevice\n",
            "Other_Test_AVD\nOK\n", self.identity, "1\n",
        ]
        self.clock.monotonic.side_effect = [0, 0]

        self.assertEqual(android.start_sdk_emulator(self.sdk, self.avd), self.serial)

        self.start.assert_not_called()
        self.clock.sleep.assert_not_called()
        self.adb.assert_called_with([
            self.sdk / "platform-tools/adb", "-s", self.serial, "shell", "getprop", "sys.boot_completed",
        ], timeout=5)

    def test_starts_an_avd_and_waits_for_android_to_boot(self):
        self.adb.side_effect = [
            "List of devices attached\n\n", self.devices, self.identity, "0\n",
            self.devices, self.identity, "1\n",
        ]
        self.start.return_value.poll.return_value = None
        self.clock.monotonic.side_effect = [0, 0, 1, 2]

        self.assertEqual(android.start_sdk_emulator(self.sdk, self.avd), self.serial)

        self.start.assert_called_once()
        self.assertEqual(self.start.call_args.args[0], [self.sdk / "emulator/emulator", "-avd", self.avd])
        self.assertEqual(self.clock.sleep.call_count, 2)

    def test_reports_an_early_emulator_exit(self):
        self.adb.return_value = "List of devices attached\n\n"
        self.start.return_value.poll.return_value = 1
        self.start.return_value.returncode = 1
        self.clock.monotonic.side_effect = [0, 0]

        with self.assertRaisesRegex(LauncherError, r"emulator process .* exited\. Exit code 1"):
            android.start_sdk_emulator(self.sdk, self.avd)

        self.clock.sleep.assert_not_called()

    def test_reports_a_boot_timeout(self):
        self.adb.return_value = "List of devices attached\n\n"
        self.start.return_value.poll.return_value = None
        self.clock.monotonic.side_effect = [0, 0, android.BOOT_TIMEOUT]

        with self.assertRaisesRegex(LauncherError, f"did not finish booting within {android.BOOT_TIMEOUT} seconds"):
            android.start_sdk_emulator(self.sdk, self.avd)

        self.clock.sleep.assert_called_once_with(1)


class EmulatorTests(unittest.TestCase):
    def test_orca_uses_the_selected_workspace_with_an_inherited_worktree(self):
        workspace = Path("/selected/mobile-app")
        reply = Mock(stdout='{"ok": true, "result": {"id": "emulator-5554"}}', returncode=0)
        with (
            patch.dict(os.environ, {"ORCA_WORKTREE_ID": "another-worktree"}),
            patch.object(subprocess, "run", return_value=reply) as run,
        ):
            android.orca_emulator("orca", workspace, "attach", "MoneyLion_Staging")
        run.assert_called_once_with(
            ["orca", "emulator", "attach", "MoneyLion_Staging", "--worktree", "current", "--json"],
            cwd=workspace, timeout=60, capture_output=True, text=True,
        )

    def test_accepts_the_sign_in_tab_in_the_moneylion_task(self):
        activities = """
  * Task{7932378 #9 type=standard A=10232:com.moneylion.beta U=0 visible=true}
    topResumedActivity=ActivityRecord{85345213 u0 com.android.chrome/.CustomTabActivity t9}
  * Task{9263081 #10 type=standard A=10162:com.android.chrome U=0 visible=false}
"""
        self.assertTrue(android._moneylion_is_open(activities))
        self.assertFalse(android._moneylion_is_open(activities.replace(" t9}", " t10}")))

    def test_waits_for_the_older_emulator_to_disconnect(self):
        serial = "emulator-5554"
        devices = [emulator(serial, "Older_Test_AVD"), emulator("emulator-5556", "MoneyLion_Staging")]
        workspace = Path("/selected/mobile-app")
        with (
            patch.object(android, "orca_emulator", side_effect=[devices, {}]) as orca,
            patch.object(android, "installed_staging_debug_build", return_value=780),
            patch.object(android, "run") as adb,
            redirect_stdout(io.StringIO()),
        ):
            self.assertTrue(android.stop_other_staging_emulators("orca", workspace, "adb", "emulator-5556", 784))
        orca.assert_called_with("orca", workspace, "shutdown", "--device", serial)
        adb.assert_called_once_with(["adb", "-s", serial, "wait-for-disconnect"], timeout=30)

    def test_replacement_requires_a_saved_snapshot(self):
        serial = "emulator-5554"
        device = ["adb", "-s", serial]
        avd = "MoneyLion_Staging"
        for replies, message in (
            (["KO: Snapshot save failed\n"], "could not save snapshot"),
            (["OK\n", "No snapshots found.\nOK\n"], "did not list snapshot"),
        ):
            with (
                self.subTest(replies=replies),
                patch.object(android, "installed_staging_debug_build", return_value=807),
                patch.object(android, "run", side_effect=[f"{avd}\nOK\n", *replies]) as adb,
                redirect_stdout(io.StringIO()),
            ):
                with self.assertRaisesRegex(LauncherError, message):
                    android.replace_apk(device, serial, Path("/test.apk"), 808, 807, avd=avd)
            self.assertTrue(all(entry.args[0][3:5] == ["emu", "avd"] for entry in adb.call_args_list))

    def test_failed_replacement_restores_the_previous_build(self):
        serial = "emulator-5554"
        device = ["adb", "-s", serial]
        avd = "MoneyLion_Staging"
        name = f"{avd}\nOK\n"
        apk = Path("/test.apk")
        install = [*device, "install", "-r", "-t", apk]
        load = [*device, "emu", "avd", "snapshot", "load", android.ROLLBACK_SNAPSHOT]
        error = subprocess.CalledProcessError(1, install, stderr="INSTALL_FAILED_INSUFFICIENT_STORAGE")
        with (
            patch.object(android, "installed_staging_debug_build", return_value=807) as check,
            patch.object(android, "run", side_effect=[
                name, "OK\n", f"-- {android.ROLLBACK_SNAPSHOT} 128M\nOK\n",
                name, "Success\n", error, name, "OK\n", "", name,
            ]) as adb,
            redirect_stdout(io.StringIO()),
            redirect_stderr(io.StringIO()) as errors,
        ):
            with self.assertRaises(subprocess.CalledProcessError) as raised:
                android.replace_apk(device, serial, apk, 808, 807, avd=avd)
            self.assertIs(error, raised.exception)
            self.assertEqual([entry.args[0] for entry in adb.call_args_list][-5:], [
                install, [*device, "emu", "avd", "name"], load,
                [*device, "wait-for-device"], [*device, "emu", "avd", "name"],
            ])
            self.assertEqual(check.call_count, 3)
        self.assertIn(f"Restored build 807 on {avd}", errors.getvalue())

    def test_cached_replacement_saves_the_selected_build_after_installing_it(self):
        serial = "emulator-5554"
        device = ["adb", "-s", serial]
        avd = "MoneyLion_Staging"
        name = f"{avd}\nOK\n"
        snapshots = f"-- {android.ROLLBACK_SNAPSHOT} 128M\n"
        apk = Path("/test.apk")
        with (
            patch.object(android, "installed_staging_debug_build", side_effect=[807, 807, 806, 806]),
            patch.object(android, "run", side_effect=[
                name, "OK\n", f"{snapshots}OK\n", name, "Success\n", "Success\n",
                name, "OK\n", f"{snapshots}-- {android.CACHED_SNAPSHOT} 128M\nOK\n",
            ]) as adb,
            redirect_stdout(io.StringIO()) as output,
        ):
            android.replace_apk(device, serial, apk, 806, 807, avd=avd, save_cached=True)
        self.assertEqual([entry.args[0] for entry in adb.call_args_list][-4:], [
            [*device, "install", "-r", "-t", apk], [*device, "emu", "avd", "name"],
            [*device, "emu", "avd", "snapshot", "save", android.CACHED_SNAPSHOT],
            [*device, "emu", "avd", "snapshot", "list"],
        ])
        self.assertIn(f"Saved snapshot {android.CACHED_SNAPSHOT} for build 806 on {avd}", output.getvalue())


if __name__ == "__main__":
    unittest.main()
