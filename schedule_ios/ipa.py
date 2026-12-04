"""Package a complete, separately built iOS .app without a predecessor IPA."""

import contextlib
import hashlib
import os
from pathlib import Path, PurePosixPath
import plistlib
import re
import stat
import struct
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ARM64 = 0x0100000C
IOS = 2
MINIMUM_METADATA = 32
MAX_COMMAND_BYTES = 4 * 1024 * 1024


class PackageError(ValueError):
    pass


def ios_macho(stream, expected_type: int) -> list[str]:
    """Accept a thin arm64 executable/dylib with an iOS device load command."""
    header = stream.read(MINIMUM_METADATA)
    if len(header) != MINIMUM_METADATA:
        raise PackageError("Truncated Mach-O header")
    magic, cpu, _, filetype, count, command_bytes, _, _ = struct.unpack("<8I", header)
    if magic != 0xFEEDFACF or cpu != ARM64 or filetype != expected_type:
        raise PackageError("Expected a thin ARM64 iOS device Mach-O")
    if not 0 < command_bytes <= MAX_COMMAND_BYTES or count > command_bytes // 8:
        raise PackageError("Invalid Mach-O load command header")
    commands = stream.read(command_bytes)
    if len(commands) != command_bytes:
        raise PackageError("Truncated Mach-O load commands")
    offset = 0
    ios = False
    dependencies = []
    for _ in range(count):
        if offset + 8 > len(commands):
            raise PackageError("Truncated Mach-O load command")
        cmd, size = struct.unpack_from("<II", commands, offset)
        if size < 8 or size % 8 or offset + size > len(commands):
            raise PackageError("Invalid Mach-O load command size")
        if cmd == 0x32 and size >= 24:
            ios |= struct.unpack_from("<I", commands, offset + 8)[0] == IOS
        if cmd in (0xC, 0x80000018, 0x8000001F, 0x20, 0x80000023):
            if size < 24:
                raise PackageError("Invalid Mach-O dylib load command")
            start = struct.unpack_from("<I", commands, offset + 8)[0]
            if not 24 <= start < size:
                raise PackageError("Invalid Mach-O dylib install-name offset")
            name = commands[offset + start:offset + size]
            value, separator, _ = name.partition(b"\0")
            if not value or not separator:
                raise PackageError("Invalid Mach-O dylib install name")
            dependencies.append(value.decode("utf-8"))
        offset += size
    if offset != command_bytes or not ios:
        raise PackageError("Mach-O is missing an iOS device LC_BUILD_VERSION")
    return dependencies


def binary_name(metadata: dict) -> str:
    if not isinstance(metadata, dict):
        raise PackageError("Invalid property list")
    name = metadata.get("CFBundleExecutable")
    if (not isinstance(name, str) or name in ("", ".", "..") or
            any(c in name for c in "/\\:\0")):
        raise PackageError("Invalid CFBundleExecutable")
    return name


def bundle_id(metadata: dict) -> str:
    if not isinstance(metadata, dict):
        raise PackageError("Invalid app property list")
    ident = metadata.get("CFBundleIdentifier")
    if not isinstance(ident, str) or not re.fullmatch(r"[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+", ident):
        raise PackageError("Invalid CFBundleIdentifier")
    if not all(isinstance(metadata.get(k), str) and metadata[k] for k in
               ("CFBundleVersion", "CFBundleShortVersionString", "MinimumOSVersion")):
        raise PackageError("Required app version or deployment metadata is missing")
    if metadata.get("CFBundlePackageType") != "APPL" or "iPhoneOS" not in metadata.get("CFBundleSupportedPlatforms", []):
        raise PackageError("Expected an iPhoneOS app bundle")
    return ident


def relative_member(name: str) -> PurePosixPath:
    path = PurePosixPath(name)
    if (path.is_absolute() or not path.parts or ".." in path.parts or
            any(c in name for c in "\\:\0") or path.as_posix() != name or
            any(p.casefold() == "gamedata" for p in path.parts)):
        raise PackageError(f"Invalid IPA member: {name}")
    return path


def package(app: Path, output: Path) -> dict:
    app = app.resolve(strict=True)
    output = output.absolute()
    if not app.is_dir() or app.suffix != ".app" or output.suffix.lower() != ".ipa":
        raise PackageError("Expected a complete .app directory and a new .ipa output")
    if not output.parent.is_dir() or output.parent.resolve().is_relative_to(app):
        raise PackageError("Select an existing output directory outside the .app")
    if output.exists() or output.is_symlink():
        raise PackageError("The output already exists")

    paths = sorted(app.rglob("*"))
    if any(p.is_symlink() or (not p.is_file() and not p.is_dir()) for p in paths):
        raise PackageError("Use a flat iOS app bundle without symbolic links or special files")
    files = [p for p in paths if p.is_file()]
    info = plistlib.loads((app / "Info.plist").read_bytes())
    executables = {app / binary_name(info)}
    for framework in (p for p in paths if p.is_dir() and p.suffix == ".framework"):
        meta = plistlib.loads((framework / "Info.plist").read_bytes())
        executables.add(framework / binary_name(meta))
    executables.update(p for p in files if p.suffix == ".dylib")

    descriptor, name = tempfile.mkstemp(prefix=".schedule-ios-", suffix=".ipa.tmp", dir=output.parent)
    os.close(descriptor)
    temporary = Path(name)
    try:
        with ZipFile(temporary, "w", compression=ZIP_DEFLATED, compresslevel=6) as archive:
            for path in files:
                member = f"Payload/{app.name}/{path.relative_to(app).as_posix()}"
                relative_member(member)
                mode = 0o755 if path in executables or path.stat().st_mode & stat.S_IXUSR else 0o644
                entry = ZipInfo(member)
                entry.create_system = 3
                entry.external_attr = (stat.S_IFREG | mode) << 16
                entry.compress_type = ZIP_DEFLATED
                with path.open("rb") as source, archive.open(entry, "w", force_zip64=True) as target:
                    while block := source.read(1024 * 1024):
                        target.write(block)
        result = verify(temporary)
        if os.name == "nt":
            temporary.rename(output)  # Windows rename refuses an existing destination.
        else:
            os.link(temporary, output)
        return result
    finally:
        with contextlib.suppress(FileNotFoundError):
            temporary.unlink()


def verify(path: Path) -> dict:
    with ZipFile(path) as archive:
        files = {}
        seen = set()
        roots = set()
        for item in archive.infolist():
            member = relative_member(item.filename.rstrip("/") if item.is_dir() else item.filename)
            if member.as_posix().casefold() in seen or stat.S_ISLNK(item.external_attr >> 16):
                raise PackageError("IPA contains duplicate paths or symbolic links")
            seen.add(member.as_posix().casefold())
            if len(member.parts) < 2 or member.parts[0] != "Payload" or not member.parts[1].endswith(".app"):
                raise PackageError("IPA must contain exactly one Payload app")
            roots.add("/".join(member.parts[:2]))
            if not item.is_dir():
                files[item.filename] = item
        if len(roots) != 1:
            raise PackageError("IPA must contain exactly one Payload app")
        root = roots.pop()
        metadata = plistlib.loads(archive.read(f"{root}/Info.plist"))
        ident = bundle_id(metadata)
        main = f"{root}/{binary_name(metadata)}"
        binaries = {main: 2}
        for name in files:
            if name.endswith(".dylib"):
                binaries[name] = 6
            if name.endswith(".framework/Info.plist"):
                framework = name.rsplit("/", 1)[0]
                binaries[f"{framework}/{binary_name(plistlib.loads(archive.read(name)))}"] = 6
        dependencies = {}
        for binary, kind in sorted(binaries.items()):
            if binary not in files or not (files[binary].external_attr >> 16) & stat.S_IXUSR:
                raise PackageError("Missing executable entry or executable permission")
            with archive.open(binary) as stream:
                dependencies[binary] = ios_macho(stream, kind)
        if (bad := archive.testzip()) is not None:
            raise PackageError(f"IPA member CRC failed: {bad}")
    with path.open("rb") as stream:
        checksum = hashlib.file_digest(stream, "sha256").hexdigest()
    return {"bundle_id": ident, "entries": len(files), "arm64_binaries": len(binaries),
            "bytes": path.stat().st_size, "sha256": checksum, "load_dependencies": dependencies}
