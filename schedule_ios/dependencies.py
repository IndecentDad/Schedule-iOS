"""Locate a pinned Unity install and acquire verified vendor download files."""

from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
from http.client import IncompleteRead
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

CHUNK = 1024 * 1024
DIGEST = re.compile(r"[0-9a-f]{64}")


def checksum(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


@dataclass(frozen=True)
class Artifact:
    id: str
    url: str
    sha256: str
    bytes: int
    installed_bytes: int

    def __post_init__(self):
        url = urlsplit(self.url)
        if (url.scheme != "https" or url.netloc != "download.unity3d.com"
                or not DIGEST.fullmatch(self.sha256)
                or not re.fullmatch(r"[a-z0-9-]+", self.id)
                or type(self.bytes) is not int or self.bytes <= 0
                or type(self.installed_bytes) is not int or self.installed_bytes <= 0):
            raise ValueError("Invalid pinned Unity download record")


def read_manifest(path: Path) -> tuple[dict, list[Artifact]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if data["schema"] != 1 or data["platform"] != "windows-x64":
        raise ValueError("Unsupported dependency manifest")
    artifacts = [Artifact(**row) for row in data["artifacts"]]
    if {row.id for row in artifacts} != {"unity-editor", "unity-ios"} or len(artifacts) != 2:
        raise ValueError("Expected pinned Unity editor and iOS module")
    return data["unity"], artifacts


def editor_version(exe: Path) -> str:
    env = {**os.environ, "SCHEDULE_IOS_UNITY_EXE": str(exe)}
    try:
        return subprocess.check_output(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
             "(Get-Item -LiteralPath $env:SCHEDULE_IOS_UNITY_EXE).VersionInfo.ProductVersion"],
            env=env, text=True, timeout=15, stderr=subprocess.DEVNULL,
        ).strip()
    except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
        raise ValueError("Unable to read Unity executable version metadata") from error


def find_unity(pin: dict, root: Path, explicit: Path | None) -> tuple[Path | None, bool]:
    if sys.platform != "win32":
        return None, False
    candidates = [explicit] if explicit else [
        root / "Dependencies" / "Unity" / pin["version"] / "Editor" / "Unity.exe",
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")) /
        "Unity" / "Hub" / "Editor" / pin["version"] / "Editor" / "Unity.exe",
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")) /
        "Unity" / "Editor" / "Unity.exe",
    ]
    fallback = None
    for candidate in candidates:
        exe = candidate.resolve()
        editor = exe.parent
        if not exe.is_file() or editor_version(exe) != pin["product_version"]:
            continue
        marker, sha = pin["core_marker"]
        core = editor / marker
        if not core.is_file() or checksum(core) != sha:
            continue
        if all((editor / name).is_file() and checksum(editor / name) == digest
               for name, digest in pin["ios_markers"].items()):
            return exe, True
        fallback = exe
    return fallback, False


class UnityRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urlsplit(newurl)
        if target.scheme != "https" or target.netloc != "download.unity3d.com":
            raise ValueError("Unity download attempted an unapproved redirect")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download_request(request: Request):
    return build_opener(UnityRedirects()).open(request, timeout=30)


def cache_path(root: Path) -> Path:
    return root.resolve() / "Cache" / "UnityDownloads"


def ensure_cache(root: Path) -> Path:
    cache = cache_path(root)
    if cache.resolve() != cache:
        raise ValueError("Dependency cache must be inside the portable directory")
    cache.mkdir(parents=True, exist_ok=True)
    return cache


@contextmanager
def cache_lock(cache: Path):
    lock = cache / ".lock"
    if lock.is_symlink():
        raise ValueError("Invalid dependency cache lock path")
    with lock.open("a+b") as stream:
        stream.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            try:
                yield
            finally:
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            try:
                yield
            finally:
                fcntl.flock(stream, fcntl.LOCK_UN)


def paths(cache: Path, item: Artifact) -> tuple[Path, Path]:
    complete = cache / (item.sha256 + ".exe")
    partial = cache / (item.sha256 + ".partial")
    for path in (complete, partial):
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise ValueError("Invalid Unity download cache entry")
    return complete, partial


def valid(path: Path, item: Artifact) -> bool:
    return path.is_file() and path.stat().st_size == item.bytes and checksum(path) == item.sha256


def download(cache: Path, item: Artifact, opener=download_request) -> Path:
    complete, partial = paths(cache, item)
    if valid(complete, item):
        return complete
    offset = partial.stat().st_size if partial.exists() else 0
    if offset == item.bytes and valid(partial, item):
        partial.replace(complete)
        return complete
    if offset >= item.bytes:
        partial.unlink()
        offset = 0
    headers = {"Accept-Encoding": "identity"}
    if offset:
        headers["Range"] = f"bytes={offset}-"
    with opener(Request(item.url, headers=headers)) as response:
        if response.status == 200:
            offset = 0
        elif (not offset or response.status != 206 or response.headers.get("Content-Range") !=
              f"bytes {offset}-{item.bytes - 1}/{item.bytes}"):
            raise ValueError(f"Invalid response range for {item.id}")
        if shutil.disk_usage(cache).free < item.bytes - offset:
            raise ValueError(f"Insufficient disk space to download {item.id}")
        if response.headers.get("Content-Encoding", "identity").lower() != "identity":
            raise ValueError(f"Unexpected download encoding for {item.id}")
        with partial.open("ab" if offset else "wb") as stream:
            interrupted = False
            while offset < item.bytes:
                try:
                    block = response.read(CHUNK)
                except IncompleteRead as error:
                    block = error.partial
                    interrupted = True
                if not block:
                    break
                offset += len(block)
                if offset > item.bytes:
                    raise ValueError(f"Download exceeds pinned length for {item.id}")
                stream.write(block)
                if interrupted:
                    break
            if offset == item.bytes and not interrupted and response.read(1):
                raise ValueError(f"Download exceeds pinned length for {item.id}")
    if offset != item.bytes:
        raise ValueError(f"Interrupted {item.id} download. Retry to resume")
    if not valid(partial, item):
        partial.unlink()
        raise ValueError(f"SHA-256 mismatch for {item.id}")
    partial.replace(complete)
    return complete


def plan(root: Path, pin: dict, artifacts: list[Artifact], editor: Path | None) -> dict:
    unity, has_ios = find_unity(pin, root, editor)
    needed = {"unity-editor", "unity-ios"} if unity is None else set() if has_ios else {"unity-ios"}
    cache = cache_path(root)
    if cache.resolve() != cache:
        raise ValueError("Dependency cache must be inside the portable directory")
    rows = []
    for item in artifacts:
        complete, partial = paths(cache, item)
        required = item.id in needed
        cached = required and valid(complete, item)
        available = partial.stat().st_size if partial.exists() else 0
        staged = 0
        if required and not cached:
            if available == item.bytes and valid(partial, item):
                staged = item.bytes
            elif available < item.bytes:
                staged = available
        rows.append({"id": item.id, "needed": required, "cached": cached,
                     "download_bytes": item.bytes if required and not cached else 0,
                     "resumable_bytes": staged,
                     "estimated_install_bytes": item.installed_bytes if required else 0})
    check_path = root.resolve()
    while not check_path.exists():
        check_path = check_path.parent
    return {"unity_version": pin["version"], "unity_editor": str(unity) if unity else None,
            "ios_support": has_ios, "artifacts": rows, "available_bytes": shutil.disk_usage(check_path).free,
            "download_bytes": sum(row["download_bytes"] - row["resumable_bytes"] for row in rows),
            "estimated_install_bytes": sum(row["estimated_install_bytes"] for row in rows)}


def prune(cache: Path, artifacts: list[Artifact]) -> list[str]:
    protected = {item.sha256 for item in artifacts}
    removed = []
    for entry in sorted(cache.iterdir()):
        digest, _, suffix = entry.name.partition(".")
        if (DIGEST.fullmatch(digest) and suffix in {"exe", "partial"} and digest not in protected
                and entry.is_file() and not entry.is_symlink()):
            entry.unlink()
            removed.append(entry.name)
    return removed


def check_publisher(installer: Path) -> None:
    env = {**os.environ, "SCHEDULE_IOS_UNITY_INSTALLER": str(installer)}
    result = subprocess.check_output(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
         "$s=Get-AuthenticodeSignature -LiteralPath $env:SCHEDULE_IOS_UNITY_INSTALLER; "
         "if ($s.Status -ne 'Valid') { exit 1 }; "
         "$s.SignerCertificate.GetNameInfo('SimpleName', $false)"],
        env=env, text=True, timeout=90,
    ).strip()
    if result != "Unity Technologies SF":
        raise ValueError("The installer signature is not from the pinned Unity publisher")


def install_portable(root: Path, cache: Path, pin: dict, artifacts: list[Artifact],
                     explicit: Path | None) -> None:
    if sys.platform != "win32":
        raise ValueError("The Windows Unity installer requires Windows")
    target = root.resolve() / "Dependencies" / "Unity" / pin["version"]
    expected = target / "Editor" / "Unity.exe"
    unity, has_ios = find_unity(pin, root, explicit)
    if has_ios:
        return
    if target.resolve() != target:
        raise ValueError("Unity install directory must stay inside the portable directory")
    if explicit is not None and explicit.resolve() != expected:
        raise ValueError("Use Unity's installer to add the iOS module to an external Editor")
    current, _ = find_unity(pin, root, expected)
    if current is None and target.exists() and (not target.is_dir() or any(target.iterdir())):
        raise ValueError("The portable Unity target contains an unverified installation")
    selected = plan(root, pin, artifacts, expected)
    if selected["available_bytes"] < selected["download_bytes"] + selected["estimated_install_bytes"]:
        raise ValueError("Insufficient disk space for the Unity installers and selected modules")
    target.parent.mkdir(parents=True, exist_ok=True)
    wanted = {"unity-ios"} if current is not None else {"unity-editor", "unity-ios"}
    for item in sorted(artifacts, key=lambda entry: entry.id):
        if item.id not in wanted:
            continue
        print(f"Preparing {item.id}", file=sys.stderr, flush=True)
        installer = download(cache, item)
        try:
            check_publisher(installer)
            # The NSIS /D option consumes the remainder of the command line.
            command = subprocess.list2cmdline([str(installer), "/S"]) + " /D=" + str(target)
            subprocess.run(command, executable=str(installer), cwd=cache, check=True)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
            raise ValueError(f"{item.id} signature check or installation failed. Cached files are retained.") from error
        except OSError as error:
            if getattr(error, "winerror", None) == 740:
                raise ValueError("Unity requires elevation for installation on this machine") from error
            raise
        installed, ios = find_unity(pin, root, expected)
        if installed is None or (item.id == "unity-ios" and not ios):
            raise ValueError(f"{item.id} installation could not be verified. Cached files are retained.")
