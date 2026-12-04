"""Send only a coarse pass/fail status to a public Actions log."""

import os
import re
from pathlib import Path
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from build_pair import ARCHIVE_NAME, ARCHIVE_SHA256, digest


EXPORT_SHA256 = "ce99e3038782905408d139c7e3ffae582769651da2241685e6edb90d1365d652"
SECRET_KEYS = ("R60J_RELAY_URL", "R60J_RELAY_TOKEN")


def relay_address():
    raw_url, token = (os.environ.get(key, "") for key in SECRET_KEYS)
    url = urlsplit(raw_url)
    if (url.scheme != "https" or not url.hostname or not re.fullmatch(r"(?:[a-z0-9-]+\.)+ts\.net", url.hostname)
            or url.username or url.password or url.path not in {"", "/"} or url.query
            or url.fragment or url.port not in {None, 443}
            or not re.fullmatch(r"[a-f0-9]{64}", token)):
        raise ValueError("Expected a tailnet HTTPS service and scoped relay token")
    return f"https://{url.hostname}", token


def transfer(url, token, path, upload=False):
    # Pass credentials on stdin. Do not follow redirects or print server responses.
    setting = f'url = "{url}"\nheader = "Authorization: Bearer {token}"\n'
    command = ["curl", "-q", "--config", "-", "--proto", "=https", "--max-time", "150",
               "--silent", "--fail", "--write-out", "%{http_code}"]
    command += ["--upload-file", str(path), "--output", os.devnull] if upload else [
        "--output", str(path)]
    result = subprocess.run(command, input=setting, text=True, capture_output=True, timeout=155)
    return result.returncode == 0 and result.stdout in ({"201"} if upload else {"200"})


def main():
    try:
        url, token = relay_address()
    except ValueError:
        print("R60j private transfer is not configured.", file=sys.stderr)
        return 1
    work_env = {key: value for key, value in os.environ.items() if not (
        key in SECRET_KEYS or key.startswith("ACTIONS_ID_TOKEN_"))}
    os.umask(0o077)
    with TemporaryDirectory(prefix="r60j-", dir=os.environ.get("RUNNER_TEMP")) as folder:
        root = Path(folder)
        export = root / "OriginalExport.zip"
        archive = root / ARCHIVE_NAME
        if not (transfer(url + "/R60j-OriginalExport.zip", token, export) and digest(export) == EXPORT_SHA256
                and transfer(url + "/" + ARCHIVE_NAME, token, archive) and digest(archive) == ARCHIVE_SHA256):
            print("R60j private input retrieval or integrity verification failed.", file=sys.stderr)
            return 1

        work = root / "Build"
        log = root / "validation.log"
        with log.open("w") as stream:
            command = [sys.executable, str(Path(__file__).with_name("build_pair.py")),
                       str(export), str(archive), str(work)]
            try:
                result = subprocess.run(command, stdout=stream, stderr=subprocess.STDOUT,
                                        env=work_env, timeout=730)
                passed = result.returncode == 0
            except subprocess.TimeoutExpired:
                print("R60j native build exceeded 730 seconds.", file=stream)
                passed = False

        results = root / "R60j-private-results.tar.gz"
        with tarfile.open(results, "w:gz", compresslevel=1) as bundle:
            bundle.add(log, arcname=log.name)
            if (work / "Evidence").is_dir():
                bundle.add(work / "Evidence", arcname="Evidence")
            if passed:
                bundle.add(work / "Candidates", arcname="Candidates")
        if not transfer(url + "/R60j-private-results.tar.gz", token, results, upload=True):
            print("R60j result upload failed. Public retention was disabled.", file=sys.stderr)
            return 1
        print("R60j verification passed. Results sent privately." if passed else
              "R60j verification failed. Diagnostics sent privately.")
        return 0 if passed else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, subprocess.SubprocessError):
        print("R60j failed during private transfer or local workspace handling.", file=sys.stderr)
        raise SystemExit(1)
