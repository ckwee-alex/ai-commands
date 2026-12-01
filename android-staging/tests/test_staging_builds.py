import io
import json
import subprocess
import unittest
from datetime import datetime, timezone
from unittest.mock import Mock, patch
from zipfile import ZipFile

import staging_builds as builds
from staging_common import LauncherError
from .staging_test_support import published


class PublishedBuildTests(unittest.TestCase):
    def setUp(self):
        self.metadata = {
            "platform": "android",
            "build_type": "test",
            "include_debug": True,
            "run_id": 1010,
            "build_number": "784",
            "install_url": f"https://{builds.OTA_HOST}/install.html",
            "expires_at": "2026-11-21T01:00:00Z",
        }

    def test_reads_original_and_renewed_links(self):
        for changes, original_run in (({}, 1010), ({"original_publish_run_id": 1002}, 1002)):
            with self.subTest(changes=changes):
                self.assertEqual(
                    self._read_build(**changes),
                    builds.PublishedBuild(
                        784, 10, 1010, original_run, self.metadata["install_url"],
                        datetime(2026, 11, 21, 1, tzinfo=timezone.utc),
                    ),
                )

    def test_skips_other_build_types(self):
        for changes in ({"platform": "ios"}, {"build_type": "release"}, {"include_debug": False}):
            with self.subTest(changes=changes):
                self.assertIsNone(self._read_build(**changes))

    def test_an_unexpired_link_cannot_download_an_expired_apk(self):
        build = self._read_build(artifact_expires_at="2026-11-21T00:00:00Z")
        now = datetime(2026, 11, 21, 0, 30, tzinfo=timezone.utc)
        self.assertTrue(build.apk_expired(now))
        self.assertFalse(build.has_live_link(now))

    def test_rejects_a_different_run_id(self):
        with self.assertRaisesRegex(LauncherError, "do not match GitHub Actions run 1010"):
            self._read_build(run_id=1011)

    def _read_build(self, **changes):
        archive = io.BytesIO()
        with ZipFile(archive, "w") as bundle:
            bundle.writestr("ota-links.json", json.dumps(self.metadata | changes))
        with patch.object(subprocess, "run", return_value=Mock(stdout=archive.getvalue())):
            return builds._read_published_build({"id": 10}, 1010)


class BuildSelectionTests(unittest.TestCase):
    def test_finds_the_latest_debug_publish_without_link_details(self):
        workflow_runs = [{"id": 1011, "run_number": 807}, {"id": 1010, "run_number": 806}]
        debug = {"name": "Build Android debug staging app with Fastlane", "conclusion": "success"}
        publish = {"name": "Publish OTA install link", "conclusion": "success"}
        android = {"name": "Test Android / Build Android"}
        replies = {
            "actions/artifacts": [{"artifacts": []}],
            f"actions/workflows/{builds.REFRESH_WORKFLOW}/runs": [{"workflow_runs": []}],
            "actions/workflows/test.yml/runs": {"workflow_runs": workflow_runs},
            "actions/runs/1011/jobs": [{"jobs": [{**android, "steps": [{**debug, "conclusion": "skipped"}, publish]}]}],
            "actions/runs/1010/jobs": [{"jobs": [{**android, "steps": [debug, publish]}]}],
        }
        with (
            patch.object(builds.shutil, "which", return_value="/usr/bin/gh"),
            patch.object(builds, "_github_json", side_effect=lambda path, *args: replies[path]),
        ):
            published_builds = builds.published_builds()
        self.assertEqual([build.number for build in published_builds], [806])
        self.assertEqual(published_builds[0].original_run_id, 1010)
        self.assertFalse(published_builds[0].has_live_link(datetime.now(timezone.utc)))

    def test_finds_a_debug_publish_after_ten_skipped_runs(self):
        skipped_runs = [{"id": number + 1000, "run_number": number} for number in range(820, 810, -1)]
        publish_run = {"id": 1810, "run_number": 810}
        job = {
            "name": "Test Android / Build Android",
            "steps": [
                {"name": "Build Android debug staging app with Fastlane", "conclusion": "success"},
                {"name": "Publish OTA install link", "conclusion": "success"},
            ],
        }
        jobs_by_run = {"actions/runs/1810/jobs": [job]}
        with (
            patch.object(builds, "_github_json", side_effect=[
                {"workflow_runs": skipped_runs}, {"workflow_runs": [publish_run]},
            ]) as history,
            patch.object(builds, "_github_entries", side_effect=lambda path, *args: jobs_by_run.get(path, [])),
        ):
            self.assertEqual(builds._latest_publish_run(800), builds.PublishedBuild(810, None, 1810, 1810, "", None))
        self.assertEqual([request.args[-1] for request in history.call_args_list], ["page=1", "page=2"])

    def test_stops_at_the_known_build_number(self):
        runs = [{"id": number + 1000, "run_number": number} for number in range(809, 799, -1)]
        with (
            patch.object(builds, "_github_json", side_effect=[{"workflow_runs": runs}]) as history,
            patch.object(builds, "_github_entries") as jobs,
        ):
            self.assertIsNone(builds._latest_publish_run(809))
        history.assert_called_once()
        jobs.assert_not_called()

    def test_stops_after_the_last_page(self):
        with (
            patch.object(builds, "_github_json", side_effect=[{"workflow_runs": [{"id": 1810, "run_number": 810}]}]),
            patch.object(builds, "_github_entries", return_value=[]),
        ):
            self.assertIsNone(builds._latest_publish_run(800))

    def test_older_rerun_does_not_replace_the_highest_build(self):
        latest = published(784, 10, expired=True)
        older_rerun = published(780, 14)
        with (
            patch.object(builds.shutil, "which", return_value="/usr/bin/gh"),
            patch.object(builds, "_original_builds", return_value=[older_rerun, latest]),
            patch.object(builds, "_regenerated_builds", return_value=[]),
            patch.object(builds, "_latest_publish_run", return_value=None),
        ):
            self.assertEqual(builds.published_builds(), [latest, older_rerun])

    def test_uses_a_live_link_for_the_same_build(self):
        expired = published(784, 14, expired=True)
        refreshed = published(784, 13, original_run_id=expired.run_id)
        with (
            patch.object(builds.shutil, "which", return_value="/usr/bin/gh"),
            patch.object(builds, "_original_builds", return_value=[expired]),
            patch.object(builds, "_regenerated_builds", return_value=[refreshed]),
            patch.object(builds, "_latest_publish_run", return_value=None),
        ):
            self.assertEqual(builds.published_builds(), [refreshed])

    def test_refresh_must_come_from_the_matching_master_test_run(self):
        refreshed = published(784, 20, original_run_id=1010)
        origin = {"head_branch": "master", "path": ".github/workflows/test.yml", "run_number": 784}
        with (
            patch.object(builds, "_github_entries", return_value=[{"id": refreshed.run_id}]),
            patch.object(builds, "_active_artifacts", return_value=[{"name": "ota-links-android-path"}]),
            patch.object(builds, "_read_published_build", return_value=refreshed),
            patch.object(builds, "_github_json", return_value=origin) as lookup,
        ):
            now = datetime.now(timezone.utc)
            self.assertEqual(list(builds._regenerated_builds(now)), [refreshed])
            lookup.assert_called_once_with("actions/runs/1010")
            for field, value in (("head_branch", "feature"), ("run_number", 780)):
                lookup.return_value = {**origin, field: value}
                self.assertEqual(list(builds._regenerated_builds(now)), [])


if __name__ == "__main__":
    unittest.main()
