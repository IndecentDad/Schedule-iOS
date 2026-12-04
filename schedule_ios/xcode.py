"""Local native build backend for a caller-supplied, trusted Xcode export."""

from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic

from .ipa import package


def build_ipa(project: Path, scheme: str, output: Path) -> dict:
    if sys.platform != "darwin":
        raise ValueError("The Xcode backend runs on a Mac with a locally installed iPhoneOS SDK")

    project = project.resolve(strict=True)
    output = output.absolute()
    if project.suffix != ".xcodeproj" or not (project / "project.pbxproj").is_file():
        raise ValueError("Select an existing .xcodeproj containing project.pbxproj")
    if not scheme.strip() or scheme.startswith("-"):
        raise ValueError("Select the exported app scheme")
    if output.suffix.lower() != ".ipa" or not output.parent.is_dir():
        raise ValueError("Select a new .ipa in an existing output directory")
    if output.parent.resolve().is_relative_to(project.parent):
        raise ValueError("Select an output directory outside the Xcode export directory")
    if output.exists() or output.is_symlink():
        raise ValueError("The output already exists")

    try:
        sdk = subprocess.check_output(
            ["/usr/bin/xcrun", "--sdk", "iphoneos", "--show-sdk-version"],
            text=True, timeout=30,
        ).strip()
        if not sdk:
            raise ValueError("Xcode did not report an iPhoneOS SDK")
        start = monotonic()
        with TemporaryDirectory(prefix="schedule-ios-xcode-") as temp:
            workspace = Path(temp)
            products = workspace / "Products"
            subprocess.run(
                ["/usr/bin/xcodebuild", "-project", str(project), "-scheme", scheme,
                 "-configuration", "Release", "-sdk", "iphoneos",
                 "-destination", "generic/platform=iOS",
                 "-derivedDataPath", str(workspace / "DerivedData"),
                 "CONFIGURATION_BUILD_DIR=" + str(products),
                 "ARCHS=arm64", "CODE_SIGNING_ALLOWED=NO", "CODE_SIGNING_REQUIRED=NO", "build"],
                cwd=project.parent, stdout=sys.stderr, check=True,
            )
            apps = sorted(products.glob("*.app"))
            if len(apps) != 1:
                raise ValueError(f"Expected one top-level iOS .app, got {len(apps)}")
            elapsed = monotonic() - start
            return {**package(apps[0], output), "sdk": sdk, "native_seconds": round(elapsed, 3)}
    except subprocess.CalledProcessError as error:
        raise ValueError(f"{Path(error.cmd[0]).name} failed with status {error.returncode}. See build diagnostics.") from error
    except subprocess.TimeoutExpired as error:
        raise ValueError("Timed out checking the local iPhoneOS SDK") from error
