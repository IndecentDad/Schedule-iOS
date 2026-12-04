# Schedule iOS

Schedule iOS is an unofficial companion for TVGS's Schedule I. The Windows alpha lets you test setup and tooling with a legally obtained Steam installation. **This alpha cannot convert retail Schedule I into a playable iOS IPA.**

## Try the Windows alpha

Download the Windows x64 ZIP from [Releases](https://github.com/IndecentDad/Schedule-iOS/releases), extract the entire ZIP to a writable folder, and open `Schedule-iOS.exe`. The ZIP includes the companion runtime. The launcher is unsigned.

- **Detect Steam** finds a local installation. You can also choose the game folder manually.
- **Check game folder** compares Steam metadata and selected files with the observed fingerprint. The recorded input is app `3164500`, branch `alternate`, build `25796351`, depot `3164501`, manifest `7334836530673804084`. Matching it means the input is recognized. Game conversion is still unavailable.
- **Plan dependencies** shows whether the pinned Unity 2022.3.62f2 Editor and matching iOS Build Support can be reused. **Download installers** fetches verified Unity installer files into the portable cache. A fresh download can require 4.29 GB. Installation is separate from this button.
- **Export test scene** runs a small, original iOS project through Unity's bundle and IL2CPP export stages. It requires a licensed Editor with iOS Build Support and leaves a diagnostic log. It does not open or compile the game.
- **Verify IPA** reports checksum, archive integrity and ARM64 iOS executable metadata for an IPA you already have. It does not sign the archive or certify device behavior.

The alpha writes logs under `Logs` next to the executable. Edit out usernames, local paths and license information before sharing logs in an issue. Extracting the ZIP does not install Unity or change Steam files.

## CLI and development

Run `Runtime\python.exe -m schedule_ios --help` from the unpacked folder. For source development, install Python 3.11 or newer and run `python -m unittest discover -s tests -v`. Build the portable ZIP on Windows x64 with MSVC and the Windows SDK using `python tools/build_windows.py dist/Schedule-iOS-Windows-x64.zip`.

Read [compatibility](docs/COMPATIBILITY.md), [dependency setup](docs/DEPENDENCY-MANAGER.md), and [local packaging](docs/PACKAGING.md) for details. The modular native backend requires a trusted complete Xcode export and an authorized Mac. The template fixture is original test code that exercises assembly checks. There is no game template for this release.

Schedule I and its assets belong to their respective rights holders. This project is not affiliated with TVGS, Valve, Unity or Apple.
