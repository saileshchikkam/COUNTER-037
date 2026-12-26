# COUNTER-037 shared engineering guide

Use one maintained Windows implementation and one maintained Android implementation. Use centralized edition configuration and synthetic financial fixtures. Keep business profiles, databases, original PDFs, local private assets, signing keys, backups, diagnostic logs and binary releases outside public Git.

- Work browser-first at http://localhost:3037/ using the approved Soft Precision design. Preserve GST logic, immutable records, original PDF bytes, financial-year numbering and approval gates.
- Windows builds require local dependencies and the public renderer. Android public builds use com.counter.mobile and separate public flavor resources. Private overlays must remain external and use their existing private identities.
- Desktop Link protocol v2 uses pinned TLS and signed enrolled requests, separate discovery and data identities, single active issuance authority. Do not permit simultaneous disconnected writers or claim full rollback safety without real hardware evidence.
- Protect the live database and originals during upgrades. Close both Windows UI and financial-worker processes normally before Setup replaces files. Verify the exact packaged executable and files, and never skip a locked file.
- Use essential relevant tests; distinguish synthetic from physical verification. Maintain the existing stable remote history, avoid force push, and publish new binaries only with explicit owner approval. See docs/edition-architecture.md and the Phase 05F audit.
- Installed manifests and renderer selection are immutable. Reject public financial billing-only restore and verify the original public witness ledger and identity before reconnecting historical records. Maintain the 100-check Phase 05F matrix and leave unresolved acceptance gates open.
