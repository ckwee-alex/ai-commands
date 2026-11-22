"""Run commands and download files for the staging launcher."""

import subprocess
from pathlib import Path


PACKAGE = "com.moneylion.beta"
CORPORATE_CA_BUNDLE = Path("/usr/local/gen-certs/gen-ca-bundle.crt")


class LauncherError(Exception):
    """Report an error that the user can act on."""


def run(command, *, cwd=None, timeout=60):
    return subprocess.run(
        command, cwd=cwd, timeout=timeout, check=True, capture_output=True, text=True
    ).stdout


def download(url, path, *, timeout):
    command = [
        "curl", "--fail", "--silent", "--location", "--proto", "=https",
        "--proto-redir", "=https", "--connect-timeout", "15", "--max-time",
        str(timeout), "--retry", "2", "--retry-max-time", "60", "--output",
        path, "--write-out", "%{http_code}",
    ]
    result = subprocess.run([*command, url], capture_output=True, text=True)
    if result.returncode == 60 and CORPORATE_CA_BUNDLE.is_file():
        result = subprocess.run(
            [*command, "--cacert", CORPORATE_CA_BUNDLE, url], capture_output=True, text=True
        )
    if result.returncode:
        # Keep signed URLs out of error messages.
        status = result.stdout.strip()
        if status.isdigit() and status != "000":
            detail = f"HTTP {status}"
        else:
            detail = f"curl exit {result.returncode}"
        raise LauncherError(f"Download of {path.name} failed ({detail}).")
