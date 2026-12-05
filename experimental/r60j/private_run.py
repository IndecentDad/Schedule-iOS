"""Transfer one original fixture through expiring private object URLs."""

from datetime import datetime, timedelta, timezone
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, unquote, urlsplit

from build_pair import ARCHIVE_NAME, ARCHIVE_SHA256, digest

EXPORT_NAME = "R60j-OriginalExport.zip"
EXPORT_SHA256 = "ce99e3038782905408d139c7e3ffae582769651da2241685e6edb90d1365d652"
RESULTS_NAME = "R60j-private-results.tar.gz"
INPUTS = {
    "R60J_EXPORT_GET": (EXPORT_NAME, 117_148_719, EXPORT_SHA256),
    "R60J_ARCHIVE_GET": (ARCHIVE_NAME, 20_398_648, ARCHIVE_SHA256),
}
SECRET_NAMES = (*INPUTS, "R60J_RESULTS_PUT")


class TransferError(ValueError):
    """A failure message that contains no URL or credential."""


def signed_url(secret_name, filename):
    value = os.environ.get(secret_name, "")
    if not value or re.search(r'[^!-~]|["\\]', value):
        raise TransferError(f"{secret_name} must be a signed HTTPS object URL.")
    parsed = urlsplit(value)
    host = parsed.hostname or ""
    if (parsed.scheme != "https" or parsed.port not in {443, None} or parsed.username or parsed.password
            or parsed.fragment or not re.fullmatch(r"(?:[a-z0-9.-]+\.r2\.cloudflarestorage\.com|"
                                                   r"(?:[a-z0-9-]+\.)*s3[.a-z0-9-]*\.amazonaws\.com)", host)
            or PurePosixPath(unquote(parsed.path)).name != filename):
        raise TransferError(f"{secret_name} does not name the expected private object.")
    query = parse_qs(parsed.query)
    if (query.get("X-Amz-Algorithm") != ["AWS4-HMAC-SHA256"]
            or not re.fullmatch(r"[0-9a-f]{64}", query.get("X-Amz-Signature", [""])[0])):
        raise TransferError(f"{secret_name} needs an AWS Signature V4 URL.")
    try:
        start = datetime.strptime(query["X-Amz-Date"][0], "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
        duration = int(query["X-Amz-Expires"][0])
        expire = start + timedelta(seconds=duration)
        remaining = (expire - datetime.now(timezone.utc)).total_seconds()
    except (KeyError, ValueError, OverflowError):
        raise TransferError(f"{secret_name} has an invalid expiration.") from None
    if not 0 < duration <= 7200 or remaining < 60:
        raise TransferError(f"{secret_name} is expired or exceeds the two-hour transfer window.")
    return value


def transfer(url, path, size=None):
    # Keep signed URLs off both the process command line and GitHub logs.
    arguments = ["curl", "-q", "--config", "-", "--proto", "=https", "--silent",
                 "--max-time", "180", "--write-out", "%{http_code}"]
    if size is None:
        arguments += ["--upload-file", str(path), "--output", os.devnull]
    else:
        arguments += ["--max-filesize", str(size), "--output", str(path)]
    result = subprocess.run(arguments, input=f'url = "{url}"\n', text=True,
                            capture_output=True, timeout=185)
    status = result.stdout if re.fullmatch(r"\d{3}", result.stdout) else "unknown"
    if result.returncode or status not in ({"200", "201", "204"} if size is None else {"200"}):
        raise TransferError(f"Private transfer failed for {path.name} (HTTP {status}, curl {result.returncode}).")


def main():
    fetch = {key: signed_url(key, name) for key, (name, _size, _hash) in INPUTS.items()}
    put = signed_url("R60J_RESULTS_PUT", RESULTS_NAME)
    work_env = {key: value for key, value in os.environ.items() if key not in SECRET_NAMES}
    os.umask(0o077)
    with TemporaryDirectory(prefix="r60j-", dir=os.environ.get("RUNNER_TEMP")) as folder:
        root = Path(folder)
        for key, (name, size, sha) in INPUTS.items():
            file = root / name
            transfer(fetch[key], file, size)
            if file.stat().st_size != size or digest(file) != sha:
                raise TransferError(f"Pinned size or digest verification failed for {name}.")

        work = root / "Build"
        log = root / "validation.log"
        with log.open("w") as stream:
            command = [sys.executable, str(Path(__file__).with_name("build_pair.py")),
                       str(root / EXPORT_NAME), str(root / ARCHIVE_NAME), str(work)]
            try:
                result = subprocess.run(command, stdout=stream, stderr=subprocess.STDOUT,
                                        env=work_env, timeout=730)
                passed = result.returncode == 0
            except subprocess.TimeoutExpired:
                print("R60j native build exceeded 730 seconds.", file=stream)
                passed = False

        results = root / RESULTS_NAME
        with tarfile.open(results, "w:gz", compresslevel=1) as bundle:
            bundle.add(log, arcname=log.name)
            if (work / "Evidence").is_dir():
                bundle.add(work / "Evidence", arcname="Evidence")
            if passed:
                bundle.add(work / "Candidates", arcname="Candidates")
        transfer(put, results)
        print("R60j verification passed. Results sent privately." if passed else
              "R60j verification failed. Diagnostics sent privately.")
        return 0 if passed else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except TransferError as error:
        print(str(error), file=sys.stderr)
        raise SystemExit(1)
    except (OSError, ValueError, subprocess.SubprocessError):
        print("R60j failed during private transfer or local workspace handling.", file=sys.stderr)
        raise SystemExit(1)
