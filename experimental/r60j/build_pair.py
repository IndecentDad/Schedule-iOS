"""Build and audit the original R60g fixture on an authorized private macOS runner."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import plistlib
import re
import shutil
import subprocess
import sys
import zipfile


ARCHIVE_NAME = "OriginalFixtureGameAssembly.a"
CONTROL_ARCHIVE = "AppleClangFixtureGameAssembly.a"
ARCHIVE_SHA256 = "c200a54f203e26a711aaa789248e2ae83bd06d35b6042c2702e4fdbab3febc09"
METADATA_SHA256 = "80a264601720e3ff021e40cdc7e87e03436681176bd1db07ade5435dcfacef84"
METADATA = Path("Data/Managed/Metadata/global-metadata.dat")
PROJECT = Path("Unity-iPhone.xcodeproj/project.pbxproj")
GENERATED = Path("Il2CppOutputProject/Source/il2cppOutput")
LABELS = {"Control": "control", "Windows-Native": "windows"}
IDS = {key: "org.scheduleios.r60j." + value for key, value in LABELS.items()}
REGISTRATION = ("_g_CodeRegistration", "_g_MetadataRegistration", "RegisterAllClasses",
                "RegisterAllStrippedInternalCalls")
MEMBERS = ("UnityClassRegistration.cpp.o", "UnityICallRegistration.cpp.o",
           "Il2CppCodeRegistration.cpp.o", "Il2CppMetadataRegistration.c.o")


def digest(file):
    with file.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def replace_pbx(text, old, new):
    require(text.count(old) == 1, f"Unexpected original project entry count for {old}")
    return text.replace(old, new)


def select_game_archive(text, name):
    text = replace_pbx(
        text,
        "path = libGameAssembly.a; sourceTree = BUILT_PRODUCTS_DIR;",
        f"path = {name}; sourceTree = SOURCE_ROOT;",
    )
    for line in (
        "\t\t\t\t7F401A4D272AC77C005AF450 /* PBXTargetDependency */,\n",
        "\t\t\t\t7F4E059F2717216D00A2CBE4 /* GameAssembly */,\n",
    ):
        text = replace_pbx(text, line, "")
    existing = [line for line in text.splitlines() if "shellScript = " in line and "--compile-cpp " in line]
    require(len(existing) == 1, "Expected one original Unity compile-cpp phase")
    return replace_pbx(text, existing[0], '\t\t\tshellScript = "echo R60J_UNEXPECTED_UNITY_COMPILER; exit 1";')


def prepare(source_zip, archive, work):
    require(archive.stat().st_size == 20_398_648 and digest(archive) == ARCHIVE_SHA256,
            "The staged Windows archive failed size or SHA-256 verification")
    work.mkdir(mode=0o700)
    source = work / "Input"
    with zipfile.ZipFile(source_zip) as export:
        names = export.namelist()
        require(len(names) == len(set(names)), "Duplicate project archive members")
        for name in names:
            path = PurePosixPath(name)
            require(not path.is_absolute() and not {"..", ".git"}.intersection(path.parts)
                    and "\\" not in name, "Invalid project archive member")
        require({METADATA.as_posix(), PROJECT.as_posix()} <= set(names), "Missing Unity export inputs")
        export.extractall(source)
    require(digest(source / METADATA) == METADATA_SHA256, "Unexpected fixture metadata")
    require(len([file for file in (source / GENERATED).iterdir() if file.suffix in {".c", ".cpp"}]) == 80,
            "Expected the 80 original generated source units")

    for label, folder in LABELS.items():
        destination = work / folder
        def omit_generated(path, names):
            if label == "Windows-Native" and Path(path).relative_to(source) == GENERATED.parent:
                return [GENERATED.name]
            return []
        shutil.copytree(source, destination, ignore=omit_generated)
        project = destination / PROJECT
        pbx = project.read_text()
        count = pbx.count("PRODUCT_BUNDLE_IDENTIFIER = org.example.r60d.fixture;")
        require(count == 4, f"Expected four main app configurations, found {count}")
        pbx = pbx.replace("PRODUCT_BUNDLE_IDENTIFIER = org.example.r60d.fixture;",
                          f"PRODUCT_BUNDLE_IDENTIFIER = {IDS[label]};")
        pbx = select_game_archive(pbx, CONTROL_ARCHIVE if label == "Control" else ARCHIVE_NAME)
        if label == "Windows-Native":
            shutil.copyfile(archive, destination / ARCHIVE_NAME)
            require(not (destination / GENERATED).exists() and "--compile-cpp " not in pbx,
                    "Windows build still has a generated-code path")
        project.write_text(pbx)
        info = destination / "Info.plist"
        plist = plistlib.loads(info.read_bytes())
        plist["CFBundleDisplayName"] = f"R60j {label.replace('-', ' ')}"
        info.write_bytes(plistlib.dumps(plist))


def run(arguments, log=None, check=True):
    if log is None:
        result = subprocess.run(arguments, capture_output=True, text=True, check=check)
        return result.stdout.strip()
    with log.open("w") as stream:
        return subprocess.run(arguments, stdout=stream, stderr=subprocess.STDOUT, check=check).returncode


def compile_control(project, logs):
    # Unity already emitted these C and C++ inputs on Windows. Native compilation
    # uses Apple's SDK and compiler only, with a flag set comparable to R60i.
    source = project / GENERATED
    runtime = project / "Il2CppOutputProject/IL2CPP"
    objects = project / "AppleClangObjects"
    objects.mkdir()
    headers = (runtime / "libil2cpp", runtime / "libil2cpp/pch", source,
               runtime / "external/baselib/Include", runtime / "external/baselib/Platforms/IOS/Include")
    sdk = run(["xcrun", "--sdk", "iphoneos", "--show-sdk-path"])
    flags = ["-target", "arm64-apple-ios17.0", "-isysroot", sdk, "-Os", "-fno-strict-overflow",
             "-DUNITY_VERSION_VER=2022", "-DUNITY_VERSION_MAJ=3", "-DUNITY_VERSION_MIN=62",
             "-DIL2CPP_TARGET_IOS=1", "-DRUNTIME_IL2CPP=1", "-DBASELIB_INLINE_NAMESPACE=il2cpp_baselib"]
    flags += [f"-I{header}" for header in headers]

    def compile_one(unit):
        name = unit.name + ".o"
        compiler = ["clang++", "-std=c++17", "-fexceptions", "-fno-rtti"] if unit.suffix == ".cpp" else [
            "clang", "-std=c11"]
        command = ["xcrun", "--sdk", "iphoneos", *compiler, *flags, "-c", str(unit), "-o", str(objects / name)]
        log = logs / "Control-AppleClang" / (unit.name + ".log")
        status = run(command, log, False)
        return (name, status)

    (logs / "Control-AppleClang").mkdir()
    units = sorted(file for file in source.iterdir() if file.suffix in {".c", ".cpp"})
    with ThreadPoolExecutor(max_workers=3) as workers:
        results = list(workers.map(compile_one, units))
    failures = [name for name, status in results if status]
    require(not failures, "Apple Clang rejected: " + ", ".join(failures))
    archive = project / CONTROL_ARCHIVE
    run(["xcrun", "libtool", "-static", "-o", str(archive), *(str(objects / name) for name, _ in results)])
    (logs / "Control-AppleClang.json").write_text(json.dumps(
        {"sources_compiled": len(results), "archive_sha256": digest(archive), "flags": flags}, indent=2) + "\n")


def build(label, work, output, logs):
    project = work / LABELS[label]
    if label == "Control":
        compile_control(project, logs)
    derived = project / "DerivedData"
    log = logs / f"{label}-xcodebuild.log"
    code = run(["xcodebuild", "-project", str(project / PROJECT.parent), "-scheme", "Unity-iPhone",
                "-configuration", "Release", "-sdk", "iphoneos", "-destination",
                "generic/platform=iOS", "-derivedDataPath", str(derived),
                "ARCHS=arm64", "ONLY_ACTIVE_ARCH=NO", "IPHONEOS_DEPLOYMENT_TARGET=17.0",
                "CODE_SIGNING_ALLOWED=NO", "STRIP_INSTALLED_PRODUCT=NO", "COPY_PHASE_STRIP=NO",
                "LD_GENERATE_MAP_FILE=YES", "build"], log, False)
    require(code == 0, f"{label} xcodebuild exited {code}. Inspect {log}")
    require("R60J_UNEXPECTED_UNITY_COMPILER" not in log.read_text(),
            f"Unexpected Unity compiler invocation in {label}")
    apps = list((derived / "Build/Products/Release-iphoneos").glob("*.app"))
    require(len(apps) == 1, f"{label} expected one iOS application")
    app, = apps
    info = plistlib.loads((app / "Info.plist").read_bytes())
    require(info["CFBundleIdentifier"] == IDS[label], f"Wrong application ID in {label}")
    executable = app / info["CFBundleExecutable"]
    framework = app / "Frameworks/UnityFramework.framework/UnityFramework"
    binaries = {}
    for file in (executable, framework):
        require(run(["xcrun", "lipo", "-archs", str(file)]) == "arm64", f"Wrong architecture in {file.name}")
        target = run(["xcrun", "vtool", "-show-build", str(file)])
        require(re.search(r"platform (?:IOS|2)\b", target, flags=re.IGNORECASE)
                and re.search(r"minos 17\.0\b", target), f"Wrong target in {file.name}")
        deps = run(["xcrun", "otool", "-L", str(file)]).splitlines()[1:]
        binaries[file.name] = {"sha256": digest(file), "size": file.stat().st_size,
                               "dependencies": [line.strip() for line in deps]}
    metadata = list(app.rglob("global-metadata.dat"))
    require(len(metadata) == 1 and digest(metadata[0]) == METADATA_SHA256, f"Wrong metadata in {label}")
    maps = list(derived.rglob("*UnityFramework*LinkMap*arm64*.txt"))
    require(len(maps) == 1, f"Expected a single UnityFramework link map for {label}, found {len(maps)}")
    link_map = maps[0].read_text(errors="replace")
    live = link_map.split("# Dead Stripped Symbols:", 1)[0]
    require(all(symbol in live for symbol in REGISTRATION), f"Missing live registration in {label}")
    if label == "Windows-Native":
        require(digest(project / ARCHIVE_NAME) == ARCHIVE_SHA256, "The native archive was replaced")
        require(all(f"{ARCHIVE_NAME}({member})" in live for member in MEMBERS),
                "Link map does not prove Windows registration objects were loaded")
        require("libGameAssembly.a(" not in live and "R60J_UNEXPECTED_UNITY_COMPILER" not in log.read_text(),
                "Unexpected conventional IL2CPP sources in Windows build")
    else:
        require(all(f"{CONTROL_ARCHIVE}({member})" in live for member in MEMBERS)
                and ARCHIVE_NAME not in live,
                "Link map does not prove Apple Clang registration objects were loaded")
    shutil.copyfile(maps[0], logs / f"{label}-UnityFramework-LinkMap.txt")
    payload = project / "Payload"
    payload.mkdir()
    packaged = payload / app.name
    shutil.copytree(app, packaged, symlinks=True)
    ipa = output / f"Schedule-iOS-R60j-{label}.ipa"
    run(["ditto", "-c", "-k", "--keepParent", str(payload), str(ipa)])
    with zipfile.ZipFile(ipa) as archive:
        require(archive.testzip() is None, f"Invalid IPA zip for {label}")
        require(digest(metadata[0]) == hashlib.sha256(archive.read(
            (Path("Payload") / app.name / metadata[0].relative_to(app)).as_posix())).hexdigest(),
            f"Metadata changed during packaging for {label}")
    return {"bundle": IDS[label], "file": ipa.name, "size": ipa.stat().st_size,
            "sha256": digest(ipa), "metadata_sha256": METADATA_SHA256, "binaries": binaries}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("export", "archive", "work"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--prepare-only", action="store_true")
    parser.add_argument("--xcode-build", default="17F113")
    parser.add_argument("--sdk-version", default="26.5")
    args = parser.parse_args()
    os.umask(0o077)
    work = args.work.resolve()
    if not args.prepare_only:
        require(sys.platform == "darwin" and os.uname().machine == "arm64", "An ARM64 Mac is required")
        version = run(["xcodebuild", "-version"])
        sdk = run(["xcrun", "--sdk", "iphoneos", "--show-sdk-version"])
        require(version.splitlines()[-1] == f"Build version {args.xcode_build}" and sdk == args.sdk_version,
                f"Unpinned environment. Xcode {version}, iOS SDK {sdk}")
    prepare(args.export.resolve(), args.archive.resolve(), work)
    if args.prepare_only:
        return
    output = work / "Candidates"
    logs = work / "Evidence"
    output.mkdir()
    logs.mkdir()
    result = {"xcode": version, "sdk": sdk, "compared": {}, "failures": {}}
    for label in LABELS:
        try:
            result["compared"][label] = build(label, work, output, logs)
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            result["failures"][label] = str(error)
    if len(result["compared"]) == 2:
        first, second = result["compared"].values()
        left = [item["dependencies"] for item in first["binaries"].values()]
        right = [item["dependencies"] for item in second["binaries"].values()]
        if [set(dependencies) for dependencies in left] != [set(dependencies) for dependencies in right]:
            result["failures"]["comparison"] = "Framework dependency lists differ"
    (logs / "comparison.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result["failures"], indent=2))
    require(not result["failures"], "One or more native validation stages failed")


if __name__ == "__main__":
    main()
