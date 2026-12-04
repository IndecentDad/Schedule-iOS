from pathlib import Path
import plistlib
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from schedule_ios.ipa import verify
from schedule_ios.xcode import build_ipa
from test_release_inputs import device_macho


class XcodeBackendTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(prefix="schedule backend é ")
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.project = root / "Trusted export" / "Example é.xcodeproj"
        self.project.mkdir(parents=True)
        (self.project / "project.pbxproj").touch()
        self.output = root / "Example é.ipa"
        self.workspace = None

    def fake_build(self, args, **options):
        self.assertEqual(args[0], "/usr/bin/xcodebuild")
        self.assertEqual(args[args.index("-project") + 1], str(self.project.resolve()))
        self.assertIn("CODE_SIGNING_ALLOWED=NO", args)
        self.assertIn("generic/platform=iOS", args)
        self.workspace = Path(args[args.index("-derivedDataPath") + 1]).parent
        products = Path(next(arg.split("=", 1)[1] for arg in args
                             if arg.startswith("CONFIGURATION_BUILD_DIR=")))
        app = products / "Example.app"
        app.mkdir(parents=True)
        (app / "Info.plist").write_bytes(plistlib.dumps({
            "CFBundleIdentifier": "com.example.backend", "CFBundleExecutable": "Example",
            "CFBundleVersion": "1", "CFBundleShortVersionString": "0.1.0",
            "MinimumOSVersion": "17.0", "CFBundleSupportedPlatforms": ["iPhoneOS"],
            "CFBundlePackageType": "APPL",
        }))
        (app / "Example").write_bytes(device_macho())

    def test_package_from_native_backend(self):
        with (patch("schedule_ios.xcode.sys.platform", "darwin"),
              patch("schedule_ios.xcode.subprocess.check_output", return_value="26.5\n"),
              patch("schedule_ios.xcode.subprocess.run", side_effect=self.fake_build)):
            result = build_ipa(self.project, "Example", self.output)
        self.assertEqual(result["sdk"], "26.5")
        self.assertEqual(result["sha256"], verify(self.output)["sha256"])
        self.assertFalse(self.workspace.exists())

    def test_failed_process_leaves_no_package(self):
        def fail(args, **options):
            self.fake_build(args, **options)
            raise subprocess.CalledProcessError(65, args)

        with (patch("schedule_ios.xcode.sys.platform", "darwin"),
              patch("schedule_ios.xcode.subprocess.check_output", return_value="26.5\n"),
              patch("schedule_ios.xcode.subprocess.run", side_effect=fail)):
            with self.assertRaisesRegex(ValueError, "status 65"):
                build_ipa(self.project, "Example", self.output)
        self.assertFalse(self.output.exists())
        self.assertFalse(self.workspace.exists())

    def test_windows_rejects_xcode_stage(self):
        with patch("schedule_ios.xcode.sys.platform", "win32"):
            with self.assertRaisesRegex(ValueError, "runs on a Mac"):
                build_ipa(self.project, "Example", self.output)
        self.assertFalse(self.output.exists())
