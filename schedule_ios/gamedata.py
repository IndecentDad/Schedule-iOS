"""Verify an external GameData archive without extracting its assets."""

import hashlib
import json
from pathlib import Path
from zipfile import ZipFile

BUNDLES = {
    "bundleFile": "scheduleone-gameplay-ios.bundle",
    "supportBundleFile": "scheduleone-gameplay-support-ios.bundle",
}
PROFILE = {
    "format": "ScheduleOneGameData", "schemaVersion": 1, "packageVersion": "1.0.6",
    "target": "iOS", "playerBuild": "0.4.9", "unityVersion": "2022.3.62f2",
    "sceneNames": ["Menu", "Main", "Tutorial"],
}


def verify_gamedata(path: Path) -> dict:
    manifest_name = "GameData/Manifest.json"
    allowed = {manifest_name, "GameData/INSTALL.txt", "GameData/", "GameData/Bundles/"}
    allowed.update(f"GameData/Bundles/{name}" for name in BUNDLES.values())
    with ZipFile(path) as archive:
        names = archive.namelist()
        if len(set(names)) != len(names) or set(names) - allowed:
            raise ValueError("Unexpected or duplicate GameData archive entries")
        if manifest_name not in names or archive.getinfo(manifest_name).file_size > 65536:
            raise ValueError("Missing or oversized GameData manifest")
        manifest = json.loads(archive.read(manifest_name).decode("utf-8-sig"))
        if not isinstance(manifest, dict) or any(manifest.get(k) != v for k, v in PROFILE.items()):
            raise ValueError("GameData manifest does not match the R59 data contract")
        bundles = {}
        for field, name in BUNDLES.items():
            entry = f"GameData/Bundles/{name}"
            if manifest.get(field) != name or entry not in names:
                raise ValueError(f"Missing or invalid GameData bundle: {name}")
            size = archive.getinfo(entry).file_size
            if size != manifest.get(field.removesuffix("File") + "Bytes"):
                raise ValueError(f"Bundle size differs from manifest: {name}")
            with archive.open(entry) as stream:
                if stream.read(8) != b"UnityFS\0":
                    raise ValueError(f"Expected a UnityFS bundle: {name}")
                digest = hashlib.sha256(b"UnityFS\0")
                while block := stream.read(1024 * 1024):
                    digest.update(block)
            bundles[name] = {"bytes": size, "sha256": digest.hexdigest()}
        if "GameData/INSTALL.txt" in names:
            if archive.getinfo("GameData/INSTALL.txt").file_size > 65536:
                raise ValueError("Oversized GameData installation note")
            archive.read("GameData/INSTALL.txt")
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    return {"bytes": path.stat().st_size, "sha256": digest, "bundles": bundles,
            "manifest": PROFILE, "validation": "package contract and integrity"}
