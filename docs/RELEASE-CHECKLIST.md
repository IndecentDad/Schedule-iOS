# v0.1.0 release checklist

- [x] Independently reverify the preserved private baseline.
- [x] Identify the observed Steam branch, build, depot and key files.
- [x] Separate read-only Steam validation and full app packaging from the private revision adapters.
- [ ] Establish permissions and a repeatable way to prepare all iOS build inputs from the supported retail installation.
- [ ] Establish a supported native build dependency and compiler route for the chosen product scope.
- [ ] Verify a full conversion, native build, signing and installation from only public sources and legitimately acquired dependencies.
- [ ] Build the portable Windows UI after the CLI can complete a real build. Use Longshot's command separation as a reference. Keep input validation, progress, cancellation and build logs in a shared runner.
- [ ] Validate repeat builds, cache reuse, cancellation, clean recovery and device functionality.
- [ ] Measure executable size and clean-run download, duration and workspace usage.
- [ ] Audit the final Git refs, history and release archive. Publish only after the gates pass.
