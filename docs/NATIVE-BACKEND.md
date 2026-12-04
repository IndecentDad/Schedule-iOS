# Local Xcode backend prototype

This stage takes a trusted Xcode export and packages an unsigned device IPA. Use a Mac with Xcode and its iPhoneOS SDK installed. Xcode projects can run scripts during a build. Use an export you produced or control.

For an app project with a shared scheme:

```sh
python3 -m schedule_ios build-xcode-ipa "/path/to/export/Example.xcodeproj" Example "/path/to/output/Example.ipa"
python3 -m schedule_ios verify-ipa "/path/to/output/Example.ipa"
```

Select an existing output directory outside the export. Build messages stream to stderr. The command returns JSON with the IPA SHA-256, detected SDK version, native build time and package verification results. Use the chosen sideloading workflow to sign and provision the result.

The backend and packaging were exercised with a synthetic native build fixture. The complete retail conversion and a real Xcode build remain unvalidated.
