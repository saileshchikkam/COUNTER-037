# COUNTER-037 shared engineering guide

Use one maintained Windows implementation and one maintained Android implementation. Use centralized edition configuration and synthetic financial fixtures. Keep business profiles, databases, original PDFs, local private assets, signing keys, backups, diagnostic logs and binary releases outside public Git.

- Work browser-first at http://localhost:3037/ using the approved Soft Precision design. Preserve GST logic, immutable records, original PDF bytes, financial-year numbering and approval gates.
- Windows builds require local dependencies and the public renderer. Android public builds use com.counter.mobile and separate public flavor resources. Private overlays must remain external and use their existing private identities.
- Desktop Link protocol v2 uses pinned TLS and signed enrolled requests, separate discovery and data identities, single active issuance authority. Do not permit simultaneous disconnected writers or claim full rollback safety without real hardware evidence.
- Protect the live database and originals during upgrades. Close both Windows UI and financial-worker processes normally before Setup replaces files. Verify the exact packaged executable and files, and never skip a locked file.
- Use essential relevant tests; distinguish synthetic from physical verification. Maintain the existing stable remote history, avoid force push, and publish new binaries only with explicit owner approval. See docs/edition-architecture.md and the Phase 05F audit.
- Installed manifests and renderer selection are immutable. Reject public financial billing-only restore and verify the original public witness ledger and identity before reconnecting historical records. Maintain the 100-check Phase 05F matrix and leave unresolved acceptance gates open.

## Phase 05G refinement and safe updates

- Keep shared 0.6.2-dev source and separate product/edition identities. Preserve the installed signing certificate during Android updates; use the established public developer certificate for existing development pilots. A different public release key requires an explicitly planned compatible migration. Never uninstall to bypass signature checks.
- Preserve dirty drafts and settings during single-flight refresh, retain catalog conflicts for review, derive GST rates from immutable invoice items, and keep original PDF bytes and document marks intact. Export feedback must follow actual file completion. Use native-supported share/download flows and typed Excel cells.
- Use signed edition/platform-specific update metadata, verified recovery checkpoints and the Windows UI/worker guard. Keep remote hosting optional and separately authorized. See [Phase 05G acceptance](docs/audits/COUNTER-MOBILE-PHASE05G.md). Phase 06 and production remain gated.

## Phase 06 RC5 public baseline

Public candidate 1.0.0-rc5, Android versionCode 6, preserves the established developer signing identity for compatible pilot updates and both supported ABIs. Do not publish or merge without owner approval. Use only synthetic data and reviewed shared source. See docs/audits/COUNTER-MOBILE-PHASE06-PUBLIC.md.

## RC6 public candidate

Public RC6 versionCode 7 retains the established pilot signer and both ABIs. Keep the connection and synchronization states separate from authority. No stable publication before owner approval. See docs/COUNTER-037-RC6-RELEASE-NOTES.md.

## Phase 07 local public-safe source

Use synthetic fixtures and separate stores. Actual production approval remains empty, and linked production is not qualified. Keep the shared series single-holder, preserve original PDF bytes and use read-only recovery inspection. Do not include private assets, data, approval files or keys in any public build or commit. No stable publication until all applicable gates pass. See docs/RELEASE-STATUS.md, docs/PRODUCTION-CONFIGURATION.md and docs/BACKUP-RECOVERY.md.
## Phase 08 — branding, production authority and public distribution

- Business-specific approval controls genuine tax issuance only. The ordinary application name, navigation, settings, branding and software version do not depend on production authorization. Actual practice invoices retain unmistakable practice markings; verified authorized originals have no test watermark. Never retrofit issued documents.
- Retain one shared series, one active holder and explicit gated production standalone qualification. Linked production issuance and coherent-image rollback are unresolved. Never bypass these checks to ship a stable package.
- Public source is MIT-licensed. Keep private artwork, template, approval policies, ledger, credentials and signing keys outside public Git history. Maintain the separately audited public source checkout; only public-safe reviewed changes may enter main. The public release trust key is verification-only; its private signing material stays protected outside Git.
- Public Software Updates reads stable releases from the official GitHub repository, checks signed release metadata, edition/platform identity and asset hashes. Android uses normal system package approval and a verified recovery checkpoint. Windows requires a verified publisher certificate for in-app installation; manual official distribution is supported where in-app installation is unavailable. Private builds use restricted signed updates or verified manual distribution.
- Preserve RC8 recovery artifacts and both previews. Use the existing Phase 07 acceptance matrix as historical evidence and the Phase 08 audit for current classifications. Never mark pending accountant approval as passed or conflate it with source publication.

## Phase 09 — Public V1.0.0 Release

- Public `COUNTER-037` `v1.0.0` packages (`COUNTER-037-Setup-1.0.0-x64.exe` and `COUNTER-037-1.0.0.apk`, `v11`) are verified clean, Defender-scanned (`0` threats), physically verified on Windows and Android, and published on GitHub (`https://github.com/saileshchikkam/COUNTER-037/releases/tag/v1.0.0`).
- Desktop Link (`protocolVersion: 2`) supports `PRODUCTION` store mode with strict cross-environment rejection, post-activation standalone-to-linked locking (`PilotLedger.beginEnrollment`), and connected `peer-rollback` detection (`tests/test_phase09_production_paired.py`).
- External gates (`PRODUCTION_POLICY = None`, unsigned Windows Authenticode setup -> manual verified GitHub downloads, offline disk-image hardware rollback, volume encryption, unavailable printer/router/backup hardware) remain documented in [RELEASE-STATUS.md](docs/RELEASE-STATUS.md).
