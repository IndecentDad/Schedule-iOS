"""Windows IL2CPP smoke export using the independently authored fixture."""

from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic

from .dependencies import find_unity


def export_fixture(source: Path, root: Path, pin: dict, editor: Path | None) -> dict:
    if sys.platform != "win32":
        raise ValueError("The alpha fixture export requires the pinned Windows Unity Editor")
    unity, ios = find_unity(pin, root, editor)
    if unity is None or not ios:
        raise ValueError("Select Unity 2022.3.62f2 with matching iOS Build Support")
    root = root.resolve()
    workspace = root / "Workspace"
    logs = root / "Logs"
    for directory in (workspace, logs):
        if directory.resolve() != directory:
            raise ValueError("The workspace and logs must stay inside the companion directory")
        directory.mkdir(parents=True, exist_ok=True)
    start = monotonic()
    with TemporaryDirectory(prefix="original-export-", dir=workspace) as temporary:
        project = Path(temporary)
        for name in ("Assets", "Packages", "ProjectSettings"):
            shutil.copytree(source / name, project / name)
        log = logs / (project.name + ".log")
        print(f"Building original Unity fixture. Editor log: {log}", file=sys.stderr, flush=True)
        result = subprocess.run(
            [str(unity), "-batchmode", "-nographics", "-quit", "-projectPath", str(project),
             "-buildTarget", "iOS", "-executeMethod", "ExportFixture.Run", "-logFile", str(log)],
            cwd=project,
        )
        exported = project / "Export"
        cpp = [file for file in exported.rglob("*.cpp") if "il2cppOutput" in file.parts]
        metadata = list(exported.rglob("global-metadata.dat"))
        if (result.returncode or not cpp or not metadata or
                not (exported / "Unity-iPhone.xcodeproj" / "project.pbxproj").is_file() or
                not (project / "Bundle" / "fixture-scene").is_file()):
            raise ValueError(f"Original fixture export failed. See {log}")
        return {"fixture": "original test scene", "seconds": round(monotonic() - start, 2),
                "il2cpp_cpp_files": len(cpp), "il2cpp_metadata_bytes": sum(f.stat().st_size for f in metadata),
                "export_bytes": sum(f.stat().st_size for f in exported.rglob("*") if f.is_file()),
                "scene_bundle_bytes": (project / "Bundle" / "fixture-scene").stat().st_size,
                "editor_log": str(log), "playable_ipa": False}
