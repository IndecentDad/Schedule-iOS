"""Build the Windows x64 portable alpha with MSVC and official CPython."""

import argparse
import hashlib
from io import BytesIO
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from urllib.request import urlopen
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
RUNTIME_URL = "https://www.python.org/ftp/python/3.14.9/python-3.14.9-embed-amd64.zip"
RUNTIME_SHA = "3c01d7cfc666f746a6f064f60fb2156ab0ec464d3d738ab796371a46a9bb24a2"


# Package reviewed files explicitly. Local workspace outputs and new files require
# a deliberate manifest change before they can enter a release.
RELEASE_SOURCE = (
    "README.md", "LICENSE", "THIRD-PARTY-NOTICES.md", "compatibility.json",
    "dependencies.json", "native-tools.json",
    "docs/COMPATIBILITY.md", "docs/DEPENDENCY-MANAGER.md", "docs/PACKAGING.md",
    "docs/WINDOWS-NATIVE-ARCHIVE.md", "licenses/NXNative-MIT.txt",
    "schedule_ios/__init__.py", "schedule_ios/__main__.py",
    "schedule_ios/dependencies.py", "schedule_ios/export.py", "schedule_ios/gamedata.py",
    "schedule_ios/ipa.py", "schedule_ios/macho_sign.py", "schedule_ios/native_archive.py",
    "schedule_ios/steam.py", "schedule_ios/windows_finalize.py", "schedule_ios/xcode.py", "schedule_ios/zig_tool.py",
    "fixtures/UnityExport/ProjectSettings/ProjectVersion.txt",
    "fixtures/UnityExport/Packages/manifest.json",
    "fixtures/UnityExport/Assets/FixtureControl.cs",
    "fixtures/UnityExport/Assets/Editor/ExportFixture.cs",
)


def build(output: Path):
    output = output.resolve()
    if output.exists():
        raise ValueError("Choose a new release archive")
    probe = Path(os.environ["ProgramFiles(x86)"]) / "Microsoft Visual Studio/Installer/vswhere.exe"
    install = subprocess.check_output(
        [str(probe), "-latest", "-products", "*", "-requires",
         "Microsoft.VisualStudio.Component.VC.Tools.x86.x64", "-property", "installationPath"],
        text=True,
    ).strip()
    if not install:
        raise ValueError("Install MSVC x64 build tools and a Windows SDK")
    with tempfile.TemporaryDirectory(prefix="schedule-build-") as temp:
        work = Path(temp)
        payload = work / "Portable"
        payload.mkdir()
        (payload / "Runtime").mkdir()
        with urlopen(RUNTIME_URL, timeout=60) as response:
            runtime = response.read(20 * 1024 * 1024)
        if hashlib.sha256(runtime).hexdigest() != RUNTIME_SHA:
            raise ValueError("Python embeddable runtime SHA-256 mismatch")
        with ZipFile(BytesIO(runtime)) as source:
            if any(Path(name).name != name for name in source.namelist()):
                raise ValueError("Unexpected Python runtime archive layout")
            source.extractall(payload / "Runtime")
        # CPython's path isolation points only to the bundled stdlib and companion directory.
        (payload / "Runtime/python314._pth").write_text("python314.zip\n.\n..\n", encoding="ascii")
        shutil.copyfile(ROOT / "windows/companion.cpp", work / "companion.cpp")
        bootstrap = work / "compile.cmd"
        bootstrap.write_text(
            "@echo off\n"
            'call "%SCHEDULE_IOS_VCVARS%"\n'
            "if errorlevel 1 exit /b 1\n"
            "cl /nologo /O2 /std:c++17 /utf-8 /EHsc /MT /DUNICODE /D_UNICODE companion.cpp "
            "/Fe:Portable\\Schedule-iOS.exe /link /SUBSYSTEM:WINDOWS /Brepro "
            "user32.lib gdi32.lib comdlg32.lib shell32.lib ole32.lib\n",
            encoding="ascii",
        )
        vcvars = Path(install) / "VC/Auxiliary/Build/vcvars64.bat"
        subprocess.run(["cmd.exe", "/d", "/c", "compile.cmd"], cwd=work, check=True,
                       env={**os.environ, "SCHEDULE_IOS_VCVARS": str(vcvars)})
        for name in RELEASE_SOURCE:
            source = ROOT / name
            if source.resolve() != source or not source.is_file():
                raise ValueError(f"Missing or redirected release source: {name}")
            contents = source.read_text(encoding="utf-8")
            for marker in ("-----BEGIN PRIVATE KEY-----", "-----BEGIN OPENSSH PRIVATE KEY-----",
                           "tskey-auth-", "github_pat_", "/volume1/docker/"):
                if marker in contents:
                    raise ValueError(f"Private configuration marker in release source: {name}")
            destination = payload / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, destination)
        subprocess.run([str(payload / "Schedule-iOS.exe"), "--smoke-ui"], cwd=work, check=True, timeout=30)
        shutil.rmtree(payload / "Logs")
        output.parent.mkdir(parents=True, exist_ok=True)
        with ZipFile(output, "x", ZIP_DEFLATED, compresslevel=8) as target:
            for path in sorted(payload.rglob("*")):
                if path.is_file():
                    target.write(path, Path("Schedule iOS") / path.relative_to(payload))
        print(f"{output.name} {output.stat().st_size} {hashlib.sha256(output.read_bytes()).hexdigest()}")


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("output", type=Path)
    build(cli.parse_args().output)
