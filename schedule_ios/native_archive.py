"""Compile Unity-generated IL2CPP translation units to an iOS ARM64 archive.

This is a native-code stage, not a complete Unity build or IPA linker. Inputs,
Unity runtime libraries and Apple SDK components remain local and are never
copied into this repository.
"""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
from time import monotonic

from .dependencies import cache_lock
from .zig_tool import ensure_zig


EXPECTED_UNITY = "2022.3.62f2"
TARGET = "aarch64-ios.17.0"
EXCLUDED_ENV = {"SDKROOT", "DEVELOPER_DIR", "CPATH", "C_INCLUDE_PATH", "CPLUS_INCLUDE_PATH",
                "OBJC_INCLUDE_PATH", "LIBRARY_PATH", "COMPILER_PATH", "ZIG_LIBC"}


def sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _hash_tree(paths: tuple[Path, ...]) -> str:
    digest = hashlib.sha256()
    for root in paths:
        if root.is_symlink() or not root.is_dir():
            raise ValueError(f"Required compile input directory is missing: {root.name}")
        for item in sorted(root.rglob("*")):
            if item.is_symlink():
                raise ValueError("Symbolic links are not accepted in native compile inputs")
            if item.is_file() and item.suffix.lower() in {".h", ".hpp", ".hh", ".inc", ".inl"}:
                relative = item.relative_to(root).as_posix().encode("utf-8")
                digest.update(len(relative).to_bytes(4, "big"))
                digest.update(relative)
                digest.update(bytes.fromhex(sha256(item)))
    return digest.hexdigest()


@dataclass(frozen=True)
class NativeLayout:
    export: Path
    generated: Path
    runtime: Path
    baselib: Path
    zig_headers: Path
    sources: tuple[Path, ...]


def inspect_export(export: Path, zig: Path) -> NativeLayout:
    if os.name != "nt":
        raise ValueError("IL2CPP ARM64 iOS archive compilation must run on Windows")
    if export.is_symlink():
        raise ValueError("Symbolic links are not accepted for the Unity export root")
    export = export.resolve(strict=True)
    if not export.is_dir():
        raise ValueError("Select the root of a complete Unity iOS export")
    il2cpp = export / "Il2CppOutputProject"
    generated = il2cpp / "Source" / "il2cppOutput"
    runtime = il2cpp / "IL2CPP" / "libil2cpp"
    baselib = il2cpp / "IL2CPP" / "external" / "baselib"
    zig_headers = zig.resolve().parent / "lib" / "libc" / "include" / "any-darwin-any"
    if not all(path.is_dir() for path in (generated, runtime, baselib, zig_headers)):
        raise ValueError("The selected Unity export or Zig distribution is incomplete")
    sources = tuple(sorted((path for path in generated.iterdir()
                            if path.is_file() and path.suffix.lower() in {".c", ".cpp"}),
                           key=lambda path: path.name.casefold()))
    if any(path.is_symlink() for path in sources):
        raise ValueError("Symbolic links are not accepted for IL2CPP source units")
    if not sources or len({path.name.casefold() for path in sources}) != len(sources):
        raise ValueError("IL2CPP output has no source units or contains ambiguous filenames")
    return NativeLayout(export, generated, runtime, baselib, zig_headers, sources)


def _cache_key(layout: NativeLayout, zig: Path, version: str) -> str:
    header_roots = (layout.generated, layout.runtime, layout.baselib / "Include",
                    layout.baselib / "Platforms" / "IOS" / "Include",
                    zig.parent / "lib" / "libc" / "include" / "any-darwin-any")
    source_hashes = [(path.name, sha256(path)) for path in layout.sources]
    material = {
        "schema": 1,
        "unity": EXPECTED_UNITY,
        "target": TARGET,
        "zig": version,
        "sources": source_hashes,
        "headers": _hash_tree(header_roots),
        "flags": ["-Os", "-ffreestanding", "-fno-sanitize=undefined", "C++17", "C11",
                  "-fexceptions", "-fno-rtti", "IL2CPP_TARGET_IOS", "RUNTIME_IL2CPP"],
    }
    return hashlib.sha256(json.dumps(material, sort_keys=True).encode()).hexdigest()


def _run_zig(exe: Path, args: list[str], cwd: Path, env: dict[str, str], timeout=180) -> str:
    result = subprocess.run([str(exe), *args], cwd=cwd, env=env, capture_output=True,
                            text=True, encoding="utf-8", errors="replace", timeout=timeout)
    if result.returncode:
        detail = (result.stderr or result.stdout).strip().splitlines()
        raise ValueError("Zig command failed: " + "\n".join(detail[-30:]))
    return result.stdout


def _is_arm64_macho(path: Path) -> bool:
    with path.open("rb") as stream:
        header = stream.read(8)
    return len(header) == 8 and header[:4] == b"\xcf\xfa\xed\xfe" and int.from_bytes(
        header[4:8], "little") == 0x0100000C


def compile_archive(export: Path, portable_root: Path, output: Path,
                    selected_zig: Path | None = None, workers: int | None = None) -> dict:
    """Compile every top-level IL2CPP-generated C/C++ unit and cache the archive."""
    if os.name != "nt":
        raise ValueError("The Windows native archive stage cannot run on this host")
    if export.is_symlink():
        raise ValueError("Symbolic links are not accepted for the Unity export root")
    if output.is_symlink():
        raise ValueError("Symbolic links are not accepted for the archive output")
    export = export.resolve(strict=True)
    if not export.is_dir():
        raise ValueError("Select the root of a complete Unity iOS export")
    il2cpp = export / "Il2CppOutputProject"
    generated = il2cpp / "Source" / "il2cppOutput"
    if (not generated.is_dir() or not (il2cpp / "IL2CPP" / "libil2cpp").is_dir()
            or not (il2cpp / "IL2CPP" / "external" / "baselib").is_dir()
            or not any(path.suffix.lower() in {".c", ".cpp"} for path in generated.iterdir())):
        raise ValueError("Selected export has no Unity-generated IL2CPP sources and runtime headers")
    portable_root = portable_root.resolve()
    output = output.resolve()
    if output == portable_root or output.is_relative_to(export):
        raise ValueError("Native output must be separate from the export input")
    if output.exists():
        raise ValueError("Choose a new native archive output path; existing files are preserved")
    if workers is not None and not 1 <= workers <= 16:
        raise ValueError("Worker count must be between 1 and 16")
    exe, tool_report = ensure_zig(portable_root, selected_zig)
    layout = inspect_export(export, exe)
    version = tool_report["version"]
    key = _cache_key(layout, exe, version)
    cache = portable_root / "Cache" / "Native" / key
    archive = cache / "GameAssembly.a"
    receipt = cache / "receipt.json"
    lock_root = portable_root / "Cache" / "Native"
    lock_root.mkdir(parents=True, exist_ok=True)

    with cache_lock(lock_root):
        if output.exists():
            raise ValueError("Choose a new native archive output path; existing files are preserved")
        if archive.is_file() and receipt.is_file():
            existing = json.loads(receipt.read_text(encoding="utf-8"))
            if (existing.get("cache_key") == key and existing.get("sha256") == sha256(archive)
                    and existing.get("source_count") == len(layout.sources)):
                output.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(archive, output)
                return {**existing, "status": "cached", "archive": str(output),
                        "tool": tool_report, "final_link_performed": False}

        started = monotonic()
        staging = cache.with_name(key + ".building")
        if staging.exists():
            shutil.rmtree(staging)
        staging.mkdir(parents=True)
        local_cache = portable_root / "Cache" / "ZigWork"
        local_cache.mkdir(parents=True, exist_ok=True)
        env = {name: value for name, value in os.environ.items()
               if name.upper() not in EXCLUDED_ENV}
        env.update(ZIG_GLOBAL_CACHE_DIR=str(local_cache), ZIG_LOCAL_CACHE_DIR=str(local_cache))
        base_flags = ["-target", TARGET, "-Os", "-fno-sanitize=undefined", "-ffreestanding",
                      "-I", str(layout.runtime), "-I", str(layout.runtime / "pch"),
                      "-I", str(layout.generated), "-I", str(layout.baselib / "Include"),
                      "-I", str(layout.baselib / "Platforms" / "IOS" / "Include"),
                      "-isystem", str(layout.zig_headers), "-DBASELIB_INLINE_NAMESPACE=il2cpp_baselib",
                      "-DIL2CPP_TARGET_IOS=1", "-DRUNTIME_IL2CPP=1", "-DUNITY_VERSION_VER=2022",
                      "-DUNITY_VERSION_MAJ=3", "-DUNITY_VERSION_MIN=62"]
        started_compile = monotonic()

        def compile_one(source: Path) -> tuple[str, Path]:
            obj = staging / (source.name + ".o")
            cpp = source.suffix.lower() == ".cpp"
            flags = ["-std=c++17" if cpp else "-std=c11", *base_flags]
            args = (["c++"] if cpp else ["cc"]) + flags
            if cpp:
                args += ["-fexceptions", "-fno-rtti"]
            args += ["-c", str(source), "-o", str(obj)]
            _run_zig(exe, args, staging, env)
            if not _is_arm64_macho(obj):
                raise ValueError(f"Compiler output is not an ARM64 Mach-O object: {source.name}")
            return source.name, obj

        count = workers or min(4, max(1, (os.cpu_count() or 2) - 1))
        with ThreadPoolExecutor(max_workers=count) as pool:
            compiled = list(pool.map(compile_one, layout.sources))
        compile_seconds = round(monotonic() - started_compile, 3)
        staged_archive = staging / "GameAssembly.a"
        _run_zig(exe, ["ar", "rcsD", str(staged_archive), *(str(obj) for _, obj in compiled)], staging, env)
        members = _run_zig(exe, ["ar", "t", str(staged_archive)], staging, env).splitlines()
        expected_members = [obj.name for _, obj in compiled]
        if members != expected_members:
            raise ValueError("Archive member list does not exactly match compiled IL2CPP units")
        manifest = {
            "schema": 1,
            "cache_key": key,
            "status": "compiled",
            "unity_reference": EXPECTED_UNITY,
            "target": TARGET,
            "compiler": f"Zig {version}",
            "source_count": len(layout.sources),
            "archive_bytes": staged_archive.stat().st_size,
            "sha256": sha256(staged_archive),
            "compile_seconds": compile_seconds,
            "elapsed_seconds": round(monotonic() - started, 3),
            "source_inventory_sha256": hashlib.sha256(json.dumps(
                [(name, sha256(path)) for name, path in zip((name for name, _ in compiled), layout.sources)],
                separators=(",", ":")).encode()).hexdigest(),
            "final_link_performed": False,
            "limitation": "Requires the matching Unity runtime, metadata, and authorized iOS SDK/link stage.",
        }
        (staging / "receipt.json").write_text(json.dumps(manifest, sort_keys=True, indent=2) + "\n",
                                              encoding="utf-8")
        for _, obj in compiled:
            obj.unlink()
        if cache.exists():
            shutil.rmtree(cache)
        staging.replace(cache)
        output.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(archive, output)
        return {**manifest, "status": "compiled", "archive": str(output), "tool": tool_report}
