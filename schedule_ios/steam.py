"""Read-only Steam installation discovery and input verification."""

from dataclasses import dataclass
import hashlib
from pathlib import Path
import re

MAX_METADATA_BYTES = 8 * 1024 * 1024
TOKENS = re.compile(r'\s+|//[^\r\n]*|"(?:\\.|[^"\\])*"|[{}]|[^\s"{}]+')
ESCAPES = re.compile(r'\\(["\\])')


class SteamInputError(ValueError):
    pass


def read_vdf(path: Path) -> dict:
    with path.open("rb") as stream:
        raw = stream.read(MAX_METADATA_BYTES + 1)
    if len(raw) > MAX_METADATA_BYTES:
        raise SteamInputError(f"Steam metadata exceeds the size limit: {path.name}")
    decoded = raw.decode("utf-8-sig")
    tokens = []
    position = 0
    for match in TOKENS.finditer(decoded):
        if match.start() != position:
            raise SteamInputError(f"Malformed Steam metadata: {path.name}")
        position = match.end()
        token = match.group()
        if token.isspace() or token.startswith("//"):
            continue
        if token.startswith('"'):
            token = ESCAPES.sub(r'\1', token[1:-1])
            tokens.append((False, token))
        else:
            tokens.append((token in ("{", "}"), token))
    if position != len(decoded):
        raise SteamInputError(f"Malformed Steam metadata: {path.name}")
    stack = [{}]
    key = None
    for structural, token in tokens:
        if structural and token == "}":
            if key is not None or len(stack) == 1:
                raise SteamInputError(f"Unmatched brace: {path.name}")
            stack.pop()
        elif key is None:
            if structural or token.casefold() in stack[-1]:
                raise SteamInputError(f"Invalid or duplicate key: {path.name}")
            key = token.casefold()
        elif structural:
            child = {}
            stack[-1][key] = child
            stack.append(child)
            key = None
        else:
            stack[-1][key] = token
            key = None
    if key is not None or len(stack) != 1:
        raise SteamInputError(f"Incomplete Steam metadata: {path.name}")
    return stack[0]


@dataclass(frozen=True)
class Installation:
    path: Path
    app_id: str
    build_id: str
    branch: str
    depots: dict[str, str]
    ready: bool


def install_from_manifest(manifest: Path, app_id: str) -> Installation:
    app = read_vdf(manifest).get("appstate")
    if not isinstance(app, dict) or app.get("appid") != app_id:
        raise SteamInputError("Steam manifest app ID does not match")
    leaf = app.get("installdir")
    if not isinstance(leaf, str) or leaf in ("", ".", "..") or any(c in leaf for c in "/\\:\0"):
        raise SteamInputError("Invalid Steam installation directory")
    user_config = app.get("userconfig") or {}
    raw_depots = app.get("installeddepots") or {}
    if not isinstance(user_config, dict) or not isinstance(raw_depots, dict):
        raise SteamInputError("Invalid Steam branch or depot metadata")
    branch = user_config.get("betakey") or app.get("betakey") or "public"
    build = app.get("buildid")
    if not isinstance(branch, str) or not isinstance(build, str) or not build.isdecimal():
        raise SteamInputError("Missing Steam branch or build ID")
    depots = {}
    for key, value in raw_depots.items():
        manifest_id = value.get("manifest") if isinstance(value, dict) else None
        if not key.isdecimal() or not isinstance(manifest_id, str) or not manifest_id.isdecimal():
            raise SteamInputError("Invalid installed depot manifest")
        depots[key] = manifest_id
    # Steam's fully installed flag, without pending-update, download or validation bits.
    return Installation((manifest.parent / "common" / leaf).resolve(), app_id, build,
                        branch, depots, app.get("stateflags") == "4")


def registered_roots():
    try:
        import winreg
    except ImportError:
        return
    locations = (
        (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
        (winreg.HKEY_LOCAL_MACHINE, r"Software\WOW6432Node\Valve\Steam", "InstallPath"),
        (winreg.HKEY_LOCAL_MACHINE, r"Software\Valve\Steam", "InstallPath"),
    )
    for hive, name, value in locations:
        try:
            with winreg.OpenKey(hive, name) as key:
                path, _ = winreg.QueryValueEx(key, value)
            if isinstance(path, str) and path:
                yield Path(path)
        except OSError:
            continue


def discover(app_id: str, roots=()):
    libraries = set()
    diagnostics = []
    for root in (*registered_roots(), *roots):
        root = root.resolve()
        libraries.add(root)
        index = root / "steamapps" / "libraryfolders.vdf"
        if not index.is_file():
            continue
        try:
            entries = read_vdf(index).get("libraryfolders") or {}
            if not isinstance(entries, dict):
                raise SteamInputError("Unexpected Steam library format")
            for key, value in entries.items():
                if not key.isdecimal():
                    continue
                path = value.get("path") if isinstance(value, dict) else value
                if isinstance(path, str) and Path(path).is_absolute():
                    libraries.add(Path(path).resolve())
        except (OSError, ValueError) as error:
            diagnostics.append(str(error))
    installs = {}
    for root in sorted(libraries):
        manifest = root / "steamapps" / f"appmanifest_{app_id}.acf"
        if not manifest.is_file():
            continue
        try:
            install = install_from_manifest(manifest, app_id)
            installs[install.path] = install
        except (OSError, ValueError) as error:
            diagnostics.append(str(error))
    return list(installs.values()), diagnostics


def file_hashes(root: Path, files: dict[str, str]) -> dict[str, str | None]:
    hashes = {}
    for name in files:
        relative = Path(name)
        if relative.is_absolute() or relative.drive or ".." in relative.parts or "\\" in name or ":" in name:
            raise SteamInputError(f"Invalid fingerprint path: {name}")
        path = (root / relative).resolve()
        if not path.is_relative_to(root) or not relative.parts:
            raise SteamInputError(f"Fingerprint path escapes game directory: {name}")
        try:
            if not path.is_file():
                hashes[name] = None
                continue
            with path.open("rb") as stream:
                hashes[name] = hashlib.file_digest(stream, "sha256").hexdigest()
        except FileNotFoundError:
            hashes[name] = None
    return hashes


def validate(root: Path, app_id: str, policy: dict) -> dict:
    root = root.resolve()
    if not root.is_dir():
        raise SteamInputError("The selected game directory does not exist")
    steamapps = root.parent.parent
    manifest = steamapps / f"appmanifest_{app_id}.acf"
    install = None
    if root.parent.name.casefold() == "common" and steamapps.name.casefold() == "steamapps" and manifest.is_file():
        candidate = install_from_manifest(manifest, app_id)
        if candidate.path == root:
            install = candidate
    result = {"path": str(root), "status": "unsupported", "steam": None, "mismatches": []}
    if install is not None:
        result["steam"] = {"branch": install.branch, "build_id": install.build_id,
                           "depots": install.depots, "ready": install.ready}
    for group, matched in (("supported_inputs", "supported"), ("observed_inputs", "observed_unvalidated")):
        for entry in policy[group]:
            if install is not None and (not install.ready or
                    (install.build_id, install.branch, install.depots) !=
                    (entry["build_id"], entry["branch"], entry["depots"])):
                continue
            hashes = file_hashes(root, entry["files"])
            mismatches = [name for name, expected in entry["files"].items() if hashes[name] != expected]
            if mismatches:
                result["mismatches"].extend(mismatches)
                continue
            # A copied/manual directory can match bytes, but cannot establish Steam provenance.
            result["status"] = matched if install is not None else "fingerprint_match_without_steam_metadata"
            return result
    return result
