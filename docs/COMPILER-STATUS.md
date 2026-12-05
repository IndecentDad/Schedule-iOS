# R62 compiler status

The preview supports Steam discovery and fingerprinting, local IPA inspection, and Windows ad hoc executable signing for a user-supplied Schedule iOS IPA. The Windows launcher lets you select the source IPA and an output location. Use an authorized sideloader to apply the certificate and provisioning profile. This preview uses the same memory entitlement request as the device-tested R61b baseline.

## Production build adapters

The source branch includes the R61 production replay and native build adapters in `tools/r61_managed.py` and `tools/r61_native.py`. These are for trusted, locally generated development inputs. They are not a Steam conversion recipe or part of the portable GUI payload.

- The managed replay reads the exact Unity 2022.3.62f2 Bee graph, response files, linker descriptors and managed staging capture. Its jobs use `UnityLinker.exe`, `il2cpp.exe`, the Windows Mono host and `InternalCallRegistrationWriter.exe`, plus `netcorerun.exe` with `iOSPlayerBuildProgram.exe`. Production replay generated 88 stripped assemblies and 628 native units. The R61 capture referenced 560 Unity DLL inputs totaling 104,273,360 logical bytes. That total excludes tools, runtimes, YAML and XML catalogs and transitive files.
- The production ARM64 link uses the local LLVM clang driver, Mach-O linker, archiver, nm/objdump and strip. The host had 109,566,976-byte clang and clang++ executables and a 75,466,752-byte Mach-O linker. It links the generated game archive and Objective-C++ bridge objects against `libiPhone-lib.a` (206,091,160 bytes), `libil2cpp.a` (68,345,600 bytes), `baselib.a` (644,728 bytes), the compiler runtime archive, and the Apple SDK platform stubs and frameworks. Those Unity and Apple files are excluded. This is a measured direct-input inventory. A minimal redistributable dependency closure remains unresolved.
- Optional Zig archive compilation has a pinned 100,343,666-byte official transfer and a measured 378,964,486-byte installation. It only compiles generated C/C++ objects. It does not replace final linking or the licensed managed compiler.
- Standalone acquisition of the required Unity development tools, native runtime libraries and Apple platform link inputs remains unestablished. The preview keeps these inputs outside its automatic dependency acquisition path.

## Retail input status

The observed Steam fingerprint is app 3164500, branch alternate, build 25796351, depot 3164501, manifest 7334836530673804084. The implementation validates the fingerprint and keeps the installation read only. The private developer build still uses prepared assemblies, authored scene and asset inputs, original compatibility changes and the GameData v1.0.6 bundle manifest from the reconstructed project. A validated local transformation from retail assemblies to the prepared set and from Windows retail assets to equivalent iOS GameData is still required. The public preview does not include those artifacts or apply an unverified conversion.
