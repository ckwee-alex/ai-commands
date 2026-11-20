import io
import subprocess
import sys
import tempfile
import unittest
from contextlib import nullcontext, redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from unittest.mock import Mock, patch
from zipfile import ZipFile


spec = spec_from_file_location("staging_android", Path(__file__).with_name("run-staging-android.py"))
launcher = module_from_spec(spec)
sys.modules[spec.name] = launcher
spec.loader.exec_module(launcher)


def published(number, artifact_id, *, expired=False, original_run_id=None):
    now = datetime.now(timezone.utc)
    run_id = artifact_id + 1000
    return launcher.PublishedBuild(
        number, artifact_id, run_id, original_run_id or run_id,
        f"https://{launcher.OTA_HOST}/install.html", now + timedelta(hours=-1 if expired else 1),
    )


def emulator(serial, name):
    return {"id": serial, "name": name, "state": "booted", "backend": "android"}


class BuildSelectionTests(unittest.TestCase):
    def test_older_rerun_does_not_replace_the_highest_build(self):
        latest = published(784, 10, expired=True)
        older_rerun = published(780, 14)
        with (
            patch.object(launcher.shutil, "which", return_value="/usr/bin/gh"),
            patch.object(launcher, "original_builds", return_value=[older_rerun, latest]),
            patch.object(launcher, "regenerated_builds", return_value=[]),
        ):
            self.assertEqual(launcher.published_builds(), [latest, older_rerun])

    def test_uses_a_live_link_for_the_same_build(self):
        expired = published(784, 14, expired=True)
        refreshed = published(784, 13, original_run_id=expired.run_id)
        with (
            patch.object(launcher.shutil, "which", return_value="/usr/bin/gh"),
            patch.object(launcher, "original_builds", return_value=[expired]),
            patch.object(launcher, "regenerated_builds", return_value=[refreshed]),
        ):
            self.assertEqual(launcher.published_builds(), [refreshed])

    def test_refresh_must_come_from_the_matching_master_test_run(self):
        refreshed = published(784, 20, original_run_id=1010)
        origin = {"head_branch": "master", "path": ".github/workflows/test.yml", "run_number": 784}
        with (
            patch.object(launcher, "github_entries", return_value=[{"id": refreshed.run_id}]),
            patch.object(launcher, "active_artifacts", return_value=[{"name": "ota-links-android-path"}]),
            patch.object(launcher, "read_published_build", return_value=refreshed),
            patch.object(launcher, "github_json", return_value=origin) as lookup,
        ):
            now = datetime.now(timezone.utc)
            self.assertEqual(list(launcher.regenerated_builds(now)), [refreshed])
            lookup.assert_called_once_with("actions/runs/1010")
            for field, value in (("head_branch", "feature"), ("run_number", 780)):
                lookup.return_value = {**origin, field: value}
                self.assertEqual(list(launcher.regenerated_builds(now)), [])


class CacheTests(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.sdk = folder / "sdk"
        self.cache = folder / "cache"
        self.cache.mkdir()
        self.enterContext(patch.object(launcher, "APK_CACHE", self.cache))

    def cache_apk(self, number, artifact_id):
        apk = self.cache / str(number) / f"{artifact_id}-{launcher.APK_NAME}"
        apk.parent.mkdir(exist_ok=True)
        with ZipFile(apk, "w") as archive:
            archive.writestr("AndroidManifest.xml", b"manifest")
            archive.writestr("lib/arm64-v8a/libexample.so", b"library")
        return apk

    def test_reuses_cached_apk_after_install_link_expires(self):
        cached = self.cache_apk(784, 10)
        rerun = published(784, 14, expired=True)
        with (
            patch.object(launcher, "published_build") as lookup,
            patch.object(launcher, "download_apk") as download,
            redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(launcher.apk_for_build(784, self.sdk, rerun), cached)
            self.assertEqual(launcher.apk_for_build(784, self.sdk), cached)
        lookup.assert_not_called()
        download.assert_not_called()

    def test_downloads_build_when_apksigner_rejects_cached_apk(self):
        cached = self.cache_apk(784, 10)
        build = published(784, 14)
        error = subprocess.CalledProcessError(1, ["apksigner", "verify", cached])
        with (
            patch.object(launcher, "verify_apk", side_effect=error) as verify,
            patch.object(launcher, "download_apk") as download,
        ):
            self.assertIs(launcher.apk_for_build(784, self.sdk, build), download.return_value)
        verify.assert_called_once_with(cached, 784, self.sdk)
        download.assert_called_once_with(build, self.sdk)

    def test_cache_keeps_verified_apk_when_newer_copy_fails(self):
        verified = self.cache_apk(784, 10)
        rejected = self.cache_apk(784, 14)
        build = published(784, 14, expired=True)
        error = subprocess.CalledProcessError(1, ["apksigner", "verify", rejected])
        with (
            patch.object(launcher, "verify_apk", side_effect=[error, None, None]),
            patch.object(launcher, "download_apk") as download,
            redirect_stdout(io.StringIO()),
        ):
            with launcher.locked_launch(self.sdk) as verified_apks:
                apk = launcher.apk_for_build(build.number, self.sdk, build)
                self.assertEqual(apk, verified)
                verified_apks[apk] = build.number

            self.assertFalse(rejected.exists())
            self.assertEqual(launcher.apk_for_build(build.number, self.sdk, build), verified)
        download.assert_not_called()

    def test_expired_link_reports_original_run_when_download_is_needed(self):
        rerun = published(784, 14, expired=True, original_run_id=1010)
        with patch.object(launcher, "download") as download:
            with self.assertRaises(launcher.LauncherError) as raised:
                launcher.apk_for_build(784, self.sdk, rerun)
        self.assertIn("/actions/runs/1010", str(raised.exception))
        self.assertIn("regenerate-ota-link.yml", str(raised.exception))
        download.assert_not_called()

    def test_cache_keeps_one_apk_per_build_for_the_highest_three(self):
        for number in (781, 782, 783, 784):
            self.cache_apk(number, 10)
        newest_apk = self.cache_apk(784, 14)
        launcher.prune_apk_cache(self.sdk)
        entries = launcher.cached_build_entries(self.sdk, launcher.cached_build_dirs())
        self.assertEqual([build for build, _, _ in entries], [784, 783, 782])
        self.assertEqual(entries[0][2], newest_apk)
        self.assertFalse((self.cache / "781").exists())


class EmulatorTests(unittest.TestCase):
    def test_accepts_the_sign_in_tab_in_the_moneylion_task(self):
        activities = """
  * Task{7932378 #9 type=standard A=10232:com.moneylion.beta U=0 visible=true}
    topResumedActivity=ActivityRecord{85345213 u0 com.android.chrome/.CustomTabActivity t9}
  * Task{9263081 #10 type=standard A=10162:com.android.chrome U=0 visible=false}
"""
        self.assertTrue(launcher.moneylion_is_open(activities))
        self.assertFalse(launcher.moneylion_is_open(activities.replace(" t9}", " t10}")))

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
                published_build=Mock(return_value=published(784, 10)),
                installed_staging_debug_build=Mock(return_value=784),
                attach_device=attach, launch_installed=Mock(),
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
        with patch.object(launcher, "run", side_effect=error) as run, redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(launcher.InstallConflict, "install build 784 over build 780"):
                launcher.install_apk(command[:3], serial, command[-1], 784, 780)
        run.assert_called_once_with(command, timeout=300)

        other_avd = "Older_Test_AVD"
        devices = [emulator(serial, other_avd), emulator("emulator-5556", launcher.DEFAULT_AVD)]
        with patch.object(launcher, "installed_staging_debug_build", return_value=784), redirect_stderr(io.StringIO()) as output:
            launcher.print_install_help(launcher.DEFAULT_WORKSPACE, adb, devices, serial, other_avd, 784, 780)
        self.assertIn("--build 784 --avd MoneyLion_Staging", output.getvalue())
        self.assertIn("--installed --avd Older_Test_AVD", output.getvalue())

        with redirect_stderr(io.StringIO()) as output:
            launcher.print_install_help(launcher.DEFAULT_WORKSPACE, adb, devices[:1], serial, other_avd, 784, 780)
        self.assertIn("first uninstall MoneyLion", output.getvalue())
        self.assertIn("clears its local app data", output.getvalue())

    def test_waits_for_the_older_emulator_to_disconnect(self):
        serial = "emulator-5554"
        devices = [emulator(serial, "Older_Test_AVD"), emulator("emulator-5556", launcher.DEFAULT_AVD)]
        workspace = launcher.DEFAULT_WORKSPACE
        with (
            patch.object(launcher, "orca_emulator", side_effect=[devices, {}]) as orca,
            patch.object(launcher, "installed_staging_debug_build", return_value=780),
            patch.object(launcher, "run") as adb,
            redirect_stdout(io.StringIO()),
        ):
            self.assertTrue(launcher.stop_other_staging_emulators("orca", workspace, "adb", "emulator-5556", 784))
        orca.assert_called_with("orca", workspace, "shutdown", "--device", serial)
        adb.assert_called_once_with(["adb", "-s", serial, "wait-for-disconnect"], timeout=30)

    def test_list_builds_shows_local_results_when_github_is_unavailable(self):
        running = emulator("emulator-5556", launcher.DEFAULT_AVD)
        sdk = Path("/test-sdk")
        cached = Path("/cache/784/app-beta-debug.apk")
        launch = Mock()
        with (
            patch.object(launcher.sys, "platform", "darwin"),
            patch.object(launcher.sys, "argv", ["launcher", "--list-builds"]),
            patch.multiple(
                launcher, find_sdk=Mock(return_value=sdk), run=Mock(return_value=f"{launcher.DEFAULT_AVD}\n"),
                orca_emulator=Mock(return_value=[running]), installed_staging_debug_build=Mock(return_value=784),
                attach_device=launch, cached_build_dirs=Mock(return_value=[]),
                cached_build_entries=Mock(return_value=[(784, 10, cached)]),
                published_builds=Mock(side_effect=launcher.LauncherError("GitHub offline")),
            ),
            redirect_stdout(io.StringIO()) as output,
        ):
            self.assertEqual(launcher.main(), 0)
        self.assertIn("running, staging debug build 784", output.getvalue())
        self.assertIn(str(cached), output.getvalue())
        self.assertIn("GitHub builds unavailable", output.getvalue())
        launch.assert_not_called()


if __name__ == "__main__":
    unittest.main()
