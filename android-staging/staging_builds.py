"""Find published Android staging builds and their OTA links."""

import json
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from io import BytesIO
from itertools import count
from urllib.parse import urlsplit
from zipfile import ZipFile

from staging_common import LauncherError, run


REPO = "MoneyLion/mobile-app"
BRANCH = "master"
ARTIFACT = "ota-links-android-test"
TEST_WORKFLOW = "test.yml"
REFRESH_WORKFLOW = "regenerate-ota-link.yml"
OTA_HOST = "mobile-app-cicd-ota.moneylion.com"


@dataclass(frozen=True)
class PublishedBuild:
    number: int
    artifact_id: int | None
    run_id: int
    original_run_id: int
    install_url: str = field(repr=False)
    expires_at: datetime | None
    artifact_expires_at: datetime | None = None

    def has_live_link(self, now):
        return (
            self.expires_at is not None and self.expires_at > now
            and not self.apk_expired(now) and is_ota_url(self.install_url)
        )

    def apk_expired(self, now):
        return self.artifact_expires_at is not None and self.artifact_expires_at <= now

    def unavailable_download_help(self, now):
        if self.apk_expired(now):
            return f"APK retention expired for build {self.number}. Use a new Test build. {run_url(self.original_run_id)}"
        return f"Build {self.number} has no active download link. {refresh_link_help(self.original_run_id)}"


def published_build(build=None):
    for candidate in published_builds():
        if build is None or candidate.number == build:
            print(f"GitHub Actions run {run_url(candidate.run_id)}", flush=True)
            return candidate
    missing = "the latest build" if build is None else f"build {build}"
    raise LauncherError(
        f"GitHub has no recent Android staging debug details for {missing}. "
        f"Use --list-builds to see the local builds. {refresh_link_help()}"
    )


def published_builds():
    if not shutil.which("gh"):
        raise LauncherError("Install GitHub CLI (gh) and sign in to check for published builds.")
    now = datetime.now(timezone.utc)
    candidates = sorted(
        [*_original_builds(), *_regenerated_builds(now)],
        key=lambda candidate: (candidate.number, candidate.has_live_link(now), candidate.artifact_id), reverse=True,
    )
    builds = {}
    for build in candidates:
        builds.setdefault(build.number, build)
    published = list(builds.values())
    try:
        latest = _latest_publish_run(published[0].number if published else 0)
    except (OSError, subprocess.SubprocessError, KeyError, ValueError):
        if not published:
            raise
        print("Could not check GitHub for publishes newer than the OTA link details.", file=sys.stderr)
    else:
        if latest is not None:
            published.insert(0, latest)
    return published


def _latest_publish_run(after):
    page_size = 10
    for page in count(1):
        workflows = _github_json(
            f"actions/workflows/{TEST_WORKFLOW}/runs",
            "-f", f"branch={BRANCH}", "-F", f"per_page={page_size}", "-F", f"page={page}",
        )["workflow_runs"]
        for workflow in sorted(workflows, key=lambda entry: entry["run_number"], reverse=True):
            number, run_id = workflow["run_number"], workflow["id"]
            if number <= after:
                return None
            jobs = _github_entries(f"actions/runs/{run_id}/jobs", "jobs", "-f", "filter=all")
            if any(_published_android_debug(job) for job in jobs):
                return PublishedBuild(number, None, run_id, run_id, "", None)
        if len(workflows) < page_size:
            return None


def _published_android_debug(job):
    if job["name"] != "Test Android / Build Android":
        return False
    steps = {step["name"] for step in job.get("steps") or [] if step["conclusion"] == "success"}
    return {"Build Android debug staging app with Fastlane", "Publish OTA install link"} <= steps


def _original_builds():
    for artifact in _active_artifacts("actions/artifacts", "-f", f"name={ARTIFACT}"):
        workflow = artifact.get("workflow_run") or {}
        if workflow.get("head_branch") != BRANCH:
            continue
        build = _read_published_build(artifact, workflow["id"])
        if build is not None:
            yield build


def _regenerated_builds(now):
    # GitHub keeps the link details for one day. Include runs that started the day before.
    since = (now - timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
    runs = _github_entries(
        f"actions/workflows/{REFRESH_WORKFLOW}/runs", "workflow_runs",
        "-f", f"branch={BRANCH}", "-f", f"created=>={since}",
    )
    for workflow in runs:
        for artifact in _active_artifacts(f"actions/runs/{workflow['id']}/artifacts"):
            if not artifact["name"].startswith("ota-links-android-"):
                continue
            build = _read_published_build(artifact, workflow["id"])
            if build is None:
                continue
            original = _github_json(f"actions/runs/{build.original_run_id}")
            if (
                original["head_branch"] == BRANCH and original["path"] == f".github/workflows/{TEST_WORKFLOW}"
                and original["run_number"] == build.number
            ):
                yield build


def _active_artifacts(path, *filters):
    now = datetime.now(timezone.utc)
    for artifact in _github_entries(path, "artifacts", *filters):
        if not artifact["expired"] and datetime.fromisoformat(artifact["expires_at"]) > now:
            yield artifact


def _read_published_build(artifact, run_id):
    artifact_id = int(artifact["id"])
    result = subprocess.run(
        ["gh", "api", "--hostname", "github.com", f"repos/{REPO}/actions/artifacts/{artifact_id}/zip"],
        timeout=20, check=True, capture_output=True,
    )
    with ZipFile(BytesIO(result.stdout)) as bundle:
        metadata = json.loads(bundle.read("ota-links.json"))
    if (
        metadata.get("platform") != "android"
        or metadata.get("build_type") != "test"
        or metadata.get("include_debug") is not True
    ):
        return None
    if str(metadata.get("run_id")) != str(run_id):
        raise LauncherError(f"The Android build details do not match GitHub Actions run {run_id}.")
    number = str(metadata.get("build_number"))
    if not number.isdecimal() or int(number) < 1:
        return None
    expires_at = metadata.get("expires_at")
    artifact_expires_at = metadata.get("artifact_expires_at")
    return PublishedBuild(
        int(number), artifact_id, run_id, int(metadata.get("original_publish_run_id") or run_id),
        metadata.get("install_url") or "", datetime.fromisoformat(expires_at) if expires_at else None,
        datetime.fromisoformat(artifact_expires_at) if artifact_expires_at else None,
    )


def run_url(run_id):
    return f"https://github.com/{REPO}/actions/runs/{run_id}"


def refresh_link_help(run_id=None):
    source = run_url(run_id) if run_id else "the original Test run URL"
    return (
        f"If the APK is still stored, use {source} in Regenerate OTA install link. "
        f"https://github.com/{REPO}/actions/workflows/{REFRESH_WORKFLOW} "
        "If the APK expired, use a new Test build."
    )


def is_ota_url(url):
    parsed = urlsplit(url)
    return parsed.scheme == "https" and parsed.netloc == OTA_HOST


def _github_entries(path, key, *filters):
    pages = _github_json(path, "--paginate", "--slurp", "-F", "per_page=100", *filters)
    return (entry for page in pages for entry in page[key])


def _github_json(path, *args):
    return json.loads(run([
        "gh", "api", "--hostname", "github.com", "--method", "GET", f"repos/{REPO}/{path}", *args,
    ], timeout=20))
