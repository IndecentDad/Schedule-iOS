# Compatibility and dependencies

## Observed Steam input

- App ID: 3164500
- Branch: `alternate`
- Build ID: `25796351`
- Depot `3164501` manifest: `7334836530673804084`
- Windows Mono managed assemblies, with fingerprints in [compatibility.json](../compatibility.json)

The two assembly fingerprints match the source snapshots used for the existing compatibility project. The private iOS artifact records a game build label of 0.4.9 and uses external GameData v1.0.6. A complete trace from every input in the observed Steam depot through conversion into that external bundle is still missing. The supported inputs list remains empty.

Find the currently available versions through the Steam client's game properties. Select a publisher-provided branch only when it is documented as supported. Branch names can point at newer builds over time. [Steam branch documentation](https://partner.steamgames.com/doc/store/application/branches)

## Dependencies

| Use | Dependency |
| --- | --- |
| Steam inspection and archive tools | Python 3.11+ |
| Unity project export for the existing codebase | Unity 2022.3.62f2 and the official iOS Build Support module |
| Official Unity iOS native build path | A compatible Apple-branded Mac and Xcode obtained through Apple |

Get [Unity Editor and its modules](https://unity.com/releases/editor/archive) and [Xcode](https://developer.apple.com/xcode/) from the official sources. Unity documents Windows export of the Xcode project and macOS execution of its native build. The draft does not provide a validated retail-to-Unity conversion recipe or native compiler. [Unity iOS build process](https://docs.unity3d.com/2022.3/Documentation/Manual/iphone-BuildProcess.html)

Apple's Xcode and SDK agreement limits execution to Apple-branded hardware running macOS. Do not copy the private Windows SDK setup. [Apple Xcode and SDKs Agreement](https://www.apple.com/legal/sla/docs/xcode.pdf)
