# Published Windows recipient check

The public workflow `recipient.yml` runs once per `release.published`, including prereleases. It never builds, publishes, changes Pages or calls the operated release host. To backfill a published build without generating a release:

```sh
gh workflow run recipient.yml --repo mud-the-developer/hwp-editor-public --ref main -f tag=v1.0.0-rc.5-build.f83ffb94805d
```

Use the run's Summary, not the prepublication receipt. Do not rerun a product failure. There is one ordinary GitHub-hosted Windows x64 VM, no secrets or setup actions, and no interactive access. Unsupported release formats fail closed. A stock developer image is not a factory Windows 11 desktop. `fresh` means the checked recipient installation, registration, shortcut and installer records were absent; existing OS components are not evidence of a past product installation.

The harness executes the event SHA only after checking canonical public `main` ancestry. The release tag must resolve to the published full commit. Six canonical HTTPS assets, API digests, exact SHA256SUMS, release manifest, the downloaded ZIP, embedded EXE/source, and the shipped installer script from that immutable commit must agree. The older rc.5 also has independent hard pins. A backfill uses the reviewed main event SHA for the test harness, not the tip at execution time or input-nominated code. An incompatible historical installer or observer stops instead of silently executing a different one.

`Check` and `Install` run through the shipped Windows PowerShell entrypoint. The unattended install sets only the installer's existing prepared-only guard: the installer itself probes Visual C++ and applicable requirements, returning its own exit code. No preflight EXE short-circuits `Install`. Only a person running `-Attended` locally may review setup and UAC. See the [operator procedure](releases.md#게시된-버전의-새-pc-설치실행-검사). A timed-out operation is not killed, resumed or replayed.

A pass also requires the installed payload/registration/shortcut, the release's existing owned-window observer, installed WPF preview, byte-pinned managed OMP/Bun, an unchanged synthetic document/original/checkpoint, one normal close and observed descendant exits. `scripts/recipient-blank.hwpx.b64` is the complete unsigned blank emitted by the rc.5 `hwp_blank_document.blank_document()` serializer; it avoids requiring Python or an SDK on the target. The test installs into a fresh private directory/registration for the exact observer contract. It does not qualify the default destination, uninstall, upgrade, Hancom, models, signing or redistribution.

Only the allowlisted Summary is emitted. `null` means unobserved, **not** missing; `false` is an observed negative. A failed `install_exit` is distinct from `not_started` at launch; a window before close is not a full pass. Private paths, raw operations, logs and window captures stay in the test user's private trial and are never uploaded. Destruction of the hosted VM discards them. Never attach real documents, account data or raw output to a public issue.
