"""Pinned, portable acquisition of the Windows Zig compiler used by R60i."""

from dataclasses import dataclass
import hashlib
import json
from http.client import IncompleteRead
import os
from pathlib import Path, PurePosixPath
import shutil
import subprocess
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zipfile import ZipFile


_MANIFEST = json.loads((Path(__file__).resolve().parent.parent / "native-tools.json").read_text(encoding="utf-8"))
if _MANIFEST.get("schema") != 1 or _MANIFEST.get("platform") != "windows-x64":
    raise ValueError("Unsupported native tool manifest")
_ZIG = _MANIFEST["tools"]["zig"]
VERSION = _ZIG["version"]
URL = _ZIG["url"]
SHA256 = _ZIG["sha256"]
DOWNLOAD_BYTES = _ZIG["download_bytes"]
ARCHIVE = URL.rsplit("/", 1)[-1]
DIRECTORY = ARCHIVE.removesuffix(".zip")
CHUNK = 1024 * 1024


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


class ZigRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urlsplit(newurl)
        if target.scheme != "https" or target.netloc != "ziglang.org":
            raise ValueError("Zig download attempted an unapproved redirect")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _paths(root: Path) -> tuple[Path, Path, Path]:
    root = root.resolve()
    cache = root / "Cache" / "Tools"
    install = root / "Dependencies" / "Zig" / VERSION
    archive, partial = cache / (SHA256 + ".zip"), cache / (SHA256 + ".partial")
    for path in (cache, install, archive, partial):
        if path.is_symlink():
            raise ValueError("Zig dependency paths must not be symbolic links")
    return install, archive, partial


def _download(partial: Path, complete: Path) -> Path:
    partial.parent.mkdir(parents=True, exist_ok=True)
    if complete.is_file() and complete.stat().st_size == DOWNLOAD_BYTES and digest(complete) == SHA256:
        return complete
    offset = partial.stat().st_size if partial.exists() else 0
    if offset >= DOWNLOAD_BYTES:
        partial.unlink()
        offset = 0
    headers = {"Accept-Encoding": "identity"}
    if offset:
        headers["Range"] = f"bytes={offset}-"
    opener = build_opener(ZigRedirects())
    with opener.open(Request(URL, headers=headers), timeout=30) as response:
        if response.status == 200:
            offset = 0
        elif (not offset or response.status != 206 or response.headers.get("Content-Range") !=
              f"bytes {offset}-{DOWNLOAD_BYTES - 1}/{DOWNLOAD_BYTES}"):
            raise ValueError("Invalid range response for Zig download")
        if response.headers.get("Content-Encoding", "identity").lower() != "identity":
            raise ValueError("Unexpected Zig download encoding")
        if shutil.disk_usage(partial.parent).free < DOWNLOAD_BYTES - offset:
            raise ValueError("Insufficient disk space for Zig download")
        with partial.open("ab" if offset else "wb") as stream:
            interrupted = False
            while offset < DOWNLOAD_BYTES:
                try:
                    block = response.read(CHUNK)
                except IncompleteRead as error:
                    block, interrupted = error.partial, True
                if not block:
                    break
                offset += len(block)
                if offset > DOWNLOAD_BYTES:
                    raise ValueError("Zig download exceeds its pinned length")
                stream.write(block)
                if interrupted:
                    break
            if offset == DOWNLOAD_BYTES and not interrupted and response.read(1):
                raise ValueError("Zig download exceeds its pinned length")
    if offset != DOWNLOAD_BYTES:
        raise ValueError("Zig download interrupted; run again to resume")
    if digest(partial) != SHA256:
        partial.unlink()
        raise ValueError("Zig SHA-256 mismatch")
    partial.replace(complete)
    return complete


def _safe_extract(archive: Path, install: Path) -> None:
    install.parent.mkdir(parents=True, exist_ok=True)
    if install.exists():
        raise ValueError("A Zig folder already exists but is not a verified managed installation")
    staging = install.with_name(install.name + ".installing")
    if staging.exists():
        shutil.rmtree(staging)
    prefix = DIRECTORY + "/"
    with ZipFile(archive) as bundle:
        for item in bundle.infolist():
            name = item.filename.replace("\\", "/")
            relative = PurePosixPath(name)
            if (relative.is_absolute() or ".." in relative.parts or not name.startswith(prefix)):
                raise ValueError("Unexpected path in pinned Zig archive")
            mode = item.external_attr >> 16
            if mode & 0o170000 == 0o120000:
                raise ValueError("Symbolic links are not accepted in the Zig archive")
        bundle.extractall(staging)
    extracted = staging / DIRECTORY
    if not (extracted / "zig.exe").is_file() or not (
            extracted / "lib" / "libc" / "include" / "any-darwin-any" / "string.h").is_file():
        shutil.rmtree(staging)
        raise ValueError("Pinned Zig archive is missing its compiler or iOS target headers")
    extracted.replace(install)
    shutil.rmtree(staging)


def ensure_zig(root: Path, selected: Path | None = None) -> tuple[Path, dict]:
    if os.name != "nt":
        raise ValueError("The native archive stage runs on Windows x64")
    if selected is not None:
        exe = selected.resolve()
        if not exe.is_file():
            raise ValueError("Selected zig.exe does not exist")
        version = subprocess.check_output([str(exe), "version"], text=True, timeout=30).strip()
        if version != VERSION:
            raise ValueError(f"Zig {VERSION} is required; selected compiler reports {version}")
        lib = exe.parent / "lib"
        if not (lib / "libc" / "include" / "any-darwin-any" / "string.h").is_file():
            raise ValueError("Selected Zig distribution is missing the pinned Darwin headers")
        return exe, {"source": "selected", "version": version}

    install, archive, partial = _paths(root)
    exe = install / "zig.exe"
    if install.exists() and not exe.is_file():
        raise ValueError("Portable Zig directory exists but is not a verified managed installation")
    if exe.is_file() and (install / "lib/libc/include/any-darwin-any/string.h").is_file():
        version = subprocess.check_output([str(exe), "version"], text=True, timeout=30).strip()
        if version == VERSION:
            return exe, {"source": "portable-cache", "version": version}
    if install.exists():
        raise ValueError("Portable Zig installation does not match the pinned version and headers")
    complete = _download(partial, archive)
    _safe_extract(complete, install)
    exe = install / "zig.exe"
    version = subprocess.check_output([str(exe), "version"], text=True, timeout=30).strip()
    if version != VERSION:
        raise ValueError("Downloaded Zig compiler version does not match its pin")
    return exe, {"source": "downloaded", "version": version,
                 "download_bytes": DOWNLOAD_BYTES, "sha256": SHA256}
