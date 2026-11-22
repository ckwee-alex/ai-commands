from datetime import datetime, timedelta, timezone

from staging_builds import OTA_HOST, PublishedBuild


def published(number, artifact_id, *, expired=False, original_run_id=None):
    now = datetime.now(timezone.utc)
    run_id = artifact_id + 1000
    return PublishedBuild(
        number, artifact_id, run_id, original_run_id or run_id,
        f"https://{OTA_HOST}/install.html", now + timedelta(hours=-1 if expired else 1),
    )


def emulator(serial, name):
    return {"id": serial, "name": name, "state": "booted", "backend": "android"}
