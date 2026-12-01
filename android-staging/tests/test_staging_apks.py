import io
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

import staging_apks as apks
from staging_common import LauncherError
from .staging_test_support import published


class CacheTests(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.sdk = folder / "sdk"
        self.cache = folder / "cache"
        self.cache.mkdir()
        self.enterContext(patch.object(apks, "APK_CACHE", self.cache))

    def test_reuses_cached_apk_after_install_link_expires(self):
        cached = self._cache_apk(784, 10)
        rerun = published(784, 14, expired=True)
        with (
            patch.object(apks, "published_build") as lookup,
            patch.object(apks, "_download_apk") as download,
            redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(apks.apk_for_build(784, self.sdk, rerun), (cached, True))
            self.assertEqual(apks.apk_for_build(784, self.sdk), (cached, True))
        lookup.assert_not_called()
        download.assert_not_called()

    def test_downloads_build_when_apksigner_rejects_cached_apk(self):
        cached = self._cache_apk(784, 10)
        build = published(784, 14)
        error = subprocess.CalledProcessError(1, ["apksigner", "verify", cached])
        with (
            patch.object(apks, "verify_apk", side_effect=error) as verify,
            patch.object(apks, "_download_apk") as download,
        ):
            self.assertEqual(apks.apk_for_build(784, self.sdk, build), (download.return_value, False))
        verify.assert_called_once_with(cached, 784, self.sdk)
        download.assert_called_once_with(build, self.sdk)

    def test_cache_keeps_verified_apk_when_newer_copy_fails(self):
        verified = self._cache_apk(784, 10)
        rejected = self._cache_apk(784, 14)
        build = published(784, 14, expired=True)
        error = subprocess.CalledProcessError(1, ["apksigner", "verify", rejected])
        with (
            patch.object(apks, "verify_apk", side_effect=[error, None, None]),
            patch.object(apks, "_download_apk") as download,
            redirect_stdout(io.StringIO()),
        ):
            with apks.locked_launch(self.sdk) as verified_apks:
                apk, from_cache = apks.apk_for_build(build.number, self.sdk, build)
                self.assertEqual((apk, from_cache), (verified, True))
                verified_apks[apk] = build.number

            self.assertFalse(rejected.exists())
            self.assertEqual(apks.apk_for_build(build.number, self.sdk, build), (verified, True))
        download.assert_not_called()

    def test_expired_link_reports_original_run_when_download_is_needed(self):
        rerun = published(784, 14, expired=True, original_run_id=1010)
        with patch.object(apks, "download") as download:
            with self.assertRaises(LauncherError) as raised:
                apks.apk_for_build(784, self.sdk, rerun)
        self.assertIn("/actions/runs/1010", str(raised.exception))
        self.assertIn("regenerate-ota-link.yml", str(raised.exception))
        download.assert_not_called()

    def test_cache_keeps_one_apk_per_build_for_the_highest_three(self):
        for number in (781, 782, 783, 784):
            self._cache_apk(number, 10)
        newest_apk = self._cache_apk(784, 14)
        apks._prune_apk_cache(self.sdk)
        entries = apks.cached_builds(self.sdk)
        self.assertEqual([build for build, _, _ in entries], [784, 783, 782])
        self.assertEqual(entries[0][2], newest_apk)
        self.assertFalse((self.cache / "781").exists())

    def test_newest_cached_apk_skips_invalid_apks_and_checks_the_minimum(self):
        self._cache_apk(784, 10)
        valid = self._cache_apk(785, 11)
        self._cache_apk(786, 12).write_bytes(b"not an APK")
        with redirect_stdout(io.StringIO()):
            self.assertEqual(apks.newest_cached_apk(self.sdk, 785), (785, valid))
            self.assertIsNone(apks.newest_cached_apk(self.sdk, 786))

    def test_replacement_requires_signing_tools(self):
        apk = self._cache_apk(808, 12)
        with self.assertRaisesRegex(LauncherError, "Install Android SDK Build-Tools"):
            apks.verify_apk(apk, 808, self.sdk, require_signature=True)

    def _cache_apk(self, number, artifact_id):
        apk = self.cache / str(number) / f"{artifact_id}-{apks.APK_NAME}"
        apk.parent.mkdir(exist_ok=True)
        with ZipFile(apk, "w") as archive:
            archive.writestr("AndroidManifest.xml", b"manifest")
            archive.writestr("lib/arm64-v8a/libexample.so", b"library")
        return apk


if __name__ == "__main__":
    unittest.main()
