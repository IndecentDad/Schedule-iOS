# R60j original fixture native validation

The experiment compares Apple Clang and the previously verified Windows Zig objects from the same Unity 2022.3.62f2 fixture. It uses Xcode 26.6 (17F113), iOS SDK 26.5 and ARM64 iOS 17.0. The Apple Clang control compiles the original Unity-generated C and C++ through Xcode's tools. Both variants use the same exported engine, native view/app sources, serialized data and metadata. The Windows variant stages zero generated source units and links the hash-pinned Windows archive directly. The harness aborts if its link map cannot show the four required registration members.

The portable preparation check runs on a machine with Python 3.11 or newer:

```sh
python3 experimental/r60j/build_pair.py original-export.zip OriginalFixtureGameAssembly.a new-output --prepare-only
```

On an authorized ARM64 Mac with the pinned Xcode, omit `--prepare-only` to compile, link and package the two unsigned SideStore inputs. The kit contains no Unity license, Apple SDK, game files or generated binaries.

## Project-maintained private runner

The maintainer-only workflow runs from `r60j-device-validation` in the existing public repository. It uses the protected `r60j-private-transfer` environment and GitHub OIDC to enroll an ephemeral ARM64 macOS runner as `tag:r60j-runner`. Tailscale CLI source and the checkout action are pinned. The dedicated Synology relay uses pinned container images and Tailscale Serve HTTPS with Funnel disabled. Subnet routes remain disabled. The runner verifies the configured relay’s exact hostname and `tag:r60j-relay`; unrelated visible tailnet peers are permitted by the owner for this experiment. No host ports are published.

The workflow first transfers two harmless fixture files and verifies authenticated reads, rejected unauthenticated/undefined requests, and one-write upload behavior. Only after that canary succeeds does it retrieve the two exact hash-pinned original test inputs. The runner disconnects from Tailscale during Xcode compile/link, reconnects for result upload, and logs out at job completion. Detailed logs, link maps and IPAs remain on Synology. There are no GitHub artifacts or caches.

The protected environment holds the Tailscale OIDC audience/client ID plus temporary relay URL/token. Do not expose these values in logs or chat. Remove only the temporary relay URL/token after verification; retain the OIDC configuration for the controlled workflow. The relay’s one-time auth key is kept only as a Docker secret on Synology.

Current handoff and exact input digests are in `docs/R60J_DEVICE_VALIDATION.md` in the Unity project.
