import json
from pathlib import Path
import struct
import tempfile
import unittest
from io import BytesIO
from unittest.mock import patch
from zipfile import ZipFile

from schedule_ios import native_archive
from schedule_ios.zig_tool import DOWNLOAD_BYTES, SHA256, VERSION


ROOT = Path(__file__).resolve().parents[1]


class NativeArchiveTests(unittest.TestCase):
    def test_pinned_zig_manifest_matches_acquired_tool(self):
        manifest = json.loads((ROOT / "native-tools.json").read_text(encoding="utf-8"))
        pin = manifest["tools"]["zig"]
        self.assertEqual((pin["version"], pin["sha256"], pin["download_bytes"]),
                         (VERSION, SHA256, DOWNLOAD_BYTES))
        self.assertEqual(pin["url"].split("/")[2], "ziglang.org")
        self.assertEqual(pin["installed_bytes"], 378964486)

    def test_accepts_only_arm64_mach_o_object_headers(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "arm64.o"
            path.write_bytes(struct.pack("<II", 0xFEEDFACF, 0x0100000C))
            self.assertTrue(native_archive._is_arm64_macho(path))
            path.write_bytes(struct.pack("<II", 0xFEEDFACF, 0x01000007))
            self.assertFalse(native_archive._is_arm64_macho(path))
            path.write_bytes(b"not an object")
            self.assertFalse(native_archive._is_arm64_macho(path))

    def test_zig_install_requires_expected_archive_layout_and_rejects_traversal(self):
        from schedule_ios.zig_tool import DIRECTORY, _safe_extract
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            archive = root / "good.zip"
            install = root / "Dependencies/Zig/0.17.1"
            with ZipFile(archive, "w") as zipped:
                zipped.writestr(f"{DIRECTORY}/zig.exe", b"compiler")
                zipped.writestr(f"{DIRECTORY}/lib/libc/include/any-darwin-any/string.h", b"header")
            _safe_extract(archive, install)
            self.assertTrue((install / "zig.exe").is_file())
            self.assertTrue((install / "lib/libc/include/any-darwin-any/string.h").is_file())

            bad = root / "bad.zip"
            with ZipFile(bad, "w") as zipped:
                zipped.writestr(f"{DIRECTORY}/../outside.txt", b"unsafe")
            with self.assertRaisesRegex(ValueError, "Unexpected path"):
                _safe_extract(bad, root / "other-install")
            self.assertFalse((root / "outside.txt").exists())

    def test_zig_download_resumes_and_checks_digest(self):
        import hashlib
        from schedule_ios import zig_tool

        class Response(BytesIO):
            def __init__(self, data, status, headers=None):
                super().__init__(data)
                self.status = status
                self.headers = headers or {}

        payload = b"pinned compiler archive"
        sha = hashlib.sha256(payload).hexdigest()
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            partial, complete = root / "tool.partial", root / "tool.zip"
            with (patch.object(zig_tool, "DOWNLOAD_BYTES", len(payload)),
                  patch.object(zig_tool, "SHA256", sha),
                  patch.object(zig_tool, "URL", "https://ziglang.org/tool.zip"),
                  patch.object(zig_tool, "build_opener", return_value=type("Opener", (), {
                      "open": lambda _, request, timeout: Response(payload[:7], 200)
                  })())):
                with self.assertRaisesRegex(ValueError, "interrupted"):
                    zig_tool._download(partial, complete)

            class ResumeOpener:
                def open(self, request, timeout):
                    self.range = request.headers.get("Range")
                    return Response(payload[7:], 206,
                                    {"Content-Range": f"bytes 7-{len(payload)-1}/{len(payload)}"})

            opener = ResumeOpener()
            with (patch.object(zig_tool, "DOWNLOAD_BYTES", len(payload)),
                  patch.object(zig_tool, "SHA256", sha),
                  patch.object(zig_tool, "URL", "https://ziglang.org/tool.zip"),
                  patch.object(zig_tool, "build_opener", return_value=opener)):
                self.assertEqual(zig_tool._download(partial, complete), complete)
            self.assertEqual(opener.range, "bytes=7-")
            self.assertEqual(complete.read_bytes(), payload)

    @unittest.skipIf(__import__("os").name == "nt", "host guard is exercised by Windows build validation")
    def test_native_compilation_refuses_non_windows_host(self):
        with self.assertRaisesRegex(ValueError, "cannot run on this host"):
            native_archive.compile_archive(Path("fixture"), Path("portable"), Path("out.a"))


if __name__ == "__main__":
    unittest.main()
