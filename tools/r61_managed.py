"""Replay the R60g four-job managed build against an isolated production export."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import struct
import subprocess

MANAGED = "Library/Bee/artifacts/iOS/ManagedStripped"
ACTIONS = {
    "UnityLinker": "Data/il2cpp/build/deploy/UnityLinker.exe",
    "IL2CPP_CodeGen": "Data/il2cpp/build/deploy/il2cpp.exe",
    "ICallRegistrationGenerator": "Data/MonoBleedingEdge/bin/mono",
    "ClassRegistrationGenerator": "Data/Tools/netcorerun/netcorerun.exe",
}


def windows_args(command):
    import ctypes
    split = ctypes.windll.shell32.CommandLineToArgvW
    split.argtypes = (ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_int))
    split.restype = ctypes.POINTER(ctypes.c_wchar_p)
    count = ctypes.c_int()
    argv = split(command, ctypes.byref(count))
    if not argv:
        raise ValueError("Invalid Bee command line")
    try:
        return [argv[i] for i in range(count.value)]
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.cast(argv, ctypes.c_void_p))


def set_option(text, option, target):
    pattern = r'(?<!\S)' + re.escape(option) + r'=(?:"[^"]+"|\S+)'
    text, count = re.subn(pattern, lambda _: f'{option}="{target.as_posix()}"', text)
    if count != 1:
        raise ValueError(f"Expected exactly one {option} in the captured response")
    return text


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def replay(project, editor, work, out):
    log = (work / "export.log").read_text(encoding="utf-8", errors="replace")
    names = set(re.findall(r"Player[0-9a-f]+\.dag", log))
    if len(names) != 1:
        raise ValueError(f"Expected one production Bee graph in the export log, got {sorted(names)}")
    graph = work / "Capture/Library/Bee" / (names.pop() + ".json")
    nodes = json.loads(graph.read_text(encoding="utf-8-sig"))["Nodes"]
    commands = {}
    linker_node = None
    for name, executable in ACTIONS.items():
        matches = [node for node in nodes if node["Annotation"].startswith(name + " ")]
        if len(matches) != 1:
            raise ValueError(f"Expected one Bee job for {name}")
        command = windows_args(matches[0]["Action"])
        if Path(command[0]).resolve() != (editor / executable).resolve():
            raise ValueError(f"Unexpected executable for {name}")
        commands[name] = command
        if name == "UnityLinker":
            linker_node = matches[0]

    staging_suffix = "Temp/StagingArea/Data/Managed"
    original_staging = project / staging_suffix
    capture = work / "Capture" / staging_suffix
    required = ("EditorToUnityLinkerData.json", "MethodsToPreserve.xml", "TypesInScenes.xml", "SerializedTypes.xml")
    for name in required:
        if not (capture / name).is_file():
            raise ValueError(f"Production capture is missing {name}")
    managed_inputs = []
    for entry in linker_node["Inputs"]:
        source = (project / entry).resolve()
        if source.suffix.lower() != ".dll":
            continue
        if source.is_relative_to(project):
            relative = source.relative_to(project)
            saved = work / "Capture" / relative
            if not saved.is_file():
                saved.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, saved)
            managed_inputs.append({"path": relative.as_posix(), "sha256": digest(saved)})
        elif source.is_relative_to(editor):
            managed_inputs.append({"unity_path": source.relative_to(editor).as_posix(),
                                   "sha256": digest(source)})
        else:
            raise ValueError(f"Unexpected managed dependency outside the project and Unity: {source.name}")
    if not any(row.get("path", "").endswith("/Assembly-CSharp.dll") for row in managed_inputs):
        raise ValueError("No prepared Assembly-CSharp.dll was found in the production linker graph")
    (work / "Capture/managed-inputs.json").write_text(json.dumps(managed_inputs, indent=2), encoding="utf-8")

    out.mkdir()
    linked, cpp, data = (out / name for name in ("Linked", "Cpp", "Data"))
    for folder in (linked, cpp, data, cpp / "Symbols"):
        folder.mkdir()

    def relocate(text):
        text = text.replace("\\", "/")
        # Normalize absolute and relative Bee paths before changing roots.
        for old, new in ((original_staging.as_posix(), capture.as_posix()),
                         ((project / MANAGED).as_posix(), linked.as_posix())):
            text = text.replace(old, new)
        return re.sub(r'(?<![/\w])' + re.escape(MANAGED) + '/', lambda _: linked.as_posix() + '/', text)

    def run(name, args):
        with (out / (name + ".log")).open("xb") as logfile:
            subprocess.run(args, cwd=project, stdin=subprocess.DEVNULL, stdout=logfile,
                           stderr=subprocess.STDOUT, check=True, timeout=900)

    def rsp(name):
        exe, argument = commands[name]
        if not argument.startswith("@"):
            raise ValueError(f"Expected a response file for {name}")
        path = work / "Capture" / (project / argument[1:]).resolve().relative_to(project)
        shutil.copy2(path, out / (name + ".original.rsp"))
        return exe, relocate(path.read_text(encoding="utf-8-sig"))

    exe, arguments = rsp("UnityLinker")
    arguments = set_option(arguments, "--out", linked)
    arguments = set_option(arguments, "--profiler-output-file", out / "linker-trace.json")
    path = out / "UnityLinker.rsp"
    path.write_text(arguments, encoding="utf-8")
    run("UnityLinker", [exe, "@" + str(path)])

    exe, arguments = rsp("IL2CPP_CodeGen")
    for option, path in (("--generatedcppdir", cpp), ("--symbols-folder", cpp / "Symbols"),
                         ("--data-folder", data), ("--profiler-output-file", out / "codegen-trace.json")):
        arguments = set_option(arguments, option, path)
    path = out / "IL2CPP_CodeGen.rsp"
    path.write_text(arguments, encoding="utf-8")
    run("IL2CPP_CodeGen", [exe, "@" + str(path)])

    mono, writer, *args = commands["ICallRegistrationGenerator"]
    if Path(writer).resolve() != (editor / "Data/Tools/InternalCallRegistrationWriter/InternalCallRegistrationWriter.exe").resolve():
        raise ValueError("Unexpected internal-call registration writer")
    args = [f"-output={cpp / 'UnityICallRegistration.cpp'}" if arg.startswith("-output=") else relocate(arg)
            for arg in args]
    run("ICallRegistrationGenerator", [str(Path(mono).with_suffix(".exe")), writer, *args])

    host, player_program, *args, info = commands["ClassRegistrationGenerator"]
    if Path(player_program).resolve() != (editor / "Data/PlaybackEngines/iOSSupport/iOSPlayerBuildProgram.exe").resolve():
        raise ValueError("Unexpected iOS class registration program")
    info = json.loads((work / "Capture" / (project / info).resolve().relative_to(project)).read_text(encoding="utf-8-sig"))

    def remap(value):
        if isinstance(value, str):
            if value.replace("\\", "/").endswith("/UnityClassRegistration.cpp"):
                return (cpp / "UnityClassRegistration.cpp").as_posix()
            return relocate(value) if any(token in value for token in ("StagingArea", "ManagedStripped")) else value
        if isinstance(value, list):
            return [remap(item) for item in value]
        if isinstance(value, dict):
            return {key: remap(item) for key, item in value.items()}
        return value

    invocation = out / "ClassRegistration.info"
    invocation.write_text(json.dumps(remap(info)), encoding="utf-8")
    run("ClassRegistrationGenerator", [host, player_program, *args, str(invocation)])
    metadata, = data.rglob("global-metadata.dat")
    with metadata.open("rb") as stream:
        if struct.unpack("<II", stream.read(8)) != (0xFAB11BAF, 31):
            raise ValueError("Unexpected production IL2CPP metadata header")
    for name in ("UnityClassRegistration.cpp", "UnityICallRegistration.cpp",
                 "Il2CppCodeRegistration.cpp", "Il2CppMetadataRegistration.c"):
        if not (cpp / name).stat().st_size:
            raise ValueError(f"Missing registration output: {name}")
    control, = (work / "Export/Data").rglob("global-metadata.dat")
    if digest(control) != digest(metadata):
        raise ValueError("Standalone metadata differs from the fresh Unity export")
    (out / "managed.complete").write_text(digest(metadata) + "\n", encoding="ascii")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("project", "editor", "work", "output"):
        parser.add_argument("--" + field, required=True, type=lambda value: Path(value).resolve())
    args = parser.parse_args()
    replay(args.project, args.editor, args.work, args.output)


if __name__ == "__main__":
    main()
