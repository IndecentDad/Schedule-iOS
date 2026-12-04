import hashlib
import json
from pathlib import Path
import plistlib
import struct
import tempfile
import unittest
from zipfile import ZipFile, ZipInfo

from schedule_ios.ipa import PackageError, package, verify
from schedule_ios.steam import SteamInputError, discover, read_vdf, validate


class SteamTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="schedule test é ")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.steam = self.root / "Steam Client"
        self.library = self.root / "Other Library é"
        self.game = self.library / "steamapps/common/Schedule I"
        self.game.mkdir(parents=True)
        self.bin = self.game / "Schedule I.exe"
        self.bin.write_bytes(b"test fixture")
        self.metadata = self.library / "steamapps/appmanifest_3164500.acf"
        self.metadata.write_text(
            '"AppState" { "appid" "3164500" "buildid" "100" "StateFlags" "4" '
            '"installdir" "Schedule I" "UserConfig" { "BetaKey" "alternate" } '
            '"InstalledDepots" { "3164501" { "manifest" "200" } } }', encoding="utf-8")
        index = self.steam / "steamapps/libraryfolders.vdf"
        index.parent.mkdir(parents=True)
        escaped = str(self.library).replace("\\", "\\\\")
        index.write_text('"libraryfolders" { "1" { "path" "' + escaped + '" } }', encoding="utf-8")
        candidate = {"branch": "alternate", "build_id": "100", "depots": {"3164501": "200"},
                     "files": {self.bin.name: hashlib.sha256(b"test fixture").hexdigest()}}
        self.policy = {"supported_inputs": [], "observed_inputs": [candidate]}

    def test_detect_library_and_observed_version(self):
        rows, errors = discover("3164500", [self.steam])
        self.assertEqual(errors, [])
        self.assertIn(self.game.resolve(), [row.path for row in rows])
        before = self.bin.stat().st_mtime_ns
        result = validate(self.game, "3164500", self.policy)
        self.assertEqual(result["status"], "observed_unvalidated")
        self.assertEqual(self.bin.stat().st_mtime_ns, before)
        self.assertEqual(self.bin.read_bytes(), b"test fixture")

    def test_mismatch_or_pending_install(self):
        self.bin.write_bytes(b"modified")
        self.assertEqual(validate(self.game, "3164500", self.policy)["mismatches"], [self.bin.name])
        self.bin.write_bytes(b"test fixture")
        self.metadata.write_text(self.metadata.read_text().replace('"StateFlags" "4"', '"StateFlags" "6"'))
        self.assertEqual(validate(self.game, "3164500", self.policy)["status"], "unsupported")

    def test_manual_selection_does_not_claim_depot_provenance(self):
        self.metadata.unlink()
        result = validate(self.game, "3164500", self.policy)
        self.assertEqual(result["status"], "fingerprint_match_without_steam_metadata")

    def test_rejects_duplicate_key_and_escape(self):
        bad = self.root / "bad.acf"
        bad.write_text('"appstate" { "appid" "3164500" "APPID" "0" }')
        with self.assertRaises(SteamInputError):
            read_vdf(bad)
        self.policy["observed_inputs"][0]["files"] = {"../escape": "0" * 64}
        with self.assertRaises(SteamInputError):
            validate(self.game, "3164500", self.policy)


def device_macho(kind=2, platform=2):
    version = struct.pack("<6I", 0x32, 24, platform, 0x1B0200, 0x1B0200, 0)
    return struct.pack("<8I", 0xFEEDFACF, 0x0100000C, 0, kind, 1, len(version), 0, 0) + version


class PackageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="schedule package é ")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.app = self.root / "My app é.app"
        self.app.mkdir()
        self.output = self.root / "My build é.ipa"
        self.info = {"CFBundleIdentifier": "com.example.test", "CFBundleExecutable": "Example",
                     "CFBundleVersion": "1", "CFBundleShortVersionString": "0.1.0",
                     "MinimumOSVersion": "27.2", "CFBundleSupportedPlatforms": ["iPhoneOS"],
                     "CFBundlePackageType": "APPL"}
        (self.app / "Info.plist").write_bytes(plistlib.dumps(self.info))
        (self.app / "Example").write_bytes(device_macho())
        fw = self.app / "Frameworks/Unit.framework"
        fw.mkdir(parents=True)
        (fw / "Info.plist").write_bytes(plistlib.dumps({"CFBundleExecutable": "Unit"}))
        (fw / "Unit").write_bytes(device_macho(6))

    def test_repeatable_package_without_base_ipa(self):
        first = package(self.app, self.output)
        again = self.root / "repeat.ipa"
        second = package(self.app, again)
        self.assertEqual(first, second)
        self.assertEqual(first, verify(self.output))
        self.assertEqual(first["arm64_binaries"], 2)
        with self.assertRaisesRegex(PackageError, "already exists"):
            package(self.app, self.output)

    def test_invalid_platform_cleans_temporary_file(self):
        (self.app / "Example").write_bytes(device_macho(platform=7))
        with self.assertRaisesRegex(PackageError, "iOS device"):
            package(self.app, self.output)
        self.assertFalse(self.output.exists())
        self.assertEqual(list(self.root.glob(".schedule-ios-*")), [])

    def test_archive_path_and_payload_case_checks(self):
        with ZipFile(self.output, "w") as z:
            entry = ZipInfo("Payload/Example.app/../GameData/invalid")
            z.writestr(entry, b"invalid")
        with self.assertRaises(PackageError):
            verify(self.output)

    def test_refuse_external_data(self):
        (self.app / "GameData").mkdir()
        (self.app / "GameData" / "file.bin").write_bytes(b"external")
        with self.assertRaises(PackageError):
            package(self.app, self.output)
        self.assertFalse(self.output.exists())


if __name__ == "__main__":
    unittest.main()
