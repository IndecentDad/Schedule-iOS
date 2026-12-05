import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from schedule_ios.gamedata import BUNDLES, PROFILE, verify_gamedata


class GameDataTests(unittest.TestCase):
    def write_archive(self, path, extra=False, bad_magic=False):
        manifest = dict(PROFILE)
        contents = b"WrongFS\0" if bad_magic else b"UnityFS\0fixture"
        with ZipFile(path, "w") as output:
            for field, name in BUNDLES.items():
                manifest[field] = name
                manifest[field.removesuffix("File") + "Bytes"] = len(contents)
                output.writestr(f"GameData/Bundles/{name}", contents)
            output.writestr("GameData/Manifest.json", json.dumps(manifest))
            if extra:
                output.writestr("GameData/../invalid", b"extra")

    def test_streams_both_expected_bundles(self):
        with TemporaryDirectory() as root:
            path = Path(root) / "Game Data.zip"
            self.write_archive(path)
            result = verify_gamedata(path)
            self.assertEqual(set(result["bundles"]), set(BUNDLES.values()))
            self.assertEqual(len(result["sha256"]), 64)

    def test_rejects_unexpected_entries_and_wrong_bundle_format(self):
        with TemporaryDirectory() as root:
            path = Path(root) / "Game Data.zip"
            self.write_archive(path, extra=True)
            with self.assertRaisesRegex(ValueError, "Unexpected or duplicate"):
                verify_gamedata(path)
            self.write_archive(path, bad_magic=True)
            with self.assertRaisesRegex(ValueError, "UnityFS"):
                verify_gamedata(path)
