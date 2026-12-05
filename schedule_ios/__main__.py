import argparse
from dataclasses import asdict
import json
from pathlib import Path
import plistlib
import subprocess
import sys
from zipfile import BadZipFile

from .dependencies import (
    cache_lock, download, ensure_cache, install_portable, plan, prune, read_manifest,
)
from .export import export_fixture
from .gamedata import verify_gamedata
from .ipa import package, verify
from .native_archive import compile_archive
from .steam import discover, validate
from .xcode import build_ipa

POLICY = Path(__file__).resolve().parent.parent / "compatibility.json"


def main() -> int:
    cli = argparse.ArgumentParser(description="Schedule iOS development preflight and package tools")
    cli.add_argument("--version", action="version", version="Schedule iOS R62 Development Preview")
    cmd = cli.add_subparsers(dest="action", required=True)
    scan = cmd.add_parser("scan", help="Find Schedule I installations via Steam metadata")
    scan.add_argument("--steam-root", type=Path, action="append", default=[])
    scan.add_argument("--first-path", action="store_true", help="Output the first located install path")
    check = cmd.add_parser("check", help="Check a game directory against the compatibility manifest")
    check.add_argument("game_dir", type=Path)
    pack = cmd.add_parser("package-app", help="Package an independently built iOS .app")
    pack.add_argument("app", type=Path)
    pack.add_argument("output", type=Path)
    verify_cmd = cmd.add_parser("verify-ipa", help="Check a local IPA structure and SHA-256")
    verify_cmd.add_argument("ipa", type=Path)
    deps = cmd.add_parser("dependencies", help="Developer-only Unity fixture dependencies (not a retail build path)")
    deps.add_argument("operation", choices=("plan", "fetch", "install", "prune"))
    deps.add_argument("--root", type=Path, required=True, help="Portable workspace root")
    deps.add_argument("--unity-editor", type=Path, help="Reuse a selected Unity.exe")
    fixture = cmd.add_parser("export-fixture", help="Test Windows Unity iOS/IL2CPP export with an original scene")
    fixture.add_argument("--root", type=Path, required=True)
    fixture.add_argument("--unity-editor", type=Path)
    build = cmd.add_parser("build-xcode-ipa", help="Build a trusted local Xcode export on macOS")
    build.add_argument("project", type=Path)
    build.add_argument("scheme")
    build.add_argument("output", type=Path)
    native = cmd.add_parser("compile-il2cpp-archive", help="Compile Unity-generated IL2CPP C/C++ to an ARM64 iOS archive on Windows")
    native.add_argument("export", type=Path, help="Root of a complete compatible Unity iOS export")
    native.add_argument("--root", type=Path, required=True, help="Portable companion directory for Zig, cache and workspace")
    native.add_argument("--output", type=Path, required=True, help="Destination for GameAssembly.a")
    native.add_argument("--zig", type=Path, help="Reuse an existing Zig 0.17.1 distribution")
    native.add_argument("--workers", type=int, help="Parallel compiler processes (default: up to four)")
    development_script = POLICY.parent / "tools/r61_development.py"
    if development_script.is_file():
        development = cmd.add_parser(
            "development-build", help="Run the private R61 Windows production stages")
        development.add_argument("arguments", nargs=argparse.REMAINDER)
    local = cmd.add_parser("validate-build", help="Validate local iOS outputs against the R59 package contract")
    local.add_argument("--ipa", type=Path, required=True)
    local.add_argument("--gamedata", type=Path, required=True)
    local.add_argument("--game-dir", type=Path, help="Also verify the selected retail Steam fingerprint")
    finalize_cmd = cmd.add_parser("finalize-ipa", help="Add the Schedule iOS entitlement request to a local IPA")
    finalize_cmd.add_argument("source", type=Path)
    finalize_cmd.add_argument("output", type=Path)
    finalize_cmd.add_argument("--revision")
    finalize_cmd.add_argument("--bundle-version")
    args = cli.parse_args()
    try:
        if args.action == "development-build":
            if args.arguments[:1] == ["finalize"]:
                if sys.platform != "darwin":
                    raise ValueError("Use the existing Tahoe signing host to finalize the Windows IPA")
                return subprocess.call([sys.executable, str(development_script.with_name("r61_sign.py")),
                                        *args.arguments[1:]])
            if sys.platform != "win32":
                raise ValueError("The private R61 development build runs on Windows")
            return subprocess.call([sys.executable, str(development_script), *args.arguments])
        result = 0
        if args.action in ("scan", "check"):
            policy = json.loads(POLICY.read_text(encoding="utf-8"))
            if args.action == "scan":
                installs, diagnostics = discover(policy["app_id"], args.steam_root)
                if args.first_path and installs:
                    print(installs[0].path)
                    return 0
                if args.first_path:
                    print("No Schedule I installation found. Choose the game folder manually.")
                    return 2
                report = {"installations": [asdict(install) for install in installs],
                          "diagnostics": diagnostics}
            else:
                report = validate(args.game_dir, policy["app_id"], policy)
                if report["status"] != "supported":
                    result = 2
                    report["message"] = ("No public build profile matches a validated Steam installation. "
                                         "Keep the original game files and check the documented Steam branches.")
        elif args.action == "dependencies":
            pin, items = read_manifest(POLICY.with_name("dependencies.json"))
            report = plan(args.root, pin, items, args.unity_editor)
            if args.operation != "plan":
                cache = ensure_cache(args.root)
                with cache_lock(cache):
                    if args.operation == "fetch":
                        pending = {row["id"] for row in report["artifacts"] if row["needed"]}
                        downloads = {}
                        for item in items:
                            if item.id in pending:
                                print(f"Preparing {item.id}", file=sys.stderr, flush=True)
                                downloads[item.id] = str(download(cache, item))
                        report = plan(args.root, pin, items, args.unity_editor)
                        report["verified_installers"] = downloads
                    elif args.operation == "install":
                        install_portable(args.root, cache, pin, items, args.unity_editor)
                        report = plan(args.root, pin, items, args.unity_editor)
                    else:
                        report["removed_cache_entries"] = prune(cache, items)
        elif args.action == "export-fixture":
            pin, _ = read_manifest(POLICY.with_name("dependencies.json"))
            report = export_fixture(POLICY.parent / "fixtures" / "UnityExport", args.root, pin, args.unity_editor)
        elif args.action == "build-xcode-ipa":
            report = build_ipa(args.project, args.scheme, args.output)
        elif args.action == "compile-il2cpp-archive":
            report = compile_archive(args.export, args.root, args.output, args.zig, args.workers)
        elif args.action == "validate-build":
            report = {"ipa": verify(args.ipa), "gamedata": verify_gamedata(args.gamedata)}
            if args.game_dir is not None:
                policy = json.loads(POLICY.read_text(encoding="utf-8"))
                report["steam"] = validate(args.game_dir, policy["app_id"], policy)
                if report["steam"]["status"] not in ("supported", "observed_unvalidated"):
                    result = 2
            report["retail_conversion_validated"] = False
        elif args.action == "finalize-ipa":
            from .windows_finalize import finalize
            report = finalize(args.source, args.output, args.revision, args.bundle_version)
        elif args.action == "package-app":
            report = package(args.app, args.output)
        else:
            report = verify(args.ipa)
        print(json.dumps(report, default=str, ensure_ascii=True, indent=2))
        return result
    except KeyboardInterrupt:
        print("Canceled. Retained partial downloads can be resumed.", file=sys.stderr)
        return 130
    except (OSError, ValueError, KeyError, UnicodeError, BadZipFile, plistlib.InvalidFileException,
            subprocess.SubprocessError) as error:
        print(json.dumps({"error": str(error)}, ensure_ascii=True), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
