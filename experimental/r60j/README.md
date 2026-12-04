# R60j original fixture native validation

The experiment compares Apple Clang and the previously verified Windows Zig objects from the same Unity 2022.3.62f2 fixture. It uses Xcode 26.6 (17F113), iOS SDK 26.5 and ARM64 iOS 17.0. The Apple Clang control compiles the original Unity-generated C and C++ through Xcode's tools. Both variants use the same exported engine, native view/app sources, serialized data and metadata. The Windows variant stages zero generated source units and links the hash-pinned Windows archive directly. The harness aborts if its link map cannot show the four required registration members.

The portable preparation check runs on a machine with Python 3.11 or newer:

```sh
python3 experimental/r60j/build_pair.py original-export.zip OriginalFixtureGameAssembly.a new-output --prepare-only
```

On an authorized ARM64 Mac with the pinned Xcode, omit `--prepare-only` to compile, link and package the two unsigned SideStore inputs. The kit contains no Unity license, Apple SDK, game files or generated binaries.

## Project-maintained runner

The experimental workflow runs only from an IndecentDad push to `r60j-device-validation` with `[preflight-r60j]` or `[run-r60j]` in the head commit message. The preflight mounts harmless canaries only. GitHub's `r60j-private-transfer` environment allows that exact branch. An unarmed push makes no runner allocation. Preserve main and alpha.1.

### Tailnet administration

Use the existing tailnet and a separate userspace Tailscale node for this service. Assign the project-maintainer group as the owner of `tag:r60j-runner` and `tag:r60j-relay`. Allow this one grant for the runner:

```json
{"src": ["tag:r60j-runner"], "dst": ["tag:r60j-relay"], "ip": ["tcp:443"]}
```

Tailscale grants are additive. Check that no existing broad rule also grants the runner tag access to other nodes. Test that the runner tag cannot reach the NAS management interfaces, SSH port or other home devices. Enable MagicDNS and Tailscale HTTPS for this short-lived relay. Use Serve with Funnel disabled.

Create a Tailscale federated identity with a GitHub Actions issuer, auth-key permission scoped to `tag:r60j-runner`, and the subject `repo:IndecentDad@338341614/Schedule-iOS@1482335348:environment:r60j-private-transfer`. Store the client ID and audience as `TS_OAUTH_CLIENT_ID` and `TS_AUDIENCE` in that GitHub environment. The pinned official CLI exchanges the job’s OIDC token with subnet route acceptance disabled. Its userspace daemon installs no system routes. The transfer tool uses only its loopback proxy.

### Synology transfer

The relay Compose file publishes zero Docker ports and mounts only the pair of allowlisted input files, local enrollment and relay secrets, dedicated Tailscale state, and a dedicated output directory. Start it after validating the tailnet policy. Stage the verified export and Windows archive in `inputs`, create an empty `inbox` and a `state` directory, and store a one-time relay-tagged Tailscale auth key in `relay-enroll`. Generate a fresh 32-byte hex token into `relay-token`. Use permissions that give only the relay process and local maintainers access. Supply the relay's Tailscale HTTPS address and token as `R60J_RELAY_URL` and `R60J_RELAY_TOKEN` in the GitHub environment. No credentials belong in source or chat.

First attach only the two harmless canaries expected by `private_run.py`. Verify the runner's actual environment OIDC subject, exact workflow and branch, and its sole visible relay peer. The preflight tests both authenticated downloads and a restricted single upload. Keep the two real fixture files disconnected until the preflight receipt passes. Then start the real-input transfer container just before dispatch. Its token stops authorizing requests 45 minutes after startup. It will accept one result upload and refuses overwrites. The input and output paths are fixed. The public run prints a pass/fail status and puts diagnostics and both verified candidates in the private Synology result bundle. The workflow uploads no GitHub artifacts and caches no private inputs. After receipt verification, stop the relay and clear the temporary transport credentials.

The retained fixture's device success marker is `R60D_ORIGINAL_SCENE 42`. It originates in the original component's `Awake` method and uses a generic method in another managed assembly. The exported scene also renders a cube and exercises scene/component loading. The fixture does not have explicit probes for every Unity subsystem. TLS, exception execution, custom native callbacks, Start, and runtime performance require additional fixture coverage before claiming those behaviors.

To compare the finished IPAs, copy them to Files on the same iOS device, enable LocalDevVPN, then in SideStore use **My Apps → +** to select each IPA. Start both applications and record their render result, startup time and the exact marker. A device console capture is needed to see the marker. The apps use distinct bundle IDs and need no external GameData.
