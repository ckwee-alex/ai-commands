import io
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch
from zipfile import MAX_EXTRACT_VERSION, ZipFile, ZipInfo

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
        rejected.write_bytes(b"not an APK")
        build = published(784, 14, expired=True)
        with (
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

    def test_download_checks_the_apk_before_caching_it(self):
        build = published(784, 14)
        apk_url = build.install_url.replace("install.html", apks.APK_NAME)

        def download(url, path, *, timeout):
            if url == build.install_url:
                self.assertEqual(timeout, 30)
                path.write_text(f'<a href="{apk_url}">Install Debug</a>', encoding="utf-8")
            else:
                self.assertEqual(url, apk_url)
                self.assertEqual(timeout, 600)
                self._write_apk(path)

        with (
            patch.object(apks, "download", side_effect=download),
            patch.object(apks, "verify_apk", wraps=apks.verify_apk) as verify,
            redirect_stdout(io.StringIO()),
        ):
            apk, from_cache = apks.apk_for_build(build.number, self.sdk, build)
        verify.assert_called_once()
        self.assertEqual(verify.call_args.args[1:], (build.number, self.sdk))
        self.assertEqual(verify.call_args.args[0].name, apks.APK_NAME)
        self.assertEqual(apk, self.cache / "784" / f"14-{apks.APK_NAME}")
        self.assertTrue(apk.is_file())
        self.assertFalse(from_cache)

    def test_cache_keeps_one_apk_per_build_for_the_highest_three(self):
        for number in (781, 782, 783, 784):
            self._cache_apk(number, 10)
        newest_apk = self._cache_apk(784, 14)
        with patch.object(apks, "_verify_apk", wraps=apks._verify_apk) as verify:
            apks._prune_apk_cache(self.sdk)
        entries = apks.cached_builds(self.sdk)
        self.assertEqual([build for build, _, _ in entries], [784, 783, 782])
        self.assertEqual(entries[0][2], newest_apk)
        self.assertFalse((self.cache / "781").exists())
        self.assertEqual([call.args[1] for call in verify.call_args_list], [784, 784, 783, 782])

    def test_cache_keeps_a_usable_copy_of_an_unselected_build(self):
        usable = self._cache_apk(784, 10)
        broken = self._cache_apk(784, 14)
        broken.write_bytes(b"not an APK")
        selected = self._cache_apk(785, 15)
        with patch.object(apks, "_verify_apk", wraps=apks._verify_apk) as verify:
            with apks.locked_launch(self.sdk) as verified_apks:
                verified_apks[selected] = 785
        self.assertTrue(usable.exists())
        self.assertTrue(selected.exists())
        self.assertFalse(broken.exists())
        self.assertEqual([call.args[0] for call in verify.call_args_list], [broken, usable])

    def test_cache_reuses_the_check_for_the_selected_apk(self):
        selected = self._cache_apk(784, 10)
        newer_copy = self._cache_apk(784, 14)
        with patch.object(apks, "_verify_apk", wraps=apks._verify_apk) as verify:
            with apks.locked_launch(self.sdk) as verified_apks:
                verified_apks[selected] = 784
        self.assertTrue(selected.exists())
        self.assertFalse(newer_copy.exists())
        verify.assert_called_once_with(newer_copy, 784, self.sdk)

    def test_cache_keeps_lower_builds_when_higher_apks_are_invalid(self):
        usable_builds = [self._cache_apk(number, 10) for number in (781, 782, 783)]
        invalid_builds = [self._cache_apk(number, 10) for number in (784, 785, 786)]
        for apk in invalid_builds:
            apk.write_bytes(b"not an APK")

        with patch.object(apks, "_verify_apk", wraps=apks._verify_apk) as verify:
            apks._prune_apk_cache(self.sdk)
        self.assertEqual([apk for _, _, apk in apks.cached_builds(self.sdk)], usable_builds[::-1])
        self.assertEqual([call.args[0] for call in verify.call_args_list], invalid_builds[::-1])

    def test_cache_keeps_a_lower_apk_after_an_incomplete_selection_check(self):
        requested, *higher_apks = self._four_cached_builds()
        build = published(781, 10, expired=True)
        checks, signing_attempts = self._mock_apk_checks_with_timeout(requested)

        with checks:
            with self.assertRaisesRegex(LauncherError, "no active download link"):
                with apks.locked_launch(self.sdk):
                    apks.apk_for_build(build.number, self.sdk, build)
            self.assertTrue(requested.exists())
            self.assertEqual(signing_attempts, [requested])

            with apks.locked_launch(self.sdk):
                pass
        self.assertFalse(requested.exists())
        self.assertEqual(signing_attempts, [requested, *reversed(higher_apks)])

    def test_cache_can_remove_a_lower_apk_after_a_satisfactory_check(self):
        requested, *higher_apks = self._four_cached_builds()
        checks, signing_attempts = self._mock_apk_checks_with_timeout(requested)

        with checks, redirect_stdout(io.StringIO()):
            with apks.locked_launch(self.sdk) as verified_apks:
                self.assertIsNone(apks.cached_apk_for_build(781, self.sdk))
                self.assertEqual(apks.cached_apk_for_build(781, self.sdk), requested)
                verified_apks[requested] = 781
        self.assertFalse(requested.exists())
        self.assertEqual(signing_attempts, [requested, requested, *reversed(higher_apks)])

    def test_cache_can_remove_a_lower_apk_after_a_download_replaces_it(self):
        requested, *higher_apks = self._four_cached_builds()
        build = published(781, 10)
        apk_url = build.install_url.replace("install.html", apks.APK_NAME)
        checks, signing_attempts = self._mock_apk_checks_with_timeout(requested)

        def download(url, path, *, timeout):
            if url == build.install_url:
                path.write_text(f'<a href="{apk_url}">Install Debug</a>', encoding="utf-8")
            else:
                self.assertEqual(url, apk_url)
                self._write_apk(path)

        with checks, patch.object(apks, "download", side_effect=download), redirect_stdout(io.StringIO()):
            with apks.locked_launch(self.sdk) as verified_apks:
                apk, from_cache = apks.apk_for_build(build.number, self.sdk, build)
                self.assertEqual(apk, requested)
                self.assertFalse(from_cache)
                self.assertTrue(apk.exists())
                verified_apks[apk] = build.number
        self.assertFalse(requested.exists())
        self.assertEqual(signing_attempts[0], requested)
        self.assertEqual(signing_attempts[1].name, apks.APK_NAME)
        self.assertEqual(signing_attempts[2:], list(reversed(higher_apks)))

    def test_cache_keeps_copies_after_incomplete_checks(self):
        usable = self._cache_apk(784, 10)
        timed_out = self._cache_apk(784, 11)
        tool_error = self._cache_apk(784, 12)
        invalid_signature = self._cache_apk(784, 14)
        tools = self._fake_build_tools()

        def run(command, *, timeout=60):
            if command[0] == tools / "aapt":
                return self._badging(784)
            apk = command[-1]
            if apk == timed_out:
                raise subprocess.TimeoutExpired(command, timeout)
            if apk == tool_error:
                raise subprocess.CalledProcessError(1, command, stderr="Unable to locate a Java Runtime.")
            if apk == invalid_signature:
                raise subprocess.CalledProcessError(1, command, stderr="DOES NOT VERIFY\nERROR: Missing signature")
            return ""

        with patch.object(apks, "run", side_effect=run):
            apks._prune_apk_cache(self.sdk)
        for apk in (usable, timed_out, tool_error):
            self.assertTrue(apk.exists())
        self.assertFalse(invalid_signature.exists())

    def test_cache_counts_root_apks_with_known_build_numbers(self):
        older_copy = self._cache_apk(None, 10)
        unknown = self._cache_apk(None, 12)
        newest_copy = self._cache_apk(784, 14)
        for number in (782, 783):
            self._cache_apk(number, 10)
        tools = self._fake_build_tools()

        def run(command, *, timeout=60):
            if command[0] != tools / "aapt":
                return ""
            apk = command[-1]
            if apk == unknown:
                raise subprocess.TimeoutExpired(command, timeout)
            build = 784 if apk == older_copy else int(apk.parent.name)
            return self._badging(build)

        with patch.object(apks, "run", side_effect=run):
            apks._prune_apk_cache(self.sdk)
        self.assertTrue(newest_copy.exists())
        self.assertTrue(unknown.exists())
        self.assertFalse(older_copy.exists())

    def test_cache_removes_a_copy_with_a_bad_zip_filename(self):
        usable = self._cache_apk(784, 10)
        broken = self._cache_apk(784, 14)
        archive = bytearray(broken.read_bytes())
        central_directory = archive.index(b"PK\x01\x02")
        utf8_flag_byte = central_directory + 9
        filename_start = central_directory + 46
        archive[utf8_flag_byte] |= 0x08
        archive[filename_start] = 0xFF
        broken.write_bytes(archive)

        with apks.locked_launch(self.sdk):
            pass
        self.assertTrue(usable.exists())
        self.assertFalse(broken.exists())

    def test_cache_keeps_an_apk_with_an_unsupported_zip_version(self):
        usable = self._cache_apk(784, 10)
        newer_copy = usable.with_name(f"14-{apks.APK_NAME}")
        manifest = ZipInfo("AndroidManifest.xml")
        manifest.extract_version = MAX_EXTRACT_VERSION + 1
        with ZipFile(newer_copy, "w") as archive:
            archive.writestr(manifest, b"manifest")
            archive.writestr("lib/arm64-v8a/libexample.so", b"library")

        with apks.locked_launch(self.sdk):
            pass
        self.assertTrue(usable.exists())
        self.assertTrue(newer_copy.exists())

    def test_cache_deletion_error_preserves_the_launch_result(self):
        self._cache_apk(784, 10)
        self._cache_apk(784, 14)
        launch_error = LauncherError("Could not open MoneyLion.")
        with (
            patch.object(Path, "unlink", side_effect=PermissionError("Cannot remove the APK.")),
            redirect_stderr(io.StringIO()) as errors,
        ):
            with apks.locked_launch(self.sdk):
                pass
            with self.assertRaises(LauncherError) as raised:
                with apks.locked_launch(self.sdk):
                    raise launch_error
        self.assertIs(raised.exception, launch_error)
        self.assertEqual(errors.getvalue().count("Could not clean the APK cache."), 2)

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

    def _four_cached_builds(self):
        return [self._cache_apk(number, 10) for number in (781, 782, 783, 784)]

    def _mock_apk_checks_with_timeout(self, target):
        tools = self._fake_build_tools()
        signing_attempts = []

        def run(command, *, timeout=60):
            apk = command[-1]
            if command[0] == tools / "aapt":
                folder = apk.parent.parent if apk.name == apks.APK_NAME else apk.parent
                return self._badging(int(folder.name))
            signing_attempts.append(apk)
            if apk == target and signing_attempts.count(apk) == 1:
                raise subprocess.TimeoutExpired(command, timeout)
            return ""

        return patch.object(apks, "run", side_effect=run), signing_attempts

    def _cache_apk(self, number, artifact_id):
        folder = self.cache if number is None else self.cache / str(number)
        folder.mkdir(exist_ok=True)
        apk = folder / f"{artifact_id}-{apks.APK_NAME}"
        self._write_apk(apk)
        return apk

    def _write_apk(self, apk):
        with ZipFile(apk, "w") as archive:
            archive.writestr("AndroidManifest.xml", b"manifest")
            archive.writestr("lib/arm64-v8a/libexample.so", b"library")

    def _fake_build_tools(self):
        tools = self.sdk / "build-tools" / "36.0.0"
        tools.mkdir(parents=True)
        (tools / "aapt").touch()
        (tools / "apksigner").touch()
        return tools

    def _badging(self, number):
        return f"package: name='{apks.PACKAGE}' versionCode='{number}'\napplication-debuggable\n"


if __name__ == "__main__":
    unittest.main()
