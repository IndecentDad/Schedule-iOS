# R60j original fixture native validation

The experiment compares Apple Clang and the previously verified Windows Zig objects from the same Unity 2022.3.62f2 fixture. It uses Xcode 26.6 (17F113), iOS SDK 26.5 and ARM64 iOS 17.0. The Apple Clang control compiles the original Unity-generated C and C++ through Xcode's tools. Both variants use the same exported engine, native view/app sources, serialized data and metadata. The Windows variant stages zero generated source units and links the hash-pinned Windows archive directly. The harness aborts if its link map cannot show the four required registration members.

The portable preparation check runs on a machine with Python 3.11 or newer:

```sh
python3 experimental/r60j/build_pair.py original-export.zip OriginalFixtureGameAssembly.a new-output --prepare-only
```

On an authorized ARM64 Mac with the pinned Xcode, omit `--prepare-only` to compile, link and package the two unsigned SideStore inputs. The kit contains no Unity license, Apple SDK, game files or generated binaries.

## Project-maintained runner

Use an approved private S3-compatible bucket with public access disabled. For Cloudflare R2, use its official S3 API endpoint and a credential scoped to the one approved bucket. Place the two verified fixture files under a unique temporary prefix and reserve a fresh result object in that prefix.

Set these three expiring Signature V4 URLs as environment secrets in the existing branch-only GitHub environment `r60j-private-transfer`:

| Environment secret | Object and method |
| --- | --- |
| `R60J_EXPORT_GET` | GET for `R60j-OriginalExport.zip` |
| `R60J_ARCHIVE_GET` | GET for `OriginalFixtureGameAssembly.a` |
| `R60J_RESULTS_PUT` | PUT for `R60j-private-results.tar.gz` |

A one-hour expiry gives the pinned runner time to start and build. Use a separate authenticated GET from Synology to retrieve the result. Leave public access disabled, and delete the temporary objects and clear the environment secrets after retrieving and verifying the result. Do not share the signed URLs in chat or pass them as command-line arguments.

The job starts only from an IndecentDad push to `r60j-device-validation` with `[run-r60j]` in the head commit. It checks the two pinned sizes and SHA-256 values before native work. It puts private logs and both verified candidates into the single named result object. There are no GitHub build artifacts or caches. Earlier Tailscale work is available in branch history and has no active role in the workflow.

The retained fixture's device success marker is `R60D_ORIGINAL_SCENE 42`. It originates in the original component's `Awake` method and uses a generic method in another managed assembly. The exported scene also renders a cube and exercises scene/component loading. The fixture does not have explicit probes for every Unity subsystem. TLS, exception execution, custom native callbacks, Start, and runtime performance require additional fixture coverage before claiming those behaviors.

To compare the finished IPAs, copy them to Files on the same iOS device, enable LocalDevVPN, then in SideStore use **My Apps → +** to select each IPA. Start both applications and record their render result, startup time and the exact marker. A device console capture is needed to see the marker. The apps use distinct bundle IDs and need no external GameData.
