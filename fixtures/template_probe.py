"""Game-free test of the template boundary with two original native fixtures."""

import hashlib
import json
from pathlib import Path
import plistlib
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from schedule_ios.ipa import PackageError, ios_macho, package

PREFIX = "Payload/Fixture.app/"
MEMBERS = {"Info.plist", "Fixture", "Template.json"}


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def assemble(template, approved, guest, data, output):
    if sha(template) != approved["sha256"]:
        raise ValueError("Template SHA-256 mismatch")
    with data.open("rb") as stream:
        data_hash = hashlib.file_digest(stream, "sha256").hexdigest()
    with TemporaryDirectory(prefix="template assembly ") as work:
        app = Path(work) / "Fixture.app"
        app.mkdir()
        with ZipFile(template) as source:
            names = source.namelist()
            if sorted(names) != sorted(PREFIX + name for name in MEMBERS):
                raise ValueError("Template contents outside the approved fixture inventory")
            marker = json.loads(source.read(PREFIX + "Template.json"))
            if marker != {"format": 1, "source": approved["source"],
                          "data_sha256": data_hash}:
                raise ValueError("Template source or fixture data mismatch")
            for name in MEMBERS:
                (app / name).write_bytes(source.read(PREFIX + name))
        with guest.open("rb") as stream:
            ios_macho(stream, 6)
            stream.seek(0)
            (app / "FixtureGuest.dylib").write_bytes(stream.read())
        return package(app, output)


def build_fixtures(llvm, work):
    source = {
        "shell": "int main(void) { return 0; }\n",
        "guest": "int fixture_guest(void) { return 57; }\n",
    }
    for stem, code in source.items():
        (work / (stem + ".c")).write_text(code, encoding="utf-8")
        subprocess.run([str(llvm / "clang.exe"), "-target", "arm64-apple-ios17.0",
                        "-ffreestanding", "-c", stem + ".c", "-o", stem + ".o"],
                       cwd=work, check=True)
    base = [str(llvm / "ld64.lld.exe"), "-arch", "arm64",
            "-platform_version", "ios", "17.0", "17.0"]
    subprocess.run(base + ["-e", "_main", "shell.o", "-o", "Fixture"], cwd=work, check=True)
    subprocess.run(base + ["-dylib", "-install_name", "@rpath/FixtureGuest.dylib",
                           "guest.o", "-o", "FixtureGuest.dylib"], cwd=work, check=True)
    return hashlib.sha256(json.dumps(source, sort_keys=True).encode()).hexdigest()


def exercise(llvm, saved_template=None):
    with TemporaryDirectory(prefix="Schedule template café ") as directory:
        work = Path(directory)
        source = build_fixtures(llvm, work)
        app = work / "Fixture.app"
        app.mkdir()
        (work / "Fixture").replace(app / "Fixture")
        (app / "Info.plist").write_bytes(plistlib.dumps({
            "CFBundleIdentifier": "org.example.templatefixture",
            "CFBundleExecutable": "Fixture", "CFBundleShortVersionString": "0.1.0",
            "CFBundleVersion": "1", "CFBundlePackageType": "APPL",
            "MinimumOSVersion": "17.0", "CFBundleSupportedPlatforms": ["iPhoneOS"],
        }))
        data = work / "local sidecar.txt"
        data.write_text("Original fixture data", encoding="utf-8")
        (app / "Template.json").write_text(json.dumps(
            {"format": 1, "source": source, "data_sha256": sha(data)}), encoding="utf-8")
        template = work / "Fixture-template.ipa"
        template_result = package(app, template)
        approved = {"sha256": template_result["sha256"], "source": source}
        guest = work / "FixtureGuest.dylib"
        before = sha(data)
        result = assemble(template, approved, guest, data, work / "Full.ipa")
        repeat = assemble(template, approved, guest, data, work / "App-only.ipa")
        assert result == repeat and sha(data) == before
        assert template_result["arm64_binaries"] == 1 and result["arm64_binaries"] == 2

        def reject(template_arg, approval, guest_arg, data_arg, expected):
            out = work / "Rejected.ipa"
            try:
                assemble(template_arg, approval, guest_arg, data_arg, out)
            except (ValueError, PackageError) as error:
                if expected not in str(error):
                    raise
            else:
                raise AssertionError("Invalid template input was accepted")
            assert not out.exists()

        reject(template, {**approved, "sha256": "0" * 64}, guest, data, "SHA-256")
        reject(template, {**approved, "source": "0" * 64}, guest, data, "source")
        incompatible = work / "InvalidGuest.bin"
        incompatible.write_bytes(b"MZ" + bytes(128))
        reject(template, approved, incompatible, data, "Mach-O")
        data.write_text("incompatible fixture data", encoding="utf-8")
        reject(template, approved, guest, data, "data mismatch")
        if saved_template is not None:
            with saved_template.open("xb") as output:
                output.write(template.read_bytes())
        print(json.dumps({"template": template_result, "assembled_fixture": result,
                          "repeat_identical": True, "negative_checks": 4}, indent=2))


if __name__ == "__main__":
    exercise(Path(sys.argv[1]), Path(sys.argv[2]) if len(sys.argv) == 3 else None)
