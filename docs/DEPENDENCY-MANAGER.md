# Windows dependency manager prototype

The Unity installer controls described below remain for reproducing the original test-scene fixture in a licensed developer environment. They are not part of the intended end-user retail build, and the project does not provide or activate a Unity license. The R60k Zig compiler is a separate, portable dependency managed by `compile-il2cpp-archive`; it does not replace Unity export, managed stripping/code generation, Apple SDK inputs, Unity runtime libraries, GameData conversion or final IPA linking.

The portable root owns the installer cache under Cache/UnityDownloads and the optional Unity installation under Dependencies/Unity/2022.3.62f2. The development CLI uses Python 3.11 or newer. The Windows alpha includes a native launcher and an embedded Python runtime.

```powershell
python -m schedule_ios dependencies plan --root "D:\Schedule iOS"
python -m schedule_ios dependencies plan --root "D:\Schedule iOS" --unity-editor "D:\Tools\Unity\Editor\Unity.exe"
python -m schedule_ios dependencies fetch --root "D:\Schedule iOS"
python -m schedule_ios dependencies install --root "D:\Schedule iOS"
python -m schedule_ios dependencies prune --root "D:\Schedule iOS"
```

Plan an installation before fetching. The estimate reports installer transfer and installed bytes separately. It excludes installer scratch files and later build workspaces. Reuse checks use Windows file-version metadata and fingerprints for the IL2CPP executable and iOS build module. Fetch uses only the official pinned Unity HTTPS host, resumes from range-validated partial downloads and checks exact byte counts and SHA-256 before promoting the cache entry. Prune removes obsolete installer entries managed inside this cache. It preserves the current installer pins, the Editor, project directories and data.

Install uses Unity's documented command-line installers and checks Windows Authenticode before execution. The install path is limited to the portable Unity directory. A compatible selected external Editor is reusable. Add missing modules to an external installation through Unity's tooling. An incomplete or unverified Editor directory is preserved for repair, with installer downloads retained. Unity may require elevation and stores licensing and some installer state through its normal system facilities. The prototype does not supply a Unity license. [Unity installer documentation](https://docs.unity3d.com/2022.3/Documentation/Manual/InstallingUnity.html)

Real Windows validation exercised the existing-install branch of plan, fetch and install, which made zero downloads and did not relaunch installers. Unit tests exercised install ordering, publisher checks and argument construction with mocked subprocesses. Full fresh installation has not been tested. The official downloads were authenticated and measured using the retained installer files and range requests against the vendor. No Apple SDK is acquired by this prototype.

Run the original export fixture through the launcher or with `python -m schedule_ios export-fixture --root PATH`. It logs Unity output and removes the temporary test project.
