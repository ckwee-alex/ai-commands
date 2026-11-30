import io
import subprocess
import sys
import tempfile
import unittest
from contextlib import nullcontext, redirect_stderr, redirect_stdout
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from unittest.mock import Mock, patch

import staging_builds as builds
import staging_emulator as android
from staging_common import LauncherError
from .staging_test_support import emulator, published


spec = spec_from_file_location("staging_android", Path(__file__).resolve().parents[1] / "run-staging-android.py")
launcher = module_from_spec(spec)
sys.modules[spec.name] = launcher
spec.loader.exec_module(launcher)


class LauncherTests(unittest.TestCase):
    def test_default_opens_installed_build_when_github_has_no_download_details(self):
        workspace = self.enterContext(tempfile.TemporaryDirectory())
        with (
            patch.object(launcher.sys, "platform", "darwin"),
            patch.object(launcher.sys, "argv", ["launcher", "--workspace", workspace]),
            patch.multiple(
                launcher, find_sdk=Mock(return_value=Path("/test-sdk")),
                run=Mock(return_value=f"{launcher.DEFAULT_AVD}\n"),
                orca_emulator=Mock(return_value=[]),
                locked_launch=Mock(return_value=nullcontext({})),
                published_builds=Mock(return_value=[]),
                newest_cached_apk=Mock(return_value=None),
                attach_device=Mock(return_value="emulator-5554"),
                installed_staging_debug_build=Mock(return_value=784),
                launch_installed=Mock(), stop_other_staging_emulators=Mock(return_value=True),
            ),
            redirect_stdout(io.StringIO()) as output,
            redirect_stderr(io.StringIO()) as errors,
        ):
            self.assertEqual(launcher.main(), 0, errors.getvalue())
            self.assertIn("Build 784 is open on MoneyLion_Staging", output.getvalue())
            launcher.launch_installed.assert_called_once()
            launcher.stop_other_staging_emulators.assert_not_called()

    def test_default_updates_when_a_newer_build_has_a_live_link(self):
        workspace = Path(self.enterContext(tempfile.TemporaryDirectory()))
        sdk = Path("/test-sdk")
        adb = sdk / "platform-tools/adb"
        serial = "emulator-5554"
        apk = Path("/cache/807/app-beta-debug.apk")
        newest = published(807, 11)
        with (
            patch.object(launcher.sys, "platform", "darwin"),
            patch.object(launcher.sys, "argv", ["launcher", "--workspace", str(workspace)]),
            patch.multiple(
                launcher, find_sdk=Mock(return_value=sdk), run=Mock(return_value=f"{launcher.DEFAULT_AVD}\n"),
                orca_emulator=Mock(return_value=[]), locked_launch=Mock(return_value=nullcontext({})),
                published_builds=Mock(return_value=[newest, published(806, 10)]),
                newest_cached_apk=Mock(return_value=None), attach_device=Mock(return_value=serial),
                installed_staging_debug_build=Mock(return_value=784), apk_for_build=Mock(return_value=(apk, False)),
                verify_apk=Mock(), replace_apk=Mock(), clear_launcher_snapshots=Mock(),
                launch_installed=Mock(), stop_other_staging_emulators=Mock(return_value=True),
            ),
            redirect_stdout(io.StringIO()) as output,
        ):
            self.assertEqual(launcher.main(), 0)
            launcher.apk_for_build.assert_called_once_with(807, sdk, newest)
            device = [adb, "-s", serial]
            launcher.replace_apk.assert_called_once_with(
                device, serial, apk, 807, 784, avd=launcher.DEFAULT_AVD, save_cached=False,
            )
            launcher.clear_launcher_snapshots.assert_called_once_with(device, launcher.DEFAULT_AVD, keep_cached=False)
        self.assertIn("Build 807 is open", output.getvalue())

    def test_default_clears_old_app_data_and_launcher_snapshots_after_an_update(self):
        workspace = self.enterContext(tempfile.TemporaryDirectory())
        sdk = Path("/test-sdk")
        serial = "emulator-5554"
        device = [sdk / "platform-tools/adb", "-s", serial]
        apk = Path("/cache/808/app-beta-debug.apk")
        install = [*device, "install", "-r", "-t", apk]
        avd_name = f"{launcher.DEFAULT_AVD}\nOK\n"
        snapshot = android.ROLLBACK_SNAPSHOT
        prior = f"-- {android.CACHED_SNAPSHOT} 128M\n-- before_build_807_from_784 128M\n"
        listing = f"-- {snapshot} 128M\n{prior}OK\n"
        with (
            patch.object(launcher.sys, "platform", "darwin"),
            patch.object(launcher.sys, "argv", ["launcher", "--workspace", workspace]),
            patch.multiple(
                launcher, find_sdk=Mock(return_value=sdk), run=Mock(return_value=f"{launcher.DEFAULT_AVD}\n"),
                orca_emulator=Mock(return_value=[]), locked_launch=Mock(return_value=nullcontext({})),
                published_builds=Mock(return_value=[published(808, 12)]), newest_cached_apk=Mock(return_value=None),
                apk_for_build=Mock(return_value=(apk, False)),
                attach_device=Mock(return_value=serial), installed_staging_debug_build=Mock(return_value=807),
                launch_installed=Mock(), stop_other_staging_emulators=Mock(return_value=True),
            ),
            patch.object(launcher, "verify_apk") as verify,
            patch.object(android, "installed_staging_debug_build", side_effect=[807, 807, 808]),
            patch.object(android, "run", side_effect=[
                avd_name, "OK\n", listing, avd_name, "Success\n", "Success\n",
                avd_name, listing, "OK\n", "OK\n",
            ]) as adb,
            redirect_stdout(io.StringIO()) as output,
            redirect_stderr(io.StringIO()) as errors,
        ):
            self.assertEqual(launcher.main(), 0, errors.getvalue())
            verify.assert_called_once_with(apk, 808, sdk, require_signature=True)
            self.assertEqual([entry.args[0] for entry in adb.call_args_list], [
                [*device, "emu", "avd", "name"],
                [*device, "emu", "avd", "snapshot", "save", snapshot],
                [*device, "emu", "avd", "snapshot", "list"],
                [*device, "emu", "avd", "name"],
                [*device, "uninstall", "com.moneylion.beta"],
                install,
                [*device, "emu", "avd", "name"],
                [*device, "emu", "avd", "snapshot", "list"],
                [*device, "emu", "avd", "snapshot", "delete", snapshot],
                [*device, "emu", "avd", "snapshot", "delete", android.CACHED_SNAPSHOT],
            ])
            launcher.attach_device.assert_called_once()
            self.assertEqual(launcher.attach_device.call_args.args[2:], (launcher.DEFAULT_AVD, device[0]))
            self.assertEqual(launcher.launch_installed.call_args.args[-2:], (device, serial))
        self.assertIn(f"Build 808 is open on {launcher.DEFAULT_AVD}", output.getvalue())

    def test_default_uses_cache_before_installed_when_latest_has_no_link(self):
        sdk = Path("/test-sdk")
        newest = builds.PublishedBuild(806, None, 1011, 1011, "", None)
        older = published(780, 10)
        apk = Path("/cache/783/app-beta-debug.apk")
        for cache, selection in ((None, (784, None, "installed")), ((783, apk), (783, apk, "cached"))):
            with (
                self.subTest(cache=cache),
                patch.object(launcher, "newest_cached_apk", return_value=cache) as cached_apk,
                patch.object(launcher, "apk_for_build") as fetch,
                redirect_stderr(io.StringIO()) as errors,
            ):
                self.assertEqual(launcher._select_latest_build(sdk, 784, [newest, older]), selection)
                cached_apk.assert_called_once_with(sdk, 1)
                fetch.assert_not_called()
                self.assertIn("Build 806 has no active download link.", errors.getvalue())
                self.assertIn(builds.run_url(1011), errors.getvalue())

    def test_download_failure_replaces_the_app_and_saves_the_latest_cached_build(self):
        workspace = self.enterContext(tempfile.TemporaryDirectory())
        sdk = Path("/test-sdk")
        avd = launcher.DEFAULT_AVD
        serial = "emulator-5554"
        device = [sdk / "platform-tools/adb", "-s", serial]
        cache = Path("/cache/806/app-beta-debug.apk")
        latest = published(808, 12)
        with (
            patch.object(launcher.sys, "platform", "darwin"),
            patch.object(launcher.sys, "argv", ["launcher", "--workspace", workspace]),
            patch.multiple(
                launcher, find_sdk=Mock(return_value=sdk), run=Mock(return_value=f"{avd}\n"),
                orca_emulator=Mock(return_value=[]), locked_launch=Mock(return_value=nullcontext({})),
                published_builds=Mock(return_value=[latest]), newest_cached_apk=Mock(side_effect=[None, (806, cache)]),
                apk_for_build=Mock(side_effect=LauncherError("Download of install.html failed (HTTP 403).")),
                attach_device=Mock(return_value=serial), installed_staging_debug_build=Mock(return_value=807),
                verify_apk=Mock(), replace_apk=Mock(), clear_launcher_snapshots=Mock(), launch_installed=Mock(),
                stop_other_staging_emulators=Mock(),
            ),
            redirect_stdout(io.StringIO()) as output,
            redirect_stderr(io.StringIO()) as errors,
        ):
            self.assertEqual(launcher.main(), 0, errors.getvalue())
            launcher.apk_for_build.assert_called_once_with(808, sdk, latest)
            launcher.replace_apk.assert_called_once_with(device, serial, cache, 806, 807, avd=avd, save_cached=True)
            launcher.clear_launcher_snapshots.assert_called_once_with(device, avd, keep_cached=True)
            launcher.stop_other_staging_emulators.assert_not_called()
        self.assertIn("Build 806 is open", output.getvalue())
        self.assertIn("HTTP 403", errors.getvalue())

    def test_build_refreshes_the_snapshot_when_its_installed_version_has_a_cached_apk(self):
        workspace = self.enterContext(tempfile.TemporaryDirectory())
        sdk = Path("/test-sdk")
        avd = launcher.DEFAULT_AVD
        serial = "emulator-5554"
        device = [sdk / "platform-tools/adb", "-s", serial]
        apk = Path("/cache/806/app-beta-debug.apk")
        args = ["launcher", "--workspace", workspace, "--build", "806"]
        for cached in (apk, None):
            with (
                self.subTest(cached=cached),
                patch.object(launcher.sys, "platform", "darwin"),
                patch.object(launcher.sys, "argv", args),
                patch.multiple(
                    launcher, find_sdk=Mock(return_value=sdk), run=Mock(return_value=f"{avd}\n"),
                    orca_emulator=Mock(return_value=[]), locked_launch=Mock(return_value=nullcontext({})),
                    published_builds=Mock(), cached_apk_for_build=Mock(return_value=cached), apk_for_build=Mock(),
                    attach_device=Mock(return_value=serial), installed_staging_debug_build=Mock(return_value=806),
                    save_cached_build_snapshot=Mock(), clear_launcher_snapshots=Mock(), launch_installed=Mock(),
                ),
                redirect_stdout(io.StringIO()),
                redirect_stderr(io.StringIO()) as errors,
            ):
                self.assertEqual(launcher.main(), 0, errors.getvalue())
                launcher.cached_apk_for_build.assert_called_once_with(806, sdk)
                launcher.published_builds.assert_not_called()
                launcher.apk_for_build.assert_not_called()
                if cached:
                    launcher.save_cached_build_snapshot.assert_called_once_with(device, avd, 806)
                    launcher.clear_launcher_snapshots.assert_called_once_with(device, avd, keep_cached=True)
                else:
                    launcher.save_cached_build_snapshot.assert_not_called()
                    launcher.clear_launcher_snapshots.assert_not_called()
                launcher.launch_installed.assert_called_once()

    def test_build_sets_the_snapshot_policy_from_the_apk_source(self):
        workspace = self.enterContext(tempfile.TemporaryDirectory())
        sdk = Path("/test-sdk")
        avd = launcher.DEFAULT_AVD
        serial = "emulator-5554"
        device = [sdk / "platform-tools/adb", "-s", serial]
        apk = Path("/cache/806/app-beta-debug.apk")
        for from_cache, installed in ((True, 807), (False, 805)):
            with (
                self.subTest(from_cache=from_cache),
                patch.object(launcher.sys, "platform", "darwin"),
                patch.object(launcher.sys, "argv", ["launcher", "--workspace", workspace, "--build", "806"]),
                patch.multiple(
                    launcher, find_sdk=Mock(return_value=sdk), run=Mock(return_value=f"{avd}\n"),
                    orca_emulator=Mock(return_value=[]), locked_launch=Mock(return_value=nullcontext({})),
                    published_builds=Mock(), apk_for_build=Mock(return_value=(apk, from_cache)),
                    attach_device=Mock(return_value=serial), installed_staging_debug_build=Mock(return_value=installed),
                    verify_apk=Mock(), replace_apk=Mock(), clear_launcher_snapshots=Mock(), launch_installed=Mock(),
                ),
                redirect_stdout(io.StringIO()),
            ):
                self.assertEqual(launcher.main(), 0)
                launcher.published_builds.assert_not_called()
                launcher.apk_for_build.assert_called_once_with(806, sdk)
                launcher.replace_apk.assert_called_once_with(
                    device, serial, apk, 806, installed, avd=avd, save_cached=from_cache,
                )
                launcher.clear_launcher_snapshots.assert_called_once_with(device, avd, keep_cached=from_cache)

    def test_default_treats_the_latest_published_build_as_cached_if_it_can_reuse_its_apk(self):
        sdk = Path("/test-sdk")
        latest = published(808, 12)
        apk = Path("/cache/808/app-beta-debug.apk")
        with (
            patch.object(launcher, "newest_cached_apk", return_value=None),
            patch.object(launcher, "apk_for_build", return_value=(apk, True)),
            redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(launcher._select_latest_build(sdk, 807, [latest]), (808, apk, "cached"))

    def test_launch_modes_use_one_default_avd(self):
        workspace = self.enterContext(tempfile.TemporaryDirectory())
        other_avd = "Other_Test_AVD"
        attach = Mock(return_value="emulator-5554")
        with (
            patch.object(launcher.sys, "platform", "darwin"),
            patch.multiple(
                launcher, find_sdk=Mock(return_value=Path("/test-sdk")),
                run=Mock(return_value=f"{other_avd}\nMoneyLion_Staging\n"),
                orca_emulator=Mock(return_value=[emulator("emulator-5556", other_avd)]),
                locked_launch=Mock(side_effect=lambda sdk: nullcontext({})),
                published_builds=Mock(return_value=[published(784, 10)]),
                newest_cached_apk=Mock(return_value=None),
                installed_staging_debug_build=Mock(return_value=784),
                cached_apk_for_build=Mock(return_value=None),
                attach_device=attach, launch_installed=Mock(),
                clear_launcher_snapshots=Mock(),
                stop_other_staging_emulators=Mock(return_value=True),
            ),
            redirect_stdout(io.StringIO()),
        ):
            for options, expected in (
                ([], "MoneyLion_Staging"),
                (["--build", "784"], "MoneyLion_Staging"),
                (["--installed"], "MoneyLion_Staging"),
                (["--installed", "--avd", other_avd], other_avd),
            ):
                with self.subTest(options=options):
                    args = ["launcher", "--workspace", workspace, *options]
                    with patch.object(launcher.sys, "argv", args):
                        self.assertEqual(launcher.main(), 0)
                    self.assertEqual(attach.call_args.args[2], expected)

    def test_signing_conflict_gives_commands_for_both_builds(self):
        adb = "adb"
        serial = "emulator-5554"
        command = [adb, "-s", serial, "install", "-r", "-t", Path("/test.apk")]
        error = subprocess.CalledProcessError(
            1, command, stderr="Failure [INSTALL_FAILED_UPDATE_INCOMPATIBLE]",
        )
        with patch.object(android, "run", side_effect=error) as run, redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(android.InstallConflict, "install build 784 over build 780"):
                android.install_apk(command[:3], serial, command[-1], 784, 780)
        run.assert_called_once_with(command, timeout=300)

        other_avd = "Older_Test_AVD"
        devices = [emulator(serial, other_avd), emulator("emulator-5556", launcher.DEFAULT_AVD)]
        with patch.object(android, "installed_staging_debug_build", return_value=784), redirect_stderr(io.StringIO()) as output:
            launcher._print_install_help(launcher.DEFAULT_WORKSPACE, adb, devices, serial, other_avd, 784, 780)
        self.assertIn("--build 784 --avd MoneyLion_Staging", output.getvalue())
        self.assertIn("--installed --avd Older_Test_AVD", output.getvalue())

        with redirect_stderr(io.StringIO()) as output:
            launcher._print_install_help(launcher.DEFAULT_WORKSPACE, adb, devices[:1], serial, other_avd, 784, 780)
        self.assertIn("first uninstall MoneyLion", output.getvalue())
        self.assertIn("clears its local app data", output.getvalue())

    def test_list_builds_shows_local_results_when_github_is_unavailable(self):
        serial = "emulator-5556"
        sdk = Path("/test-sdk")
        cached = Path("/cache/784/app-beta-debug.apk")
        launch = Mock()
        with (
            patch.object(launcher.sys, "platform", "darwin"),
            patch.object(launcher.sys, "argv", ["launcher", "--list-builds"]),
            patch.multiple(
                launcher, find_sdk=Mock(return_value=sdk),
                attach_device=launch, cached_builds=Mock(return_value=[(784, 10, cached)]),
                published_builds=Mock(side_effect=LauncherError("GitHub offline")),
            ),
            patch.multiple(
                android, run=Mock(side_effect=[f"{launcher.DEFAULT_AVD}\n", f"{serial}\tdevice\n",
                                             f"{launcher.DEFAULT_AVD}\nOK\n", "1\n"]),
                installed_staging_debug_build=Mock(return_value=784),
            ),
            redirect_stdout(io.StringIO()) as output,
        ):
            self.assertEqual(launcher.main(), 0)
        self.assertIn("running, staging debug build 784", output.getvalue())
        self.assertIn(str(cached), output.getvalue())
        self.assertIn("GitHub builds unavailable", output.getvalue())
        launch.assert_not_called()

    def test_list_builds_shows_the_run_url_when_link_details_are_missing(self):
        build = builds.PublishedBuild(806, None, 1010, 1010, "", None)
        with (
            patch.object(launcher.sys, "platform", "darwin"),
            patch.object(launcher.sys, "argv", ["launcher", "--list-builds"]),
            patch.multiple(
                launcher, find_sdk=Mock(return_value=Path("/test-sdk")), print_emulator_builds=Mock(),
                cached_builds=Mock(return_value=[]), published_builds=Mock(return_value=[build]),
            ),
            redirect_stdout(io.StringIO()) as output,
        ):
            self.assertEqual(launcher.main(), 0)
        self.assertIn(f"Build 806  OTA link details unavailable  {builds.run_url(1010)}", output.getvalue())

    def test_emulator_only_starts_the_selected_sdk_avd(self):
        sdk = Path("/test-sdk")
        avd = "Other_Test_AVD"
        args = ["launcher", "--emulator-only", "--avd", avd, "--workspace", "/missing-workspace"]
        with (
            patch.object(launcher.sys, "platform", "darwin"),
            patch.object(launcher.sys, "argv", args),
            patch.multiple(
                launcher, find_sdk=Mock(return_value=sdk), run=Mock(return_value=f"{avd}\n"),
                start_sdk_emulator=Mock(return_value="emulator-5556"), orca_emulator=Mock(),
                attach_device=Mock(), published_builds=Mock(), locked_launch=Mock(),
            ),
            redirect_stdout(io.StringIO()) as output,
        ):
            self.assertEqual(launcher.main(), 0)
            launcher.start_sdk_emulator.assert_called_once_with(sdk, avd)
            launcher.orca_emulator.assert_not_called()
            launcher.attach_device.assert_not_called()
            launcher.published_builds.assert_not_called()
            launcher.locked_launch.assert_not_called()
        self.assertIn(f"{avd} is ready on emulator-5556.", output.getvalue())


if __name__ == "__main__":
    unittest.main()
