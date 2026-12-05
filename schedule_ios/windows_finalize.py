"""Package a local unsigned ARM64 app with an ad hoc SideStore signing request."""

from pathlib import Path
import plistlib
import re
import shutil
import stat
import tempfile
from zipfile import ZipFile

from .ipa import package, relative_member
from .macho_sign import sign

MEMORY_KEY = "com.apple.developer.kernel.increased-memory-limit"


def finalize(source: Path, output: Path, revision: str | None = None,
             version: str | None = None) -> dict:
    if output.exists() or output.suffix.lower() != ".ipa":
        raise ValueError("Choose a new IPA output path")
    with tempfile.TemporaryDirectory(prefix="schedule-sign-", dir=output.parent) as temp:
        root = Path(temp)
        seen = set()
        apps = set()
        with ZipFile(source) as archive:
            for item in archive.infolist():
                name = item.filename.rstrip("/")
                if item.is_dir() and name == "Payload":
                    continue
                member = relative_member(name)
                key = member.as_posix().casefold()
                parts = member.parts
                if (len(parts) < 2 or parts[0] != "Payload" or not parts[1].endswith(".app")
                        or key in seen or stat.S_ISLNK(item.external_attr >> 16)):
                    raise ValueError(f"Unexpected IPA entry: {name}")
                seen.add(key)
                apps.add(parts[1])
                if item.is_dir() or "_CodeSignature" in parts or parts[-1] in (
                        "CodeResources", "embedded.mobileprovision"):
                    continue
                target = root.joinpath(*parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(item) as src, target.open("xb") as dst:
                    shutil.copyfileobj(src, dst)
        if len(apps) != 1:
            raise ValueError("Expected one app in the unsigned IPA")
        app = root / "Payload" / apps.pop()
        info_path = app / "Info.plist"
        info = plistlib.loads(info_path.read_bytes())
        from .ipa import binary_name, bundle_id
        request_path = app / "ScheduleOne.entitlements"
        request = plistlib.loads(request_path.read_bytes())
        if request != {MEMORY_KEY: True} or request[MEMORY_KEY] is not True:
            raise ValueError("Expected the Schedule iOS increased-memory request only")
        if revision is not None:
            info["ScheduleOneRevision"] = revision
        if version is not None:
            info["CFBundleVersion"] = version
        if revision is not None or version is not None:
            info_path.write_bytes(plistlib.dumps(info, sort_keys=False))
        for framework in app.rglob("*.framework"):
            metadata = plistlib.loads((framework / "Info.plist").read_bytes())
            ident = metadata.get("CFBundleIdentifier")
            if (metadata.get("CFBundlePackageType") != "FMWK" or not isinstance(ident, str)
                    or not re.fullmatch(r"[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+", ident)):
                raise ValueError("Invalid framework metadata")
            sign(framework / binary_name(metadata), ident, {})
        sign(app / binary_name(info), bundle_id(info), request)
        result = package(app, output)
        return {**result, "requested_entitlements": request,
                "signing": "ad hoc Mach-O signatures for sideloader re-signing"}
