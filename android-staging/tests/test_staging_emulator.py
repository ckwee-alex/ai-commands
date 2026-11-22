import io
import os
import subprocess
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

import staging_emulator as android
from .staging_test_support import emulator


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


if __name__ == "__main__":
    unittest.main()
