# Windows IL2CPP native archive stage (R60k)

This stage is a reusable backend component. It accepts the `Il2CppOutputProject` tree in a complete Unity iOS export and produces `GameAssembly.a` using Zig. It does not prepare or strip managed assemblies, run IL2CPP, generate metadata/registration, link UnityFramework, build an app, sign, or package an IPA. Do not point it at a retail Steam folder; it is not a retail converter.

## Run on Windows x64

```powershell
Runtime\python.exe -m schedule_ios compile-il2cpp-archive "D:\Build Inputs\UnityExport" `
  --root "D:\Schedule iOS" --output "D:\Schedule iOS\Output\GameAssembly.a"
```

The companion acquires Zig 0.17.1 from the official `ziglang.org` release, validates its pinned SHA-256 and exact length, safely extracts it below `Dependencies\Zig`, and retains the verified archive below `Cache\Tools`. Partial downloads resume only against a validated HTTP byte range. The tool can instead reuse an explicitly selected matching Zig distribution with `--zig`. Cache, download, extraction and output paths remain inside the caller-selected portable directory except for the read-only input export.

The compiler pin is in `native-tools.json`: the official Windows x64 archive is 100,343,666 bytes (95.7 MiB), SHA-256 `b03f477a1943673e02aca0f570e8030dffd536ce1f45cbc4d3326ec31159562e`. The existing R60i Zig 0.17.1 installation measured 378,964,486 bytes across files; this is one verified installation, not a universal installed-size guarantee. Zig's bundled Darwin headers are used for compilation; no Apple SDK is acquired or redistributed. The toolchain is downloaded at run time and is not embedded in the companion ZIP.

The stage compiles each top-level generated `.c`/`.cpp` unit for `aarch64-ios.17.0`, validates the ARM64 Mach-O header for every object, and builds a deterministic archive with Zig's `ar`. It uses the matching export's IL2CPP and baselib headers and rejects symlinks in scanned compile inputs. A content fingerprint covers compiler version, source and header contents, Unity reference version, target and compile flags; an identical archive is reused. `receipt.json` records the source count, compiler, fingerprint, elapsed compile time and archive hash. Existing output files are never overwritten.

R60i compiled all 80 original R60g fixture translation units on Windows to ARM64 iOS objects in 29.050 seconds. R60j substituted the resulting 20,398,648-byte archive (SHA-256 `c200a54f203e26a711aaa789248e2ae83bd06d35b6042c2702e4fdbab3febc09`) into the Unity/Xcode link; both Apple Clang control and Windows-archive fixture IPAs launched on physical iOS and displayed the same splash. This validates this compiler output at a basic fixture runtime level. It does not establish a playable retail build or Windows final linking.

## Boundary and remaining build blockers

### File-level dependency audit

| Stage | Concrete inputs/tools | Acquisition/use state |
| --- | --- | --- |
| R59 Windows native build | `clang.exe`, `clang++.exe`, `llvm-ar.exe`, `llvm-objdump.exe`, `llvm-nm.exe`, `llvm-strip.exe`; a locally copied `libclang_rt.ios.a`; private iPhoneOS SDK 27.2 headers, framework stubs and libraries | Preflighted on the original R59 host. Exact compiler/SDK redistribution rights and reproducible official acquisition were not established. Keep private; do not bundle. |
| R60k game-object compile | Zig `zig.exe` for `cc`, `c++`, `ar`; generated `Il2CppOutputProject/Source/il2cppOutput/*.{c,cpp}`; Unity IL2CPP `libil2cpp` and PCH headers; baselib `Include` and `Platforms/IOS/Include`; Zig distribution's `any-darwin-any` headers, including `string.h` | Zig is automatically downloaded from the official pinned release, verified, extracted in the companion folder and reusable from its cache. The Unity export remains a local prerequisite. No Apple SDK is used by this compile stage. |
| R60j final framework link | `libiPhone-lib.a`, `libGameAssembly.a`, `libil2cpp.a`, `baselib.a`; iOS SDK `UIKit`, `Foundation`, `Metal`, `AVKit`, `AudioToolbox`, `MediaToolbox`, `CoreText`, `CFNetwork`, `CoreGraphics`, `CoreMedia`, `CoreVideo`, `Security`, `OpenAL`, `QuartzCore`, `SystemConfiguration`, libc++, Objective-C runtime, `iconv.2`, and compiler runtime | Actual successful link was performed by Xcode on macOS. Apple SDK and Unity archives were local to the authorized fixture export/runner and are not in this repository. No Windows link was attempted by R60k. |

The compiler stage runs per game-code build; its Zig download and object archive are cacheable. Unity export/IL2CPP tooling is currently needed to make the source, metadata and generated registration inputs. Native framework libraries and Apple stubs are needed for final link. Build-only C++/SDK tooling used to produce the companion launcher is not a per-user build dependency.

The production R59 route used locally staged Clang/LLVM, an Apple iPhoneOS SDK 27.2 tree and compiler runtime. R60i showed that Zig can remove Clang/LLVM and Apple target headers from the *generated game-object compilation* stage. It did not supply the final-link requirements. The verified R60j Xcode link consumes a complete Unity export and links `libiPhone-lib.a`, `libGameAssembly.a`, `libil2cpp.a` and `baselib.a`, plus iOS frameworks and runtime inputs. The link map names UIKit, Foundation, Metal, AVKit, AudioToolbox, MediaToolbox, CoreText, CFNetwork, CoreGraphics, CoreMedia, CoreVideo, Security, OpenAL, QuartzCore and SystemConfiguration, with libc++, Objective-C runtime, iconv and compiler support. The Apple SDK and Unity runtime archives are neither part of this public repository nor acquired by this stage. Zig-generated Mach-O objects do not replace those inputs; Windows final link is not implemented or validated.

Other end-user blockers remain independent of native code generation:

* Current public tooling only exports an original diagnostic fixture through Unity Editor. No rights-cleared reproducible procedure converts the pinned retail Steam install into the reconstructed Unity scenes, prefabs and compatible iOS assets.
* GameData v1.0.6 is a private historical Unity output. A retail-to-GameData generator is not in this repository.
* The current dependency manager acquires Unity Editor and iOS Build Support. It does not establish an account-free, licensed IL2CPP stripping/code-generation path.
* R59 inherited resources from R58 and used the external GameData tree. It is not a build recipe from only the Steam files.

Therefore no user should treat `compile-il2cpp-archive` as the promised Windows-only Schedule iOS builder. This backend is retained as a proven component for the next integration stage; the public alpha.1 release, R59 IPA and all private game data remain unchanged. See the private R60 release/native-link audit for the full provenance and rights boundary.
