# Third-party notices

The Windows alpha includes the official Python 3.14.9 embeddable x64 distribution under the Python Software Foundation license and associated third-party terms. Its upstream license and notices are retained in `Runtime/LICENSE.txt`. The packaging script pins the archive to the SHA-256 published by the PSF. [Python 3.14.9 release](https://www.python.org/downloads/release/python-3149/)

The native launcher is built with Microsoft Visual C++ and the Windows SDK, with the C++ runtime linked into the executable under the tooling's applicable redistribution terms. The bundled runtime's upstream notice covers its runtime dependencies.

Unity is acquired separately directly from Unity and requires appropriate licensing. Apple SDKs and proprietary game code, assets and prebuilt game binaries are excluded. The original test fixtures and Schedule iOS code are covered by the repository license.

The R60k native archive stage downloads Zig 0.17.1 from the official Zig release host at run time using the SHA-256 pin in `native-tools.json`. The compiler is not included in project release archives. Its upstream distribution carries its own license and third-party notices; users must retain and follow those notices when using the downloaded tool. No Unity Editor, Apple SDK or Unity runtime archives are fetched by this Zig tool manager.

Windows ad hoc Mach-O signing adapts NXNative `win/macho_sign.py` at `c09b9e55`. Its MIT license is included in `licenses/NXNative-MIT.txt`.
