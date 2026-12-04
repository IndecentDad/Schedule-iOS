# Local packaging and installation

If you have a complete, independently built and authorized iOS device app, the CLI can archive it directly. Use an existing output directory separate from the input bundle.

```text
python -m schedule_ios package-app "/path/to/Your App.app" "/output/Your App.ipa"
python -m schedule_ios verify-ipa "/output/Your App.ipa"
```

Packaging reads the .app and rejects output overwrites, symbolic links, and external GameData. Verification checks archive CRC, app metadata, ARM64 iOS Mach-O headers, executable permissions, and SHA-256. It lists the Mach-O dynamic library load commands for dependency review. It does not verify Apple signatures, provisioning, system library availability or device entitlements.

Use your authorized signing and installation workflow with a legitimately produced app and your own account. No IPA containing Schedule I is distributed here. Device installation of output from a clean retail conversion is an outstanding release gate.

## Troubleshooting

- No install listed: pass the Steam root using `scan --steam-root` or run `check` against the game's folder.
- Fingerprints differ: check the installed branch and build in Steam. Let Steam finish installing before retrying. Use Steam's standard verification option for your own installation if appropriate.
- An input matches the observed fingerprint but reports exit code 2: the build is documented as observed and has no public compatibility profile.
- A simulator binary fails packaging: build the app for an iOS ARM64 device.
- An IPA already exists: provide a new file name. Confirm the signer and device accept the deployment target, app identity and entitlements before using the result.
