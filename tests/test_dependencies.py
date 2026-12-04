import hashlib
from http.client import IncompleteRead
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from schedule_ios.dependencies import Artifact, cache_lock, download, ensure_cache, find_unity, paths, plan, prune


class Response(BytesIO):
    def __init__(self, contents, status=200, headers=None):
        super().__init__(contents)
        self.status = status
        self.headers = headers or {}


class WindowsDependenciesTests(unittest.TestCase):
    def setUp(self):
        workspace = TemporaryDirectory(prefix="schedule café ")
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name)
        self.cache = ensure_cache(self.root)
        self.payload = b"original test payload"
        self.item = Artifact("unity-editor", "https://download.unity3d.com/fixture.exe",
                             hashlib.sha256(self.payload).hexdigest(), len(self.payload), 41)

    def test_interrupt_resume_and_reuse(self):
        _, partial = paths(self.cache, self.item)
        with cache_lock(self.cache):
            with self.assertRaisesRegex(ValueError, "Interrupted"):
                download(self.cache, self.item, lambda req: Response(self.payload[:5]))
            self.assertEqual(partial.read_bytes(), self.payload[:5])

            def remaining(request):
                self.assertEqual(request.headers["Range"], "bytes=5-")
                return Response(self.payload[5:], 206, {"Content-Range": f"bytes 5-{len(self.payload)-1}/{len(self.payload)}"})

            complete = download(self.cache, self.item, remaining)
            self.assertEqual(complete.read_bytes(), self.payload)
            self.assertFalse(partial.exists())
            self.assertEqual(download(self.cache, self.item, lambda req: self.fail("unexpected download")), complete)

    def test_full_response_restarts_and_checksum_failure_recovers(self):
        complete, partial = paths(self.cache, self.item)
        partial.write_bytes(b"bad")
        with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
            download(self.cache, self.item, lambda req: Response(b"x" * len(self.payload)))
        self.assertFalse(complete.exists())
        self.assertFalse(partial.exists())
        self.assertEqual(download(self.cache, self.item, lambda req: Response(self.payload)), complete)

    def test_retains_last_fragment_on_incomplete_read(self):
        _, partial = paths(self.cache, self.item)

        class DroppedConnection(Response):
            def read(self, amount=-1):
                raise IncompleteRead(b"original", 8)

        with self.assertRaisesRegex(ValueError, "Interrupted"):
            download(self.cache, self.item, lambda req: DroppedConnection(b""))
        self.assertEqual(partial.read_bytes(), b"original")

    def test_wrong_range_leaves_partial_intact(self):
        _, partial = paths(self.cache, self.item)
        partial.write_bytes(self.payload[:5])
        with self.assertRaisesRegex(ValueError, "response range"):
            download(self.cache, self.item, lambda req: Response(self.payload[5:], 206))
        self.assertEqual(partial.read_bytes(), self.payload[:5])

    def test_prune_only_obsolete_managed_artifacts(self):
        current, _ = paths(self.cache, self.item)
        obsolete = self.cache / ("a" * 64 + ".exe")
        unknown = self.cache / "notes.txt"
        for f in (obsolete, current, unknown):
            f.write_bytes(self.payload)
        self.assertEqual(prune(self.cache, [self.item]), [obsolete.name])
        self.assertTrue(current.exists() and unknown.exists())

    def test_reuses_matching_editor_and_requires_matching_module(self):
        editor = self.root / "Editor" / "Unity.exe"
        editor.parent.mkdir()
        editor.touch()
        marker = editor.parent / "IL2CPP.exe"
        marker.write_bytes(self.payload)
        module = editor.parent / "iOS.dll"
        module.write_bytes(b"wrong version")
        pin = {"version": "fixture", "product_version": "fixture",
               "core_marker": [marker.name, self.item.sha256],
               "ios_markers": {module.name: self.item.sha256}}
        with (patch("schedule_ios.dependencies.sys.platform", "win32"),
              patch("schedule_ios.dependencies.editor_version", return_value="fixture")):
            self.assertEqual(find_unity(pin, self.root, editor), (editor.resolve(), False))
            module.write_bytes(self.payload)
            self.assertEqual(find_unity(pin, self.root, editor), (editor.resolve(), True))
            report = plan(self.root, pin, [self.item], editor)
            self.assertEqual((report["download_bytes"], report["estimated_install_bytes"]), (0, 0))

    def test_install_uses_vendor_signature_and_portable_target(self):
        from schedule_ios.dependencies import install_portable
        portable = self.root / "Dependencies" / "Unity" / "fixture" / "Editor" / "Unity.exe"
        cached, _ = paths(self.cache, self.item)
        pin = {"version": "fixture"}
        ios_item = Artifact("unity-ios", self.item.url, "a" * 64, 5, 8)
        with (patch("schedule_ios.dependencies.sys.platform", "win32"),
              patch("schedule_ios.dependencies.find_unity",
                    side_effect=[(None, False), (None, False), (None, False),
                                 (portable, False), (portable, True)]),
              patch("schedule_ios.dependencies.download", return_value=cached) as acquire,
              patch("schedule_ios.dependencies.check_publisher") as signer,
              patch("schedule_ios.dependencies.subprocess.run") as launch):
            install_portable(self.root, self.cache, pin, [ios_item, self.item], None)
        self.assertEqual([row.args[1].id for row in acquire.call_args_list], ["unity-editor", "unity-ios"])
        self.assertEqual(signer.call_count, 2)
        self.assertTrue(all(row.args[0].endswith(" /D=" + str(portable.parent.parent))
                            for row in launch.call_args_list))
