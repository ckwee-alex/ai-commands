import io
import subprocess
import sys
import tempfile
import unittest
from contextlib import nullcontext, redirect_stderr, redirect_stdout
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from unittest.mock import Mock, patch

import staging_emulator as android
from staging_common import LauncherError
from .staging_test_support import emulator, published


spec = spec_from_file_location("staging_android", Path(__file__).resolve().parents[1] / "run-staging-android.py")
launcher = module_from_spec(spec)
sys.modules[spec.name] = launcher
spec.loader.exec_module(launcher)


class LauncherTests(unittest.TestCase):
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
        running = emulator("emulator-5556", launcher.DEFAULT_AVD)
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
                android, run=Mock(return_value=f"{launcher.DEFAULT_AVD}\n"),
                orca_emulator=Mock(return_value=[running]), installed_staging_debug_build=Mock(return_value=784),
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
